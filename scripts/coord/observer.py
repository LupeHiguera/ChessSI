"""Optional observation loop. The only control surface is the job's pinned script."""
from datetime import timedelta
import os
import re
import subprocess
import time

import machine
from ledger import (Refused, find, iso, items, latest, local_path, require, timestamp)
from resources import denied, policy, state


def transition(ledger, args=None):
    """Layer peak above a manual hold. Expiry never overrides current peak."""
    def update(rows):
        now = timestamp()
        mode, saved, previous = policy(rows,now)
        old = previous['mode'] if previous else 'normal'
        source = 'manual' if args else 'calendar'
        requested = args.mode if args else saved
        if args:
            require(not args.until or iso(args.until)>now, 'mode expiry is in the past')
            previous_manual = next((m for m in reversed(items(rows,'mode'))
                                    if m['source']=='manual'),None)
            if saved==requested and previous_manual and args.until==previous_manual['until'] and old==mode:
                return None
            mode = 'peak' if policy([],now)[0]=='peak' else requested
        elif old==mode:
            return None
        changed = []
        for job in state(ledger,rows)['live']:
            was = denied(ledger.cfg,old,job)
            becomes = denied(ledger.cfg,mode,job)
            if was!=becomes:
                action = 'hold' if becomes else 'resume'
                if action in job['hooks']:
                    changed.append([job['id'],action])
        return dict(type='mode',mode=mode,requested=requested,previous=old,source=source,
                    reason=args.reason if args else 'Arizona peak or manual lease expiry',
                    until=args.until if args else None,on_word_of=args.on_word_of if args else 'calendar',
                    actions=changed)
    return ledger.commit(update)


def dispatch(ledger):
    """A crash after an external effect may replay it. Hooks must be idempotent."""
    events = [r for r in ledger.read() if r.get('actions')]
    results = []
    for event in events:
        for cid, action in event['actions']:
            key = event['id']+'/'+cid+'/'+action
            def reserve(rows):
                last = latest(rows,'hook','key').get(key)
                # Opposite transitions must never execute concurrently on one job.
                active = latest(rows,'hook','key').values()
                if any(h['claim']==cid and h['key']!=key and h['status']=='running' and
                       timestamp()-iso(h['ts']) < timedelta(seconds=ledger.cfg['hook_timeout']+15)
                       for h in active):
                    return None
                if last and last['status'] in ('ok','obsolete'):
                    return None
                recent = last and timestamp()-iso(last['ts'])<timedelta(seconds=ledger.cfg['hook_timeout']+15)
                if recent and last['status']=='running':
                    return None
                stable = state(ledger,rows)
                claim = next((c for c in stable['live'] if c['id']==cid),None)
                obsolete = (not claim or action not in claim['hooks'] or
                            (action!='flags' and any(r['seq']>event['seq'] and r['type']=='mode'
                             and any(h[0]==cid for h in r['actions']) for r in rows)))
                if not obsolete and action!='flags':
                    obsolete = (action=='hold')!=denied(ledger.cfg,stable['mode'],claim)
                if recent and not obsolete:
                    return None
                return dict(type='hook',key=key,claim=cid,event=event['id'],action=action,
                            status='obsolete' if obsolete else 'running')
            receipt = ledger.commit(reserve)
            if not receipt or receipt['status']=='obsolete':
                continue
            job = find(ledger.read(),cid,'claim')
            try:
                machine.hook(ledger,job,event,action)
                status,note = 'ok',''
            except (OSError,Refused,subprocess.SubprocessError) as error:
                status,note = 'failed',str(error)[:250]
            done = dict(type='hook',key=key,claim=cid,event=event['id'],action=action,
                        status=status,note=note,attempt=receipt['id'])
            results.append(ledger.commit(lambda _:done))
    return results


def check_hooks(ledger):
    return [r for r in latest(ledger.read(),'hook','key').values()
            if r['status'] in ('failed','running')]


def set_mode(ledger,args):
    row = transition(ledger,args)
    outcomes = dispatch(ledger)
    errors = check_hooks(ledger)
    require(not errors, 'mode recorded, check hooks ' + ','.join(r['id'] for r in errors))
    mode,manual,entry = policy(ledger.read(),timestamp())
    return dict(mode=mode, requested=manual, changed=bool(row), record=entry, hooks=outcomes)


def count_flags(path):
    data = local_path(path).read_bytes()
    # Wait for a complete log line, even if the writer is in the middle of a flush.
    return sum(bool(re.search(rb'loses on time|time forfeit',s,re.I))
               for s in data[:data.rfind(b'\n')+1].splitlines())


def log_range(ledger, test, snap):
    """Keep the observed load envelope without a new record for every tick."""
    ref = test['registration']
    def save(rows):
        current = latest(rows,'test','name').get(test['name'])
        if not current or current['event']!='started':
            return None
        seen = [r for r in items(rows,'load') if r['test']==ref]
        claims = [r['id'] for r in snap['live']]
        n = snap['measured']
        if seen and min(r['measured'] for r in seen)<=n<=max(r['measured'] for r in seen):
            if claims==seen[-1]['claims']:
                return None
        return dict(type='load',test=ref,measured=n,declared=snap['declared'],
                    busy_cores=snap['busy_cores'],cpu_equiv=snap['cpu_equiv'],claims=claims)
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
        incident(job['reason'],'lease/'+job['id'],[job])
    gap = snap['measured']-snap['declared']
    if gap>=1:
        key = 'load/' + str(int(timestamp().timestamp()//60))
        incident('undeclared-load',key,snap['live'],gap)
    missing, flags = [], {}
    for test in latest(rows,'test','name').values():
        claims = snap['live']
        if test['event']=='started':
            log_range(ledger,test,snap)
            try:
                count = count_flags(test['log'])
            except OSError:
                missing.append(test['name'])
                continue
        elif test['event']=='finished' and test['forfeits']:
            # A last-minute flag can land between the last tick and test finish.
            # Never send that incident to a job that started after this test.
            claims = [c for c in claims if c['seq'] < test['seq']]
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
            except (ValueError,OSError,subprocess.SubprocessError) as error:
                emit({'error':str(error)[:500]})
            time.sleep(max(1.,60.-(time.monotonic()-start)))
    finally:
        ledger.commit(lambda _:dict(type='monitor',event='stopped',monitor=registration['id']))
