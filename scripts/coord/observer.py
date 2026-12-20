"""Optional observation loop. The only control surface is the job's pinned script."""
from datetime import timedelta
import os
import re
import subprocess
import time

import machine
import matchlog
from ledger import (Refused, find, iso, items, latest, local_path, require, timestamp)
from resources import blocked, denied, policy, state


def held_claims(rows, include_running=False):
    """A successful hold creates an obligation independent of PID lifetime."""
    held = {}
    for h in items(rows,'hook'):
        if h['status']=='ok':
            if h['action']=='hold':
                held[h['claim']] = h
            elif h['action']=='resume':
                held.pop(h['claim'],None)
    if include_running:
        for h in latest(rows,'hook','key').values():
            if h['status']=='running' and h['action']=='hold':
                held.setdefault(h['claim'],h)
    return held


def transition(ledger, args=None):
    """Record the clock and the owner's hold independently. Neither a
    relay nor a timer can release a gaming hold."""
    def update(rows):
        now = timestamp()
        mode, saved, previous = policy(rows,now)
        old = previous['mode'] if previous else 'normal'
        reserved = (previous or {}).get('reserved_gpu')
        original = reserved
        source = 'manual' if args else 'calendar'
        requested = args.mode if args else saved
        if args:
            require(not args.until,'holds never expire automatically')
            require(requested!='peak','only the Arizona clock sets peak')
            require(args.on_word_of==ledger.agent and ledger.agent!='monitor','direct listener only')
            if requested=='normal':
                require(args.reserved_gpu is None,'reserved GPU applies to gaming only')
                if saved=='gaming-hold':
                    require(args.owner_words and args.owner_words.strip(),
                            'clearing a gaming hold requires direct --owner-words verbatim')
                elif mode=='peak':
                    raise Refused('only the Arizona clock clears peak')
                reserved = None
            elif args.reserved_gpu is not None:
                require(str(args.reserved_gpu) in ledger.cfg['gpus'],'unknown gaming device')
                require(reserved!=ledger.cfg['gaming_gpu'] or reserved==args.reserved_gpu,
                        'do not relax an existing GPU hold, wait for direct owner release')
                reserved = args.reserved_gpu
            mode = 'peak' if policy([],now)[0]=='peak' else requested
        if old==mode and requested==saved and reserved==original:
            return None
        snap = state(ledger,rows)
        held = held_claims(rows,True)
        changed, covered = [], []
        for job in snap['live']:
            cid = job['id']
            if denied(ledger.cfg,mode,job,requested,reserved,now):
                covered.append(cid)
                if 'hold' in job['hooks'] and cid not in (previous or {}).get('covered',[]):
                    changed.append([cid,'hold'])
        # A paused trainer is no longer an uninterrupted pre-peak job.
        # Recheck as a *new* admission even if the old supervisor survives.
        for cid in held:
            prior = find(rows,cid,'claim')
            candidate = dict(prior,ts=None)
            if 'resume' in prior['hooks'] and not denied(ledger.cfg,mode,candidate,requested,reserved,now):
                changed.append([cid,'resume'])
        return dict(type='mode',mode=mode,requested=requested,previous=old,source=source,
                    reason=args.reason if args else 'Arizona clock',covered=covered,
                    until=None,on_word_of=args.on_word_of if args else 'calendar',
                    owner_words=args.owner_words if args else None,reserved_gpu=reserved,actions=changed)
    return ledger.commit(update)


def dispatch(ledger):
    """Reserve before dispatch. Hooks must tolerate replay after a crash.
    A maximum of three attempts applies to a given event/claim/action."""
    events = [r for r in ledger.read() if r.get('actions')]
    results = []
    for event in events:
        for cid, action in event['actions']:
            key = event['id']+'/'+cid+'/'+action
            def reserve(rows):
                latest_hooks = latest(rows,'hook','key')
                last = latest_hooks.get(key)
                if last and last['status'] in ('ok','obsolete','exhausted'):
                    return None
                window = timedelta(seconds=ledger.cfg['hook_timeout']+20)
                active = latest_hooks.values()
                if any(h['claim']==cid and h['status']=='running' and timestamp()-iso(h['ts'])<window
                       for h in active):
                    return None
                stable = state(ledger,rows)
                job = find(rows,cid,'claim')
                alive = any(c['id']==cid for c in stable['live'])
                obsolete = action not in job['hooks'] or (not alive and action!='resume')
                if action=='resume':
                    obsolete |= cid not in held_claims(rows) or blocked(ledger.cfg,stable,dict(job,ts=None))
                elif action=='hold':
                    obsolete |= not blocked(ledger.cfg,stable,job)
                if action!='flags':
                    obsolete |= any(r['seq']>event['seq'] and r['type']=='mode' and
                                    any(h[0]==cid for h in r['actions']) for r in rows)
                if last and not obsolete and timestamp()-iso(last['ts'])<window:
                    return None
                count = sum(1 for r in items(rows,'hook') if r['key']==key and r['status']=='running')
                # A crashed client can leave a hold without a receipt. If
                # its target disappeared or the mode cleared, do not guess
                # whether the pause took effect. Warn its owner once before
                # retiring the attempt, even across another interruption.
                if obsolete and action=='hold' and last and last['status']=='running':
                    alert = 'unconfirmed/'+last['id']
                    if not any(r['key']==alert for r in items(rows,'incident')):
                        return dict(type='incident',key=alert,kind='unconfirmed-hold',test=None,
                                    count=1,claims=[cid],attempt=last['id'],busy_cores=[],
                                    measured=None,declared=stable['declared'],cpu_equiv=None,actions=[])
                status = 'obsolete' if obsolete else 'exhausted' if count>=3 else 'running'
                return dict(type='hook',key=key,claim=cid,event=event['id'],action=action,
                            status=status,number=count+int(status=='running'))
            receipt = ledger.commit(reserve)
            if receipt and receipt['type']=='incident':
                results.append(receipt)
                receipt = ledger.commit(reserve)
            if not receipt or receipt['status']!='running':
                continue
            job = find(ledger.read(),cid,'claim')
            try:
                note = machine.hook(ledger,job,event,action) or ''
                status = 'ok'
            except (OSError,Refused,subprocess.SubprocessError) as error:
                note = str(error)[:800]
                status = 'failed' if receipt['number']<3 else 'exhausted'
            done = dict(type='hook',key=key,claim=cid,event=event['id'],action=action,
                        status=status,note=note,attempt=receipt['id'],number=receipt['number'])
            results.append(ledger.commit(lambda _:done))
    return results


def check_hooks(ledger):
    return [r for r in latest(ledger.read(),'hook','key').values()
            if r['status'] in ('failed','running','exhausted')]


def set_mode(ledger,args):
    row = transition(ledger,args)
    outcomes = dispatch(ledger)
    errors = check_hooks(ledger)
    require(not errors, 'mode recorded, check hooks ' + ','.join(r['id'] for r in errors))
    mode,manual,entry = policy(ledger.read(),timestamp())
    return dict(mode=mode, requested=manual, changed=bool(row), record=entry, hooks=outcomes)


def count_flags(path, prior=None):
    return matchlog.inspect(path,prior)[0]['flags']


def log_range(ledger, test, snap, observation, passive):
    """Remember a growing prefix for truncation checks across restarts.
    Block caches amortize WSL reads, including on long matches."""
    ref = test['registration']
    def save(rows):
        current = latest(rows,'test','name').get(test['name'])
        if not current or current['event']!='started':
            return None
        seen = [r for r in items(rows,'load') if r['test']==ref]
        claims = [r['id'] for r in snap['live']]
        n = snap['measured']
        if seen:
            prior = seen[-1]
            if (prior.get('log_state')==observation and claims==prior['claims'] and
                    prior.get('passive')==passive and min(r['measured'] for r in seen)<=n<=max(r['measured'] for r in seen)):
                return None
            if (prior.get('log_state') or {}).get('bytes',0)>observation['bytes']:
                return None
        return dict(type='load',test=ref,measured=n,declared=snap['declared'],
                    busy_cores=snap['busy_cores'],cpu_equiv=snap['cpu_equiv'],claims=claims,
                    log_state=observation,passive=passive)
    return ledger.commit(save)


def load_summary(rows, ref):
    seen = [r for r in items(rows,'load') if r['test']==ref]
    if not seen:
        return None
    return dict(min_busy=min(r['measured'] for r in seen),
                max_busy=max(r['measured'] for r in seen),
                samples=[r['id'] for r in seen])


def observe_once(ledger, passive=False):
    written = []
    mode = None if passive else transition(ledger)
    if mode:
        written.append(mode)
    rows = ledger.read()
    snap = state(ledger,rows,True)
    def incident(kind, key, claims, count=1, test=None):
        def decide(now):
            if any(r['key']==key for r in items(now,'incident')):
                return None
            actions = []
            if kind=='time-forfeit' and not passive:
                actions = [[r['id'],'flags'] for r in claims if 'flags' in r['hooks']]
            return dict(type='incident',key=key,kind=kind,test=test,count=count,
                        claims=[r['id'] for r in claims],busy_cores=snap['busy_cores'],
                        measured=snap['measured'],declared=snap['declared'],cpu_equiv=snap['cpu_equiv'],
                        passive=passive,actions=actions)
        row = ledger.commit(decide)
        if row:
            written.append(row)
    for job in snap['dead']:
        incident(job['reason'],'dead/'+job['id'],[job])
    for job in snap['live']:
        if job['overdue']:
            incident('lease-expired','lease/'+job['id']+'/'+job['until'],[job])
    gap = snap['measured']-snap['declared']
    if gap>=1:
        key = 'load/' + str(int(timestamp().timestamp()//60))
        incident('undeclared-load',key,snap['live'],gap)
    missing, flags = [], {}
    for test in latest(rows,'test','name').values():
        claims = snap['live']
        if test['event']=='started':
            prior = matchlog.previous(rows,test['registration'])
            try:
                obs = matchlog.inspect(test['log'],prior)[0]
                count = obs['flags']
                require(count<=test['cap'],'more forfeits than scheduled games')
            except (OSError,ValueError,MemoryError) as error:
                missing.append(test['name']+' '+str(error)[:200])
                incident('log-unavailable','log/'+test['registration'],claims,1,test['name'])
                continue
            log_range(ledger,test,snap,obs,passive)
        elif test['event']=='finished' and test['forfeits']:
            # A last-minute flag can land between the last tick and test finish.
            # Never send that incident to a job that started after this test.
            active = [r for r in items(rows,'load') if r['test']==test['registration']
                      and r.get('passive') is False]
            if not active:
                continue
            claims = [c for c in claims if c['seq'] < test['seq'] and c['id'] in active[-1]['claims']]
            count = test['forfeits']
        else:
            continue
        flags[test['name']] = count
        if passive:
            # Do not consume a flag ordinal that a real watcher should deliver.
            continue
        prefix = 'flag/'+test['registration']+'/'
        previous = max([r['count'] for r in items(rows,'incident') if r['key'].startswith(prefix)] or [0])
        for i in range(previous+1,count+1):
            incident('time-forfeit',prefix+str(i),claims,i,test['name'])
    hooks = [] if passive else dispatch(ledger)
    return dict(events=written,hooks=hooks,missing_logs=missing,passive=passive,flags=flags,
                load=snap['measured'],cpu_equiv=snap['cpu_equiv'],issues=check_hooks(ledger))


def watch(ledger, once, emit, passive=False):
    require(once or not passive,'observation-only samples require --once')
    if once:
        if passive:
            require(not state(ledger,ledger.read())['monitor'],'live observer already running')
        return observe_once(ledger,passive)
    require(os.name!='nt','run watch through the WSL wrapper')
    proof = {'pid':os.getpid()}
    def register(rows):
        snap = state(ledger,rows,extra=proof)
        require(not snap['monitor'],'monitor already running')
        ledger.ready()
        require(snap['token'],'missing monitor evidence')
        return dict(type='monitor',event='started',alive=proof,token=snap['token'])
    registration = ledger.commit(register)
    emit(registration)
    try:
        while True:
            start = time.monotonic()
            try:
                result = observe_once(ledger)
                if any(result[k] for k in ('events','hooks','missing_logs','issues')):
                    emit(result)
            except (ValueError,OSError,MemoryError,subprocess.SubprocessError) as error:
                emit({'error':str(error)[:500]})
            time.sleep(max(1.,60.-(time.monotonic()-start)))
    finally:
        ledger.commit(lambda _:dict(type='monitor',event='stopped',monitor=registration['id']))
