#!/usr/bin/env python3
"""Coordinate ChessSI on one desktop. Each process exits after its request."""

import argparse
from collections import Counter
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import inbox
import machine
import matchlog
import observer
import research
import resources
from ledger import (HERE,KINDS,MODES,Ledger,Refused,agent_name,find,home,items,latest,load,
                    require,timestamp,wire,wsl_path)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refused(message)


def options(argv):
    common = Parser(add_help=False,allow_abbrev=False)
    common.add_argument('--json',action='store_true')
    common.add_argument('--agent','--from',dest='agent',default=os.getenv('COORD_AGENT'))
    common.add_argument('--session',default=os.getenv('COORD_SESSION') or f'cli-{os.getpid()}')
    common.add_argument('--home',default=None)
    args,tail = common.parse_known_args(argv)
    # argparse would otherwise treat the simplification bound -5,0 as a flag.
    if '--bounds' in tail:
        j = tail.index('--bounds')
        if j+1<len(tail) and tail[j+1].startswith('-') and ',' in tail[j+1]:
            tail[j:j+2] = ['--bounds='+tail[j+1]]
    parser = Parser(prog='coord',description=__doc__,allow_abbrev=False,epilog=
                    'Global flags anywhere: --home PATH --agent NAME --session NAME --json')
    commands = parser.add_subparsers(dest='command',required=True)

    def sub(name,**kwargs):
        return commands.add_parser(name,allow_abbrev=False,**kwargs)

    def words(cmd,*names):
        for name in names:
            cmd.add_argument('--'+name,required=True)

    sub('init')
    sub('rebuild')
    words(sub('config-record'),'sha256','reason')
    sub('status')
    sub('read').add_argument('id')
    for kind in ('preflight','claim'):
        p = sub(kind)
        words(p,'kind','cores')
        p.add_argument('--gpu',type=int)
        p.add_argument('--busy',type=float)
        p.add_argument('--timing-sensitive',action='store_true')
        p.add_argument('--quiet',action='store_true')
        p.add_argument('--share-with',help='reciprocal single-core feeder sharing by agreement')
        if kind=='claim':
            words(p,'key','until')
            evidence = p.add_mutually_exclusive_group(required=True)
            evidence.add_argument('--pid',type=int)
            evidence.add_argument('--tmux')
            for k in ('hold','resume','flags'):
                p.add_argument('--'+k)
            p.add_argument('--note',default='')
    p = sub('budget')
    words(p,'cores')
    p.add_argument('--replace',help='preview after this own match ends')
    p = sub('cancel-resume')
    words(p,'note')
    p.add_argument('id')
    for k in ('release','renew','correct'):
        p = sub(k)
        p.add_argument('id')
        if k=='renew':
            words(p,'until')
        elif k=='correct':
            words(p,'note')

    p = sub('send')
    words(p,'to','body-file')
    p.add_argument('--re')
    p.add_argument('--thread',default='general')
    p.add_argument('--needs-reply',action='store_true')
    p.add_argument('--relay',action='store_true')
    p.add_argument('--verbatim-file')
    p.add_argument('--heard-at')
    p.add_argument('--heard-by')
    p.add_argument('--channel',default='phone')
    sub('inbox').add_argument('--unread',action='store_true')
    sub('outbox').add_argument('--unacked',action='store_true')
    p = sub('ack-incident')
    p.add_argument('id')
    words(p,'note')
    p = sub('ack')
    p.add_argument('id')
    p.add_argument('--status',required=True,choices=['read','done','declined'])
    p.add_argument('--note',default='')
    p = sub('wait')
    p.add_argument('--timeout',type=float)
    p.add_argument('--after')
    p.add_argument('--codex',action='store_true',help='request a read-only session for one reply request')
    p.add_argument('--workspace',default=str(HERE.parents[1]))
    p.add_argument('--dry-run',action='store_true')
    p = sub('mode')
    p.add_argument('mode',nargs='?',choices=MODES)
    p.add_argument('--reason',default='manual')
    p.add_argument('--until')
    p.add_argument('--on-word-of')
    p.add_argument('--owner-words',help='direct verbatim instruction to clear a hold')
    p.add_argument('--relay',help='receipt ID for the fresh direct instruction')
    p.add_argument('--reserved-gpu',type=int,help='card used for gaming')
    p = sub('watch')
    p.add_argument('--once',action='store_true')
    p.add_argument('--observe-only',action='store_true',help='one sample without dispatch or mode changes')
    p = sub('loan')
    q = p.add_subparsers(dest='action',required=True)
    r = q.add_parser('offer')
    words(r,'resource','to','start')
    r.add_argument('--minutes',type=int,required=True)
    r.add_argument('--restart-by')
    for action in ('start','return'):
        q.add_parser(action).add_argument('id')

    p = sub('test')
    q = p.add_subparsers(dest='action',required=True)
    q.add_parser('show',allow_abbrev=False).add_argument('ref')
    for action in ('register','start','finish','stop'):
        r = q.add_parser(action,allow_abbrev=False)
        r.add_argument('ref',nargs='?')
        r.add_argument('--name')
        r.add_argument('--note',default='')
        if action in ('stop','finish'):
            r.add_argument('--core-hours',type=float,help='measured CPU cost for the entire test')
        if action=='register':
            r.add_argument('--alpha',type=float,default=.05)
            r.add_argument('--beta',type=float,default=.05)
            r.add_argument('--kind',default='gainer')
            r.add_argument('--family',choices=research.FAMILIES,required=True)
            words(r,'new','base','tc','bounds','log')
            r.add_argument('--cap',type=int,required=True,help='games, not pairs')
        elif action=='finish':
            r.add_argument('--games',type=int,required=True)
            for key in ('elo','err','llr'):
                r.add_argument('--'+key,type=float,required=True)
            r.add_argument('--ptnml',required=True)
            r.add_argument('--verdict',choices=('H1','H0','CAP'),required=True)
            r.add_argument('--forfeits',type=int,required=True)
        elif action=='stop':
            r.add_argument('--games',type=int,default=0)
            reason = r.add_mutually_exclusive_group()
            reason.add_argument('--evidence-lost',action='store_true',
                                help='record an abandoned run with a damaged or missing log')
            reason.add_argument('--conflicting-log',metavar='SHA256',
                                help='stop a reviewed contradictory log, no verified games or verdict')
    p = sub('forecast')
    words(p,'test','why')
    for key in ('p-pass','p-fail','median-elo'):
        p.add_argument('--'+key,required=True,type=float)
    p.add_argument('--basis',choices=('judgment','class-rule'),default='judgment')
    p = sub('review')
    words(p,'target','checked','why')
    p.add_argument('--verdict',choices=('no-objection','objection'),required=True)
    p.add_argument('--head')
    p.add_argument('--conflicting-log',metavar='SHA256',
                   help='review the exact bytes of a contradictory log for another agent')
    scoring = sub('score').add_mutually_exclusive_group()
    scoring.add_argument('--trials')
    scoring.add_argument('--only',help='comma-separated test names')
    sub('owner-queue').add_argument('--offline',action='store_true')
    for name in ('merge-ready','merged','head'):
        p = sub(name,aliases=['merge_ready'] if name=='merge-ready' else [])
        p.add_argument('--pr',type=int,required=True)
        if name=='merged':
            words(p,'commit','owner-words','heard-by')
        else:
            words(p,'head')
        if name=='merge-ready':
            words(p,'tests')
            p.add_argument('--after',default='')
            p.add_argument('--note',default='')
            p.add_argument('--bench',type=int,required=True)
    p = sub('selftest')
    p.add_argument('--checks',default='all')
    p.add_argument('--load',action='store_true',help='enable C/J only in a scheduled no-match interval')
    p.add_argument('--load-core',type=int,default=18)
    p.add_argument('--deadline',help='ISO timestamp for the end of the no-match interval')
    return parser.parse_args(tail,namespace=args)


def snapshot(ledger):
    rows = ledger.read()
    s = resources.state(ledger,rows,True)
    s.update(ledger.config_status())
    s['release'] = HERE.name if HERE.parent.name=='releases' else 'source'
    installed = next((r for r in reversed(rows) if r['type']=='install'),None)
    s['installed'] = installed['release'] if installed else None
    s['activating'] = (ledger.pending_install() or {}).get('id')
    s['held'] = list(observer.held_claims(rows))
    s['resume_missing'] = [cid for cid in s['held'] if 'resume' not in find(rows,cid,'claim')['hooks']]
    mail = inbox.boxes(rows)
    s['unread'] = dict(Counter(x['to'] for x in mail if x['unread']))
    s['owe_reply'] = dict(Counter(x['to'] for x in mail if x['outstanding']))
    s['tests'] = []
    s['registered'] = []
    for test in latest(rows,'test','name').values():
        if test['event']=='registered':
            s['registered'].append(test['name'])
        if test['event']=='started':
            review_digest = None
            try:
                evidence = matchlog.inspect(test['log'],matchlog.previous(rows,test['registration']))[0]
                n = evidence['flags']
                if matchlog.conflict(evidence):
                    review_digest = evidence['sha256']
                phase = ('review' if review_digest else
                         'paused' if evidence['interrupted'] else
                         'awaiting receipt' if evidence['terminal'] else 'open')
            except (ValueError,MemoryError,OSError):
                n,phase = None,'unverified'
            s['tests'].append(dict(test,forfeits=n,phase=phase,review_digest=review_digest,
                                   load=observer.load_summary(rows,test['registration'])))
    s['owner'] = research.pending(rows)
    s['issues'] = observer.issues(ledger,rows)
    s['incidents'] = items(rows,'incident')[-5:]
    s['records'] = len(rows)
    s['mode_pending'] = s['recorded_mode']!=s['mode']
    s.pop('token')
    return s


def execute(ledger, args, emit):
    cmd = args.command
    if cmd=='init':
        ledger.init()
        return dict(home=str(ledger.root),config=ledger.cfg,**ledger.config_status())
    if ledger and (ledger.root/'active.json').is_file():
        # A development checkout must not become a second production
        # entry point, even when someone exports COORD_HOME globally.
        active = load(ledger.root/'active.json')
        require(HERE==ledger.root/'releases'/active['release'],
                'use the pinned launcher in '+str(ledger.root))
    if cmd=='rebuild':
        return ledger.rebuild()
    if ledger:
        ledger.read()
    if cmd=='config-record':
        return ledger.record_config(args.sha256,args.reason)
    if cmd=='status':
        return snapshot(ledger)
    if cmd=='read':
        return find(ledger.read(),args.id)
    if cmd=='budget':
        agent_name(ledger.agent)
        return resources.slots(ledger,args)
    if cmd in ('claim','preflight'):
        require(args.kind in KINDS,'choose kind '+','.join(KINDS))
        return resources.admission(ledger,args,cmd=='claim')
    if cmd in ('release','renew','cancel-resume'):
        return resources.lease(ledger,args)
    if cmd=='correct':
        def fix(rows):
            ref = find(rows,args.id)
            require(ref['agent']==ledger.agent,'only the author can correct '+args.id)
            return dict(type='correction',corrects=args.id,note=args.note)
        return ledger.commit(fix)
    if cmd=='send':
        return inbox.send(ledger,args)
    if cmd=='ack-incident':
        return observer.acknowledge(ledger,args)
    if cmd=='ack':
        return inbox.ack(ledger,args)
    if cmd in ('inbox','outbox'):
        return inbox.listing(ledger.read(),ledger.agent,args)
    if cmd=='wait':
        event = inbox.wait(ledger,args)
        if event and args.codex and event['type']=='msg' and event['needs_reply']:
            return inbox.wake(ledger,args,event)
        return event or dict(timeout=True)
    if cmd=='mode':
        if not args.mode:
            now,manual,record = resources.policy(ledger.read(),timestamp())
            return dict(mode=now,requested=manual,record=record)
        args.on_word_of = args.on_word_of or ledger.agent
        return observer.set_mode(ledger,args)
    if cmd=='watch':
        return observer.watch(ledger,args.once,emit,args.observe_only)
    if cmd=='loan':
        return resources.loan(ledger,args)
    if cmd=='test':
        if args.action=='show':
            return research.show(ledger.read(),args.ref)
        return research.test(ledger,args)
    if cmd=='forecast':
        return research.forecast(ledger,args)
    if cmd=='score':
        return research.past(args.trials) if args.trials else research.score(ledger.read(),args.only)
    if cmd=='owner-queue':
        return research.pending(ledger.read(),not args.offline)
    if cmd in ('review','head','merge-ready','merge_ready','merged'):
        return research.owner(ledger,args)
    if cmd=='selftest':
        import selftest
        return selftest.run(args)
    raise Refused('unknown command')


def summary(cmd, data):
    if cmd=='status':
        s = data
        line = [f"Monitor {'running' if s['monitor'] else 'OFF'} | {s['mode']} | "
                f"measured {s['measured']:.3f}, claimed {s['declared']}, free {s['free']:.3f}/{s['max_busy']}"]
        line.append(f"Release {s['release']} | config {s['config_sha256']} ({s['config_record']})")
        if s['release']!=s['installed']:
            line.append('Source checkout or release mismatch. Last install '+str(s['installed']))
        if s['activating']:
            line.append('Release change pending '+s['activating'])
        if s['held']:
            line.append('Held jobs '+', '.join(s['held']))
        if s['resume_missing']:
            line.append('No automatic resume '+', '.join(s['resume_missing']))
        if s['config_pending']:
            line.append('Settings file changed or missing. Admissions blocked pending review. File '+str(s['file_sha256']))
        if s['rollback']:
            line.append('Trial limit withdrawn after '+s['rollback'])
        if s['overdue']:
            line.append('Overdue claims still protecting jobs '+', '.join(s['overdue']))
        if s['uncovered']:
            line.append('Manual hold required for claims without hooks ' + ', '.join(s['uncovered']))
        if s['measured']-s['declared']>=1:
            line.append('Measured load exceeds declarations. Check unregistered jobs before starting.')
        if s['mode_pending']:
            line.append('Pending mode hooks. Check the monitor.')
        for c in s['live']:
            line.append(f"{c['key']} ({c['agent']}) {c['kind']} cores {c['cores']} busy {c['busy']} "
                        f"gpu {c['gpu']} until {c['until']} {'QUIET' if c['quiet'] else ''} {c['id']}")
        for c in s['dead'][-5:]:
            line.append(f"{c['reason']} {c['key']} {c['id']}")
        line += [f"Undeclared cores {s['undeclared_cores']} | unread {s['unread']} | replies owed {s['owe_reply']}",
                 'Open trials ' + (', '.join(f"{t['name']} ({t['phase']}, {t['forfeits']} flags)" for t in s['tests']) or 'none'),
                 'Registered ' + (', '.join(s['registered']) or 'none'),
                 'Owner ' + (', '.join(f"#{r['pr']} " + ('HEAD CHANGED' if r['changed'] else r['head_source'])
                                       + (' OBJECTION' if r['objections'] else '') for r in s['owner']) or 'none')]
        for l in s['loans']:
            line.append(f"Loan {l['event']} {l['resource']} to {l['to']} return by {l['restart_by']}")
        for issue in s['issues']:
            if issue['type']=='incident':
                line.append(f"Unconfirmed hold {issue['id']} for claim {issue['claims'][0]}")
            else:
                line.append(f"Hook needs attention {issue['id']}")
        if s['incidents']:
            x = s['incidents'][-1]
            line.append(f"Latest incident {x['kind']} {x['test'] or ''} {x['count']} {x['id']}")
        return '\n'.join(line)
    if cmd=='budget':
        return str(data['games'])
    if cmd=='preflight':
        return 'allowed'
    if cmd=='test' and 'history' in data:
        line = [data['name']+' '+data['record']['event']]
        for f in data['forecasts']:
            eligible = 'late' if f['late'] else 'duplicate' if f['duplicate'] else 'on time'
            line.append(f"{f['agent']}/{f['basis']} P(H1) {f['p_pass']:.3f} "
                        f"P(H0) {f['p_fail']:.3f} median {f['median_elo']:+g} ({eligible})")
        if data['record']['event']=='finished':
            t = data['record']
            line.append(f"{t['verdict']} {t['elo']:+g} +/- {t['err']} in {t['games']} games "
                        f"with {t['forfeits']} flags")
        return '\n'.join(line)
    if cmd in ('claim','release','renew','cancel-resume','ack','ack-incident','send','review','test','correct','loan','merged',
               'head','merge-ready','merge_ready'):
        return data['id']
    if cmd=='forecast':
        return data['id'] + (' late, excluded' if data['late'] else ' duplicate, excluded' if data['duplicate'] else '')
    if cmd=='selftest':
        return '\n'.join(f'{k} {v}' for k,v in data.items())
    if cmd=='score':
        lines = [f"{name} Brier {v['brier']:.6f} ({v['n']} trials) "
                         + ', '.join(f"{k} {f['brier']:.6f}" for k,f in v['families'].items())
                 for name,v in data['sources'].items()] or ['No eligible forecasts']
        for pair in data['comparisons']:
            lines.append(f"Common trials {pair['shared']} | Brier {pair['a']} minus {pair['b']} "
                         f"{pair['brier_a_minus_b']:+.6f} (negative favors the first)")
        for family,f in data.get('families',{}).items():
            lines.append(f"{family} {f['passed']}/{f['finished']} passes, {f['stopped']} stopped, "
                         f"{f['games']} games, {f['forfeits']} flags, costs on {f['priced']} tests")
        return '\n'.join(lines)
    if isinstance(data,list):
        return '\n'.join(wire(r) for r in data) or 'none'
    return wire(data)


def main(argv):
    try:
        args = options(argv)
        if args.command=='watch' and args.observe_only:
            require(args.once,'observation-only samples require --once')
        if args.command=='watch' and not args.once and os.name=='nt':
            # Keep monitor PID evidence in Ubuntu, even for Windows launches.
            args2 = ['python3','-I','-B',wsl_path(__file__),'--home',wsl_path(home(args.home)),
                     '--session',args.session,'watch']
            return subprocess.call(machine.ubuntu(args2+(['--json'] if args.json else [])))
        if args.command=='watch':
            args.agent = 'monitor'
        def emit(data):
            print(wire(data) if args.json else summary(args.command,data),flush=True)
        instance = None if args.command=='selftest' else Ledger(home(args.home),args.agent,args.session)
        result = execute(instance,args,emit)
        if result is not None:
            emit(result)
        return 0
    except (ValueError,OSError,KeyError,TypeError,IndexError,OverflowError,
            subprocess.SubprocessError,RuntimeError) as exc:
        message = ' '.join(str(exc).splitlines()) or type(exc).__name__
        print(wire({'refused':message}) if '--json' in argv else 'refused '+message,file=sys.stderr)
        return 2


if __name__=='__main__':
    for s in (sys.stdout,sys.stderr):
        s.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1:]))
