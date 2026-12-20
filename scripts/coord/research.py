"""Experiment lifecycle, frozen forecasts and private owner review queue."""
from collections import defaultdict
from itertools import combinations
import csv
import json
import math
import os
import re
from statistics import mean
import subprocess

from ledger import HERE, iso, items, latest, local_path, require, wsl_path
from observer import load_summary
import matchlog

FAMILIES = ('recipe','net-arch','data','search','eval','speed','repair','tooling')


def finite(x):
    require(x is not None and math.isfinite(x), 'finite number required')
    return x


def numbers(spec, n, convert):
    require(spec, 'missing numeric list')
    values = [convert(x) for x in spec.strip('[]').split(',')]
    require(len(values)==n and all(math.isfinite(v) for v in values), f'need {n} numbers')
    return values


def identity(spec):
    require(spec, 'both engine identities are required')
    if spec.startswith('{'):
        data = json.loads(spec)
    else:
        ref, net, bench = spec.split(',')
        data = dict(ref=ref,net=net,bench=int(bench))
    require(isinstance(data, dict) and set(data)=={'ref','net','bench'} and
            re.fullmatch('[0-9a-fA-F]{7,64}',data['ref']) and
            re.fullmatch('[0-9a-fA-F]{7,64}',data['net']) and
            type(data['bench']) is int and data['bench']>0, 'need COMMIT,NET_HASH,BENCH')
    return data


def resolve(rows, key):
    for row in reversed(items(rows,'test')):
        if key in (row['name'],row['id'],row.get('registration')):
            if key == row['id'] and row['event']!='registered':
                return latest(rows,'test','name')[row['name']]
            return row
    raise ValueError(f'unknown test {key}')


def family_cost(tests):
    """Do not convert games or elapsed time to CPU time. Report coverage."""
    groups = defaultdict(list)
    for t in tests:
        if t['event'] in ('finished','stopped'):
            groups[t['family']].append(t)
    result = {}
    for family, group in groups.items():
        finished = [t for t in group if t['event']=='finished']
        passes = [t for t in finished if t['verdict']=='H1']
        priced = [t for t in group if t.get('core_hours')]
        hours = sum(t['core_hours'] for t in priced)
        covered = len(priced)==len(group) and hours > 0
        # Selection biases this quantity. It is a screening statistic, not
        # transferable or additive Elo. Include failed, capped and stopped time.
        rate = sum(t['elo'] for t in passes)/hours if covered else None
        result[family] = dict(finished=len(finished),stopped=len(group)-len(finished),
                              evidence_lost=sum(bool(t.get('evidence_lost')) for t in group),
                              conflicting_logs=sum(bool(t.get('conflicting_log')) for t in group),
                              passed=len(passes),games=sum(t.get('games',0) for t in group),
                              forfeits=sum(t.get('forfeits',0) for t in group),
                              pass_rate=len(passes)/len(finished) if finished else None,
                              priced=len(priced),reported_core_hours=hours,
                              selected_elo_per_core_hour=rate)
    return result


def underway(path):
    """Close the gap between a launch and a lagging read-only reporter."""
    try:
        with local_path(path).open('rb') as f:
            return any(line.startswith((b'Started game ',b'Finished game ')) for line in f)
    except FileNotFoundError:
        return False


def check_conflict(current, prior, digest):
    evidence,_,_,size = matchlog.inspect(current['log'],prior)
    require(matchlog.conflict(evidence),'expected a contradictory end, review the finished result')
    require(evidence['bytes']==size and evidence['sha256']==digest,
            'review the complete current log hash')
    return evidence


def conflict_reviewer(ledger, trial):
    # Only the other named participant in a two-agent installation. Identities
    # are cooperative, not authenticated. A new session name is not a peer.
    people = ledger.cfg.get('holders',{}).get('cores',{})
    require(isinstance(people,dict) and len(people)==2 and trial['agent'] in people,
            'two known agents required to review conflicting evidence')
    return next(person for person in people if person!=trial['agent'])


def test(ledger, args):
    name = args.name or args.ref
    require(name and re.fullmatch(r'[\w.+-]+',name), 'name the test')
    def transition(rows):
        if args.action=='register':
            require(name not in latest(rows,'test','name'), 'test name already registered ' + name)
            require(args.family and args.cap and args.cap>0 and args.log and args.tc,
                    'registration needs family, game cap, clock and log')
            a,b = numbers(args.bounds,2,float)
            require(a<b and args.cap%2==0,'inverted SPRT bounds or incomplete pair cap')
            require(0 < args.alpha < .5 and 0 < args.beta < .5, 'invalid SPRT error rates')
            return dict(type='test',event='registered',name=name,kind=args.kind,family=args.family,
                        new=identity(args.new),base=identity(args.base),tc=args.tc,bounds=[a,b],
                        alpha=args.alpha,beta=args.beta,cap=args.cap,log=wsl_path(local_path(args.log)),
                        note=args.note)
        prev = resolve(rows,name)
        require(prev['agent']==ledger.agent, 'test owner mismatch ' + prev['id'])
        data = {k:prev[k] for k in ('name','kind','family','new','base','tc','bounds','cap','log')}
        data['registration'] = prev.get('registration',prev['id'])
        data['alpha'],data['beta'] = prev.get('alpha',.05),prev.get('beta',.05)
        if args.action=='start':
            require(prev['event']=='registered','not awaiting start ' + prev['id'])
            return dict(type='test',event='started',**data)
        require(0<=args.games<=data['cap'],'game count outside registered cap')
        require(args.core_hours is None or finite(args.core_hours)>0,'positive CPU hours required')
        data['core_hours'] = args.core_hours
        data['load'] = load_summary(rows,data['registration'])
        if args.action=='stop':
            require(prev['event'] in ('registered','started'), 'already closed ' + prev['id'])
            require(args.note.strip(),'record why this trial stopped')
            require(prev['event']=='started' or args.games==0,'no games before test start')
            require(prev['event']=='started' or (not args.evidence_lost and args.conflicting_log is None),
                    'no started test to abandon')
            if prev['event']=='started':
                prior = matchlog.previous(rows,data['registration'])
                if args.conflicting_log is not None:
                    # A complete log with incompatible end markers is neither
                    # lost nor a valid verdict. Bind the manual review to the
                    # exact bytes, keeping raw counts outside verified totals.
                    evidence = check_conflict(data,prior,args.conflicting_log)
                    require(not args.games and args.core_hours is None,
                            'conflicting evidence has no verified games or price')
                    peer = conflict_reviewer(ledger,prev)
                    reviewed = next((r for r in reversed(rows) if r['type']=='review' and
                                     r['target']=='test:'+prev['name'] and r['agent']==peer),None)
                    require(reviewed and reviewed['seq']>prev['seq'] and
                            reviewed['verdict']=='no-objection' and
                            reviewed.get('registration')==data['registration'] and
                            reviewed.get('conflicting_log')==args.conflicting_log,
                            'need current peer review of this exact conflicting log by '+peer)
                    return dict(type='test',event='stopped',**data,note=args.note,games=0,
                                conflicting_log=True,review=reviewed['id'],
                                log_state=evidence,prior_observation=prior,
                                forfeits=evidence['flags'])
                try:
                    evidence = matchlog.inspect(data['log'],prior)[0]
                except (ValueError,OSError) as error:
                    # No unverified win, no silent erasure of a forecast,
                    # and no conversion of an intact verdict into a stop.
                    require(args.evidence_lost or
                            (isinstance(error,FileNotFoundError) and args.games==0 and not prior),
                            'missing evidence for a started match, review --evidence-lost')
                    # A changed prefix may still contain a complete result.
                    # Preserve conflicting evidence for review, never relabel it.
                    try:
                        now = matchlog.inspect(data['log'])[0]
                    except (ValueError,OSError):
                        now = None
                    require(not any(s and s.get('terminal') for s in (prior,now)),
                            'review the finished result instead of a stop')
                    flags = max((s['flags'] for s in (prior,now) if s),default=0)
                    data.update(evidence_lost=True,log_error=str(error)[:300],
                                prior_observation=prior,remaining_observation=now,forfeits=flags)
                else:
                    require(not evidence['terminal'],'record the finished result instead of a stop')
                    require(not args.evidence_lost,'log intact, supply the recorded game count')
                    require(args.games==evidence['games'],'stopped game count differs from log')
                    data.update(log_state=evidence,forfeits=evidence['flags'])
            return dict(type='test',event='stopped',**data,note=args.note,games=args.games)
        require(prev['event']=='started', 'not a running test ' + prev['id'])
        bins = numbers(args.ptnml,5,int)
        require(args.games and min(bins)>=0 and sum(bins)*2==args.games and args.verdict and
                0 <= args.forfeits <= args.games and finite(args.err)>=0, 'check verdict, pairs, error and flags')
        lo = math.log(data['beta']/(1-data['alpha']))
        hi = math.log((1-data['beta'])/data['alpha'])
        llr = finite(args.llr)
        # fastchess rounds its log to hundredths.
        if args.verdict=='CAP':
            require(args.games==data['cap'] and lo-.005<=llr<=hi+.005, 'invalid completed cap')
        else:
            require(llr>=hi-.005 if args.verdict=='H1' else llr<=lo+.005,
                    'LLR has not crossed the registered boundary')
        evidence = matchlog.final(data['log'],data,args,bins,matchlog.previous(rows,data['registration']))
        return dict(type='test',event='finished',**data,log_state=evidence,elo=finite(args.elo),err=args.err,
                    games=args.games,llr=llr,verdict=args.verdict,ptnml=bins,
                    forfeits=args.forfeits,note=args.note)
    return ledger.commit(transition)


def forecast(ledger, args):
    p,q = finite(args.p_pass),finite(args.p_fail)
    require(min(p,q)>=0 and p+q<=1 and args.why.strip(),'provide probabilities and rationale')
    def predict(rows):
        t = resolve(rows,args.test)
        ref = t.get('registration',t['id'])
        late = t['event']!='registered' or underway(t['log'])
        previous = next((r for r in items(rows,'forecast') if r['test']==ref and
                         r['agent']==ledger.agent and r['basis']==args.basis),None)
        return dict(type='forecast',test=ref,name=t['name'],p_pass=p,p_fail=q,
                    median_elo=finite(args.median_elo),basis=args.basis,why=args.why,
                    late=late,duplicate=previous['id'] if previous else None)
    return ledger.commit(predict)


def paired(calls):
    """Source A minus B on exactly the same trials. No winner threshold."""
    panel = defaultdict(dict)
    for call in calls:
        panel[call['source']][call['name']] = call
    comparisons = []
    for a,b in combinations(sorted(panel),2):
        shared = panel[a].keys() & panel[b].keys()
        if not shared:
            continue
        by_family = defaultdict(list)
        for key in sorted(shared):
            left,right = panel[a][key],panel[b][key]
            by_family[left['family']].append(left['brier']-right['brier'])
        deltas = [d for group in by_family.values() for d in group]
        comparisons.append(dict(a=a,b=b,shared=len(deltas),
                                 brier_a_minus_b=mean(deltas),
                                 family_mean=mean(mean(ds) for ds in by_family.values()),
                                 a_lower=sum(x<0 for x in deltas),b_lower=sum(x>0 for x in deltas),
                                 ties=sum(x==0 for x in deltas),families=len(by_family)))
    return comparisons


def score(rows, only=None):
    """Pass by budget. Started stops are non-passes, identified separately.
    A cancellation before any start is excluded. Neither is an H0."""
    end = latest(rows,'test','name')
    if only is not None:
        names = set(only.split(','))
        require(names<=end.keys(),'unknown test in score filter')
        end = {k:v for k,v in end.items() if k in names}
    starts = {r['registration']:r for r in items(rows,'test') if r['event']=='started'}
    losses = defaultdict(lambda:defaultdict(list))
    calls, exclusions = [], []
    for f in items(rows,'forecast'):
        if f['name'] not in end:
            continue
        t = end[f['name']]
        start = starts.get(f['test'])
        if f['late'] or (start and f['seq']>=start['seq']):
            reason = 'late'
        elif f['duplicate']:
            reason = 'duplicate'
        elif not start or t['event'] not in ('finished','stopped'):
            reason = t['event']
        else:
            require(t['registration']==f['test'] and start['seq']<t['seq'], 'mismatched test')
            source = f['agent']+'/'+f['basis']
            outcome = t.get('verdict','STOPPED')
            loss = (f['p_pass']-int(outcome=='H1'))**2
            losses[source][t['family']].append(loss)
            calls.append(dict(forecast=f['id'],name=f['name'],source=source,family=t['family'],
                              outcome=outcome,brier=loss))
            continue
        exclusions.append(dict(forecast=f['id'],reason=reason))
    def summary(values):
        return dict(n=len(values),brier=mean(values))
    board = {}
    for who,families in losses.items():
        data = {k:summary(v) for k,v in families.items()}
        board[who] = dict(**summary([v for seq in families.values() for v in seq]),
                          families=data,family_mean=mean(v['brier'] for v in data.values()))
    timing = {}
    for t in end.values():
        start = starts.get(t.get('registration'))
        if start and t['event'] in ('finished','stopped') and 'ts' in start and 'ts' in t:
            elapsed = (iso(t['ts'])-iso(start['ts'])).total_seconds()
            timing[t['name']] = round(elapsed,3) if elapsed>=0 else None
    return dict(sources=board,calls=calls,excluded=exclusions,families=family_cost(end.values()),
                comparisons=paired(calls),receipt_elapsed_seconds=timing)


def past(path):
    """Read an earlier trials.tsv as an isolated retrospective, never live predictions."""
    with local_path(path).open(encoding='utf-8-sig') as stream:
        history = list(csv.DictReader(stream,delimiter='\t'))
    rows = []
    for row in history:
        if not row['class_p'] or row['outcome']=='STOP' or row.get('late','').strip().lower() in ('1','true','yes'):
            continue
        ref = row['key']
        require(row['outcome'] in ('H0','H1','CAP') and ref not in latest(rows,'test','name'),
                'invalid historical row ' + ref)
        for field,source in [('class_p','class'),('pooled','pooled')]:
            p = float(row[field])
            require(0<=p<=1,'invalid historical prediction')
            rows.append(dict(type='forecast',name=ref,test=ref,id=source+'-'+ref,agent=source,
                             basis='class-rule',p_pass=p,seq=len(rows)+1,late=False,duplicate=None))
        for event in ('started','finished'):
            rows.append(dict(type='test',event=event,registration=ref,name=ref,family=row['class'],
                             seq=len(rows)+1,verdict=row['outcome']))
    result = score(rows)
    result.pop('families')
    return dict(retrospective=True,**result)


def show(rows, key):
    current = resolve(rows,key)
    name = current['name']
    trial = [t for t in items(rows,'test') if t['name']==name]
    forecasts = [f for f in items(rows,'forecast') if f['name']==name]
    return dict(name=name,record=current,history=trial,forecasts=forecasts,
                load=load_summary(rows,trial[0]['id']),
                incidents=[e for e in items(rows,'incident') if e['test']==name],
                reviews=[e for e in items(rows,'review') if e['target']=='test:'+name],
                score=score(rows,name))


def sha(prefix):
    require(prefix and re.fullmatch('[0-9a-fA-F]{7,64}',prefix), 'provide a commit SHA')
    return prefix.lower()


def owner(ledger, args):
    command = args.command.replace('-','_')
    def record(rows):
        if command=='review':
            require(re.fullmatch(r'(?:pr:[1-9][0-9]*|test:[\w.+-]+)',args.target), 'review target')
            target = args.target
            extra = {}
            is_test = target.startswith('test:')
            if is_test:
                alias = resolve(rows,target[5:])
                trial = latest(rows,'test','name')[alias['name']]
                target = 'test:'+trial['name']
            if args.conflicting_log is not None:
                require(is_test and args.head is None,'conflicting log needs a test target without --head')
                require(trial['event']=='started','review a started test only')
                require(ledger.agent==conflict_reviewer(ledger,trial),'only the other agent may review the log')
                require(args.checked.strip() and args.why.strip(),'explain both checks and conclusion')
                ref = trial['registration']
                check_conflict(trial,matchlog.previous(rows,ref),args.conflicting_log)
                extra = dict(registration=ref,conflicting_log=args.conflicting_log)
            return dict(type='review',target=target,verdict=args.verdict,checked=args.checked,
                        why=args.why,head=sha(args.head) if args.head else None,**extra)
        require(args.pr>0, 'positive PR number')
        if command=='head':
            return dict(type='head',pr=args.pr,head=sha(args.head))
        if command=='merge_ready':
            require(args.bench>0, 'positive bench count')
            tests = args.tests.split(',')
            trials = [resolve(rows,name) for name in tests]
            tests = [t['name'] for t in trials]
            for trial in trials:
                require(trial['event']=='finished' and trial['verdict']=='H1','unpassed test '+trial['id'])
            matches = [t for t in trials if t['new']['bench']==args.bench]
            require(matches,'bench differs from every passed challenger '+','.join(t['id'] for t in trials))
            return dict(type=command,pr=args.pr,head=sha(args.head),bench=args.bench,after=args.after,
                        candidates=[t['new'] for t in matches],tests=tests,note=args.note)
        require(ledger.agent==args.heard_by and args.owner_words.strip(),
                'merged is a receipt from the direct listener only')
        ticket = latest(rows,'merge_ready','pr').get(args.pr)
        require(ticket and not any(r.get('ticket')==ticket['id'] for r in items(rows,'merged')),
                'a current pending merge-ready ticket is required')
        actual = remote(args.pr)
        require(actual and actual['headRefOid']==ticket['head'] and actual.get('state')=='MERGED' and
                (actual.get('mergeCommit') or {}).get('oid')==sha(args.commit),
                'cannot verify exact merged head and commit with GitHub')
        return dict(type='merged',pr=args.pr,commit=sha(args.commit),head=ticket['head'],
                    ticket=ticket['id'],verified=True,owner_words=args.owner_words,heard_by=args.heard_by)
    return ledger.commit(record)


def remote(pr):
    """Read only. Installed wrappers set GH_REPO outside a checkout."""
    for tool in ('gh','gh.exe'):
        try:
            repository = os.getenv('GH_REPO')
            option = ['--repo',repository] if repository else []
            p = subprocess.run([tool,'pr','view',str(pr),*option,'--json','headRefOid,state,mergeCommit'],
                               cwd=HERE, env=dict(os.environ,GH_PROMPT_DISABLED='1'),
                               timeout=8,capture_output=True,text=True)
            if not p.returncode:
                data = json.loads(p.stdout)
                if isinstance(data,dict) and re.fullmatch('[0-9a-f]{40}',data.get('headRefOid','')):
                    return data
        except (OSError,ValueError,TypeError,subprocess.TimeoutExpired):
            pass
    return None


def pending(rows, refresh=False):
    merged = latest(rows,'merged','pr')
    observed = latest(rows,'head','pr')
    queue = []
    for pr,item in latest(rows,'merge_ready','pr').items():
        receipt = merged.get(pr,{})
        if (receipt.get('ticket')==item['id'] and receipt.get('head')==item['head'] and
                receipt.get('verified') and receipt['seq']>item['seq']):
            continue
        checked = remote(pr) if refresh else None
        head = checked['headRefOid'] if checked else None
        source = 'live' if head else 'unknown'
        if not head and pr in observed and observed[pr]['seq']>item['seq']:
            head,source = observed[pr]['head'],'local observation'
        actual = item['head']
        changed = not (head.startswith(actual) or actual.startswith(head)) if head else None
        reviews = [r for r in items(rows,'review') if r['target']=='pr:'+str(pr)]
        starts = {x['name']:x for x in items(rows,'test') if x['event']=='finished'}
        reports = [r for r in reviews if not r['head'] or r['head']==actual]
        verdicts = latest(reports,'review','agent')
        objections = [r['id'] for r in verdicts.values() if r['verdict']=='objection']
        tests = [starts[name] for name in item['tests'] if name in starts]
        checks = [r for r in items(rows,'review') if r['target'] in {'test:'+t['name'] for t in tests}]
        queue.append(dict(item,current_head=head,head_source=source,changed=changed,
                          reviews=reviews,objections=objections,test_reviews=checks,
                          pr_state=checked.get('state') if checked else None,
                          verified=source=='live' and head==actual and checked.get('state')=='OPEN'))
    return queue
