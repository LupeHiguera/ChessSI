"""Live WSL claims, mode policy and resource lending."""
from datetime import timedelta
import math
import re

import machine
from ledger import agent_name, cores, find, iso, items, latest, peak, require, timestamp, wire


def policy(rows, now):
    # A clock transition must never forget a manual gaming hold.
    modes = items(rows,'mode')
    manual = next((e for e in reversed(modes) if e['source']=='manual'), None)
    requested = 'normal'
    if manual and (not manual['until'] or iso(manual['until']) > now):
        requested = manual['requested']
    return ('peak' if peak(now) else requested), requested, (modes[-1] if modes else None)


def denied(cfg, mode, job):
    if mode == 'gaming-hold' and job['gpu'] == cfg['gaming_gpu']:
        # A GPU tag must not turn an ordinary build or a full CPU job into a feeder.
        if job['kind'] in ('datagen','train','probe','analysis') and len(job['cores']) == 1:
            return False
    return job['kind'] in cfg['modes'][mode]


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
        if iso(row['until']) <= now:
            dead.append(dict(row,reason='lease-expired'))
        elif not row['token'] or tokens[wire(row['alive'])] != row['token']:
            dead.append(dict(row,reason='dead-claim'))
        else:
            live.append(row)
    declared = round(sum(r['busy'] for r in live),6)
    active = sorted(int(i) for i,f in facts['usage'].items() if f > .5)
    undeclared = sorted(set(active).difference(*(r['cores'] for r in live)))
    occupied = max(declared, len(active))
    total = round(sum(facts['usage'].values()),3) if measure else None
    mode, requested, prior = policy(rows,now)
    running = bool(monitor and monitor['event']=='started' and
                   tokens.get(wire(monitor['alive'])) == monitor['token'])
    return dict(live=live, dead=dead, mode=mode, requested=requested,
                mode_record=prior['id'] if prior else None,
                recorded_mode=prior['mode'] if prior else 'normal',
                declared=declared, measured=len(active) if measure else None, cpu_equiv=total,
                uncovered=[r['id'] for r in live if denied(cfg,mode,r) and 'hold' not in r['hooks']],
                busy_cores=active, undeclared_cores=undeclared, in_use=occupied,
                max_busy=cfg['max_busy'], free=round(max(0,cfg['max_busy']-occupied),6),
                overload=round(max(0,occupied-cfg['max_busy']),6), monitor=running,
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
    return [r for r in touching if r['agent']!=who or r.get('share_with') or job.get('share_with')]


def room(ledger, snap, who, job, until=None):
    live = snap['live']
    quiet = [r for r in live if r['quiet']]
    require(not quiet, 'quiet window ' + references(quiet))
    require(not denied(ledger.cfg,snap['mode'],job),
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


def slots(ledger, args):
    snap = state(ledger,ledger.read())
    selected = cores(args.cores,ledger.cfg['cores'])
    allowance = min(len(selected)-1, max(0,math.floor(snap['max_busy']-snap['declared']+1e-9)))
    return dict(games=allowance, cores=selected, declared=snap['declared'], max_busy=snap['max_busy'],
                mode=snap['mode'], claims=[c['id'] for c in snap['live']])


def admission(ledger, args, save):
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
        snap = state(ledger,rows,True,proof)
        if save:
            previous = next((c for c in snap['live'] if c['key']==args.key),None)
            if previous:
                require(previous['agent']==who, 'key belongs to another agent ' + previous['id'])
                return find(rows,previous['id'])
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
                    hooks=hooks,hook_hashes=hashes,note=args.note,observed=snap['measured'])

    return ledger.commit(decide) if save else decide(ledger.read())


def lease(ledger, args):
    def edit(rows):
        original = find(rows,args.id,'claim')
        require(ledger.agent == original['agent'], 'only claimant may change ' + args.id)
        if args.command=='release':
            return latest(rows,'release','claim').get(args.id) or dict(type='release',claim=args.id)
        snap = state(ledger,rows)
        c = next((r for r in snap['live'] if r['id']==args.id),None)
        require(c, 'cannot renew dead, released or expired ' + args.id)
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
