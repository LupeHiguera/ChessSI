"""Live WSL claims, mode policy and resource lending."""
from datetime import timedelta
import math
import re

import machine
from ledger import AZ, Refused, agent_name, cores, find, iso, items, latest, peak, require, timestamp, wire


def policy(rows, now):
    # A gaming hold never times out. A peak can mask it on screen, but
    # never grants a running trainer an exception while gaming.
    modes = items(rows,'mode')
    manual = next((e for e in reversed(modes) if e['source']=='manual'), None)
    requested = manual['requested'] if manual else 'normal'
    require(requested in ('normal','gaming-hold'), 'invalid manual mode, inspect history')
    return ('peak' if peak(now) else requested), requested, (modes[-1] if modes else None)


def denied(cfg, mode, job, requested=None, reserved_gpu=None, now=None):
    if mode=='peak':
        # Only a live pre-window trainer may finish. A new admission has
        # no timestamp. A hold still covers this job, on either device.
        if job['kind']=='train' and job.get('ts') and requested!='gaming-hold':
            start = (now or timestamp()).astimezone(AZ).replace(hour=16,minute=0,second=0,microsecond=0)
            if iso(job['ts']) < start:
                return False
        return True
    if mode=='gaming-hold':
        gpu = cfg['gaming_gpu']
        core = cfg.get('feeder_share',{}).get('core')
        exempt = (gpu!=reserved_gpu and job['gpu']==gpu and len(job['cores'])==1 and
                  (core is None or job['cores']==[core]) and job['kind'] in ('datagen','train','probe','analysis'))
        return not exempt
    return job['kind'] in cfg['modes'][mode]


def blocked(cfg, snap, job):
    return denied(cfg,snap['mode'],job,snap['requested'],snap.get('reserved_gpu'))


def effective_limits(cfg, rows):
    """Never raise the portable default implicitly. A local trial budget
    reverts on a flag, even when its context is incomplete."""
    limit = cfg['max_busy']
    if limit<=16:
        return limit, None
    trial = cfg['trial']
    since = find(rows,trial['after'])
    flag = next((r for r in reversed(rows) if r['seq']>since['seq'] and
                 ((r['type']=='incident' and r['kind']=='time-forfeit') or
                  (r['type']=='test' and r.get('forfeits',0)))),None)
    return (16,flag['id']) if flag else (limit,None)


def game_ceiling(snap, live):
    # The trial cap is shared by all games. Enforce it in either order,
    # including a multi-core trainer joining an existing match.
    if not snap['trial']:
        return math.inf
    trainers = sum(len(c['cores']) for c in live if c['kind']=='train')
    occupied = sum(int(c['busy']) for c in live if c['kind'] in ('match','gauntlet'))
    maximum = 12 if trainers>1 else 14 if snap['rollback'] else 15
    return maximum - occupied


def targets(rows):
    released = {e['claim'] for e in items(rows,'release')}
    renewed = latest(rows,'renew','claim')
    return [dict(c, until=renewed.get(c['id'],c)['until']) for c in items(rows,'claim')
            if c['id'] not in released]


def state(ledger, rows, measure=False, extra=None):
    cfg = ledger.cfg
    current = targets(rows)
    proofs = [r['alive'] for r in current]
    monitor = next((r for r in reversed(rows) if r['type']=='monitor'),None)
    if monitor and monitor['event']=='started':
        proofs.append(monitor['alive'])
    if extra:
        proofs.append(extra)
    facts = machine.observe(proofs,cfg['cores'],measure) if proofs or measure else {'tokens':{},'usage':{}}
    tokens = facts['tokens']
    now = timestamp()
    live, dead = [], []
    for row in current:
        if not row['token'] or tokens[wire(row['alive'])] != row['token']:
            dead.append(dict(row,reason='dead-claim'))
        else:
            live.append(dict(row,overdue=iso(row['until'])<=now))
    declared = round(sum(r['busy'] for r in live),6)
    active = sorted(int(i) for i,f in facts['usage'].items() if f > .5)
    undeclared = sorted(set(active).difference(*(r['cores'] for r in live)))
    total = round(sum(facts['usage'].values()),6) if measure else None
    occupied = max(declared, total or 0)
    mode, requested, prior = policy(rows,now)
    reserved = (prior or {}).get('reserved_gpu')
    limit, rollback = effective_limits(cfg,rows)
    running = bool(monitor and monitor['event']=='started' and
                   tokens.get(wire(monitor['alive'])) == monitor['token'])
    return dict(live=live, dead=dead, mode=mode, requested=requested,
                mode_record=prior['id'] if prior else None,
                recorded_mode=prior['mode'] if prior else 'normal',
                declared=declared, measured=total, cpu_equiv=total, usage=facts['usage'],
                overdue=[r['id'] for r in live if r['overdue']], reserved_gpu=reserved,
                uncovered=[r['id'] for r in live if denied(cfg,mode,r,requested,reserved,now)
                           and 'hold' not in r['hooks']],
                busy_cores=active, undeclared_cores=undeclared, in_use=occupied,
                max_busy=limit, trial=cfg['max_busy']>16, rollback=rollback,
                free=round(max(0,limit-occupied),6),
                overload=round(max(0,occupied-limit),6), monitor=running,
                token=tokens.get(wire(extra)) if extra else None,
                loans=[x for x in latest(rows,'loan','resource').values() if x['event']!='returned'])


def resources(job):
    result = {f'cpu:{i}' for i in job['cores']}
    if job['gpu'] is not None:
        result.add(f"gpu:{job['gpu']}")
    return result


def references(live):
    return ', '.join(c['key'] + ' ' + c['id'] for c in live) or 'no live claims'


def shared_role(cfg, job):
    """An opt-in single feeder can share with one capped, CPU-only analysis."""
    spec = cfg.get('feeder_share')
    if not spec or job['cores']!=[spec['core']]:
        return None
    if job['kind']=='analysis' and job['gpu'] is None and job['busy']<=spec['analysis_max']:
        return 'analysis'
    if job['kind']=='datagen' and job['gpu']==spec['gpu']:
        return 'feeder'
    return None


def conflicts(cfg, live, who, job):
    touching = [r for r in live if resources(r)&resources(job)]
    if len(touching)==1:
        other = touching[0]
        if (job.get('share_with')==other['agent'] and other.get('share_with')==who
                and {shared_role(cfg,job),shared_role(cfg,other)}=={'analysis','feeder'}
                and job['busy']+other['busy']<=1):
            return []
    return [r for r in touching if r['agent']!=who or r.get('share_with') or job.get('share_with')
            or r['timing_sensitive'] or job['timing_sensitive'] or job['gpu'] is not None]


def room(ledger, snap, who, job, until=None):
    live = snap['live']
    quiet = [r for r in live if r['quiet']]
    require(not quiet, 'quiet window ' + references(quiet))
    require(not blocked(ledger.cfg,snap,job),
            f"mode {snap['mode']} forbids {job['kind']} ({snap['mode_record'] or 'Arizona clock'})")
    overlap = conflicts(ledger.cfg,live,who,job)
    require(not overlap, 'core/GPU overlap ' + references(overlap))
    for loan in snap['loans']:
        if loan['event']=='started' and loan['resource'] in resources(job) and iso(loan['restart_by'])>timestamp():
            require(loan['to']==who and (not until or iso(until)<=iso(loan['restart_by'])),
                    'resource on loan or lease exceeds loan ' + loan['id'])
    if job['timing_sensitive'] or any(r['timing_sensitive'] for r in live):
        require(snap['in_use'] + job['busy'] <= snap['max_busy']+1e-9,
                f"budget {snap['in_use']} + {job['busy']} > {snap['max_busy']}, measured cores "
                f"{snap['busy_cores']}, " + references(live))
    if job['kind'] in ('gauntlet','match'):
        require(job['busy'] <= len(job['cores']) - 1, 'game slots require one spare core on the match set')
        require(job['busy'] <= game_ceiling(snap,live), 'game slots exceed local trial ceiling')
    elif job['kind']=='train':
        require(game_ceiling(snap,live+[job])>=0, 'trainer exceeds local trial ceiling '+references(live))


def slots(ledger, args):
    """A budget is a preview after the named lane stops. Claim again
    before starting work. A preview never releases or renews a claim."""
    who = agent_name(ledger.agent)
    snap = state(ledger,ledger.read(),True)
    ledger.ready()
    selected = cores(args.cores,ledger.cfg['cores'])
    matches = [r for r in snap['live'] if r['kind']=='match' and r['agent']==who]
    previous = None
    if args.replace:
        previous = next((r for r in matches if r['id']==args.replace),None)
        require(previous, 'replace requires own live match ' + args.replace)
    else:
        exact = [r for r in matches if r['cores']==selected]
        if len(exact)==1:
            previous = exact[0]
    others = [r for r in snap['live'] if r!=previous]
    # Do not subtract the full predecessor from a low sample. Subtract
    # at most what we saw on its pinned cores, capped at its declaration.
    credit = min(previous['busy'],sum(snap['usage'][str(i)] for i in previous['cores'])) if previous else 0
    used = max(sum(c['busy'] for c in others),snap['measured']-credit)
    allowance = min(len(selected)-1,max(0,game_ceiling(snap,others)),
                    max(0,math.floor(snap['max_busy']-used+1e-9)))
    why = None
    if allowance:
        job = dict(kind='match',timing_sensitive=True,quiet=False,gpu=None,cores=selected,busy=allowance)
        try:
            room(ledger,dict(snap,live=others,in_use=used),who,job)
        except Refused as error:
            allowance, why = 0, str(error)
    else:
        why = 'no spare game slot after measured and declared load'
    return dict(games=allowance, cores=selected, declared=snap['declared'], max_busy=snap['max_busy'],
                mode=snap['mode'], claims=[c['id'] for c in snap['live']], reason=why,
                replace=previous['id'] if previous else None, measured=snap['measured'],
                considered=round(used,6), rollback=snap['rollback'])


def admission(ledger, args, save):
    ledger.read()
    ledger.ready()
    cfg = ledger.cfg
    who = agent_name(ledger.agent)
    selected = cores(args.cores, cfg['cores'])
    match = args.kind in ('match','gauntlet')
    busy = float(args.busy if args.busy is not None else len(selected)-int(match))
    require(0 < busy <= len(selected) and (not match or busy.is_integer()),
            'busy must fit the core set, with whole games for a match')
    require(args.gpu is None or str(args.gpu) in cfg['gpus'], 'unknown GPU')
    job = dict(kind=args.kind,cores=selected,busy=busy,gpu=args.gpu,
               timing_sensitive=match or args.timing_sensitive,quiet=args.quiet or args.kind=='gauntlet')
    if getattr(args,'share_with',None):
        require(agent_name(args.share_with)!=who and shared_role(cfg,job),
                'sharing requires a configured single feeder or capped analysis')
        job['share_with'] = args.share_with
    if save:
        require(re.fullmatch('[A-Za-z0-9:_.-]{1,128}',args.key), 'claim key required')
        proof = {'tmux':args.tmux} if args.tmux else {'pid':args.pid}
    else:
        proof = None

    def decide(rows):
        require(ledger.cfg==cfg,'config changed, repeat admission')
        ledger.ready()
        snap = state(ledger,rows,True,proof)
        if save:
            previous = next((c for c in snap['live'] if c['key']==args.key),None)
            if previous:
                require(previous['agent']==who, 'key belongs to another agent ' + previous['id'])
                return find(rows,previous['id'])
        ledger.ready()
        room(ledger,snap,who,job,args.until if save else None)
        if not save:
            return dict(allowed=True, in_use=snap['in_use'], measured=snap['measured'],
                        busy_cores=snap['busy_cores'], cpu_equiv=snap['cpu_equiv'],
                        free=snap['free'], mode=snap['mode'], busy=busy)
        require(iso(args.until)>timestamp(), 'lease must end in the future')
        require(snap['token'], 'claim needs a live WSL PID or tmux session')
        hooks, hashes = {}, {}
        for name in ('hold','resume','flags'):
            path = getattr(args,name)
            if path:
                hooks[name], hashes[name] = machine.script(ledger.root,who,path)
        return dict(type='claim',key=args.key,**job,until=args.until,alive=proof,token=snap['token'],
                    hooks=hooks,hook_hashes=hashes,note=args.note,observed=snap['measured'],
                    config_sha256=ledger.settings['config_sha256'])

    return ledger.commit(decide) if save else decide(ledger.read())


def lease(ledger, args):
    def edit(rows):
        original = find(rows,args.id,'claim')
        require(ledger.agent == original['agent'], 'only claimant may change ' + args.id)
        if args.command in ('release','cancel-resume'):
            kind = 'release' if args.command=='release' else 'resume-cancelled'
            prior = latest(rows,kind,'claim').get(args.id)
            if prior:
                return prior
            # A launched hook is an external side effect. Do not promise
            # cancellation after dispatch has already reserved its start.
            for h in latest(rows,'hook','key').values():
                if h['claim']==args.id and h['action']=='resume' and h['status']=='running':
                    require(timestamp()-iso(h['ts'])>=timedelta(seconds=ledger.cfg['hook_timeout']+20),
                            'resume in progress, check job before cancellation '+h['id'])
            if kind=='release':
                return dict(type=kind,claim=args.id)
            require(args.note.strip(),'explain why this claim must not resume')
            return dict(type=kind,claim=args.id,note=args.note)
        snap = state(ledger,rows)
        c = next((r for r in snap['live'] if r['id']==args.id),None)
        require(c, 'cannot renew dead or released ' + args.id)
        require(iso(args.until)>timestamp(),'renew must end in the future')
        require(iso(args.until) > iso(c['until']), 'renew must extend ' + args.id)
        for loan in snap['loans']:
            if loan['event']=='started' and loan['resource'] in resources(c):
                require(iso(args.until)<=iso(loan['restart_by']), 'renew exceeds loan ' + loan['id'])
        return dict(type='renew',claim=args.id,until=args.until)
    return ledger.commit(edit)


def loan(ledger, args):
    def edit(rows):
        loans = latest(rows,'loan','resource')
        now = timestamp()
        if args.action=='offer':
            resource = args.resource
            m = re.fullmatch(r'(cpu|gpu):(\d+)',resource)
            require(m and str(int(m[2]))==m[2] and
                    (m[2] in ledger.cfg['gpus'] if m[1]=='gpu' else int(m[2]) < ledger.cfg['cores']),
                    'choose cpu:N or gpu:N')
            old = loans.get(resource)
            if old and old['event']!='returned':
                require(iso(old['restart_by']) <= now, 'outstanding loan ' + old['id'])
            start = iso(args.start)
            require(ledger.agent != agent_name(args.to) and args.minutes > 0,'loan participants or duration')
            last = start+timedelta(minutes=args.minutes)
            if args.restart_by:
                require(iso(args.restart_by)==last, 'restart deadline differs from duration')
            require(last>now,'expired loan')
            return dict(type='loan',event='offered',resource=resource,to=args.to,
                        **{'from':ledger.agent},start=args.start,minutes=args.minutes,restart_by=last.isoformat())
        ref = find(rows,args.id,'loan')
        item = loans[ref['resource']]
        root = ref.get('offer',ref['id'])
        require(root==item.get('offer',item['id']), 'superseded loan ' + ref['id'])
        require(ledger.agent in (item['from'],item['to']), 'loan participants only ' + root)
        if args.action=='start':
            require(item['event']=='offered' and iso(item['start'])<=now<iso(item['restart_by']),
                    'outside offered window ' + root)
        else:
            require(item['event']!='returned','loan already returned ' + root)
        live = [c for c in state(ledger,rows)['live'] if item['resource'] in resources(c)]
        require(not live,'release before transfer ' + references(live))
        data = {k:item[k] for k in ('resource','from','to','start','minutes','restart_by')}
        return dict(type='loan',event='started' if args.action=='start' else 'returned',offer=root,**data)
    return ledger.commit(edit)
