"""Replay A–M only in fresh, isolated folders. No production hooks, jobs or records."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
from uuid import uuid4
from datetime import timedelta

import coord
from ledger import HERE, Ledger, Refused, items, require, timestamp, wsl_path
import machine
import observer
import research
import resources

ALL = 'ABCDEFGHIJKLM'


def expect(ok, reason):
    if not ok:
        raise Refused('selftest '+reason)


def future(n=10):
    return (timestamp()+timedelta(minutes=n)).isoformat()


class Checks:
    def __init__(self, home):
        self.path = home
        self.a = 'astra'
        self.c = 'claude'
        self.p = os.getpid()
        self.b = home/'body.txt'
        self.b.write_bytes('Trace 37...Bb3?\r\nKeep \u265f and apostrophes.\n'.encode())
        self.root = Ledger(home,self.a,'selftest')
        self.root.init()
        self.log = self.path/'timed.log'

    def command(self, who, *args):
        return [sys.executable,'-I','-B',str(HERE/'coord.py'),'--json','--home',str(self.path),
                '--agent',who,'--session','test-client',*map(str,args)]

    def run(self,who,*fields):
        argv = self.command(who,*fields)[4:]
        args = coord.options(argv)
        expect(args.home==str(self.path),'wrong temporary directory')
        return coord.execute(Ledger(self.path,who,args.session),args,lambda _:None)

    def heard(self,who,words):
        direct = self.path/'direct.txt'
        direct.write_bytes(words.encode())
        other = self.a if who==self.c else self.c
        return self.run(who,'send','--to',other,'--body-file',direct,'--relay')['id']

    def clear(self,who,words):
        return self.run(who,'mode','normal','--owner-words',words,'--relay',self.heard(who,words))

    def reject(self, rule, who, *args):
        try:
            self.run(who,*args)
        except Refused as e:
            expect(rule in str(e), 'wrong refusal '+str(e))
            return str(e)
        raise Refused('expected refusal '+rule)

    def claim(self, who, key, kind, cpus, busy, *more):
        proof = [] if '--tmux' in more else ['--pid',self.p]
        return self.run(who,'claim','--key',key,'--kind',kind,'--cores',cpus,'--busy',busy,
                        '--until',future(),*proof,*more)['id']

    def register(self):
        return self.run(self.a,'test','register','trial','--log',self.log,'--family','eval',
                        '--new','aaaaaaa,bbbbbbb,12','--base','aaaaaaa,ccccccc,11',
                        '--tc','10+0.1','--bounds','0,5','--cap',200)

    def final_log(self, verdict='H1', games=100, elo=5.8, error=2.2, llr=2.99,
                  bins='0,10,28,12,0', wins=31, losses=29):
        # Synthetic fastchess log matching the declared fixture. Keep any
        # previously observed bytes to exercise append-only prefix checks.
        accepted = '' if verdict=='CAP' else f'SPRT ([0.00, 5.00]) completed - {verdict} was accepted\n'
        content = self.log.read_bytes() if self.log.exists() else b''
        with self.log.open('ab') as f:
            f.write(b'Started game 1 of 200 (A vs B)\n')
            for i in range(content.count(b'Finished game '),games):
                f.write(f'Finished game {i+1} (A vs B): 1/2-1/2 {{Draw}}\n'.encode())
            f.write((f'Results of A vs B (10+0.1, 1t, 16MB, fixture):\n'
                     f'Elo: {elo} +/- {error}, nElo: 0.00 +/- 0.00\n'
                     f'Games: {games}, Wins: {wins}, Losses: {losses}, Draws: {games-wins-losses}, Points: 0\n'
                     f'Ptnml(0-2): [{bins}], WL/DD Ratio: 0\n'
                     f'LLR: {llr} (0%) (-2.94, 2.94) [0.00, 5.00]\n'
                     f'{accepted}Finished match\n').encode())

    def finish(self):
        self.final_log()
        return self.run(self.a,'test','finish','trial','--games',100,'--llr',2.99,'--elo',5.8,
                        '--err',2.2,'--ptnml','0,10,28,12,0','--verdict','H1','--forfeits',0)

    def hooks(self,who):
        base = self.path/'hooks'/who
        base.mkdir(parents=True,exist_ok=True)
        target = base/'mark.sh'
        target.write_bytes(b'#!/bin/bash\nprintf "%s %s\\n" "$COORD_CLAIM" "$COORD_ACTION" >> "$COORD_HOME/markers"\n')
        return ['--hold','mark.sh','--resume','mark.sh','--flags','mark.sh']

    def markers(self):
        return (self.path/'markers').read_text().splitlines()

    def F(self):
        first = self.run(self.a,'send','--to',self.c,'--body-file',self.b,'--needs-reply')
        box = self.run(self.c,'inbox','--unread')
        expect(len(box)==1 and box[0]['body'].encode()==self.b.read_bytes() and
               box[0]['outstanding'],'inbox after session exit')
        self.reject('recipient',self.a,'ack',first['id'],'--status','done')
        self.run(self.c,'ack',first['id'],'--status','done')
        expect(not self.run(self.a,'outbox','--unacked'),'ack not visible')
        started = time.monotonic()
        with subprocess.Popen(self.command(self.c,'wait','--timeout','10'),stdout=subprocess.PIPE) as waiter:
            time.sleep(.2)
            second = self.run(self.a,'send','--to',self.c,'--body-file',self.b,'--thread','curve')
            output = waiter.communicate(timeout=14)[0]
            expect(waiter.returncode==0 and json.loads(output)['id']==second['id'] and
                   time.monotonic()-started<15,'wake on new mail')
        reply = self.run(self.c,'send','--to',self.a,'--re',second['id'],'--body-file',self.b)
        expect(reply['thread']=='curve','broken reply threading')

    def G(self):
        word = self.run(self.c,'send','--to',self.a,'--body-file',self.b,'--relay','--needs-reply')
        msg, = self.run(self.a,'inbox','--unread')
        expect(msg['relay']['verbatim'].encode()==self.b.read_bytes() and
               msg['relay']['heard_by']==self.c,'verbatim relay')
        # The installed release is outside Git. Exercise the workspace
        # validation against a disposable checkout-shaped fixture.
        workspace = self.path/'workspace'
        (workspace/'.git').mkdir(parents=True)
        (workspace/'scripts/coord').mkdir(parents=True)
        (workspace/'scripts/coord/coord.py').touch()
        command = self.run(self.a,'wait','--codex','--dry-run','--timeout',0,'--workspace',workspace)
        expect(word['id']==command['message'] and 'read-only' in command['would_start'] and
               'Bb3' not in str(command['would_start']),'Codex wake passes no mail as arguments')
        expect([r['type'] for r in self.root.read()]==['msg'],'relay changed another state')

    def K(self):
        self.register()
        args = ['forecast','--test','trial','--p-pass',.7,'--p-fail',.2,'--median-elo',4,
                '--why','pre-match call']
        first = self.run(self.a,*args)
        self.run(self.a,'test','start','trial')
        late = self.run(self.c,*args)
        self.finish()
        scores = self.run(self.a,'score')
        expect(not first['late'] and late['late'] and len(scores['calls'])==1 and
               scores['excluded']==[{'forecast':late['id'],'reason':'late'}],'forecast timing')

    def L(self):
        scores = self.run(self.a,'score','--trials',HERE/'trials.tsv')
        values = scores['sources']
        expect(set(values)=={'class/class-rule','pooled/class-rule'},'missing historical baseline')
        for k,v in [('class',.211),('pooled',.237)]:
            score = values[k+'/class-rule']
            expect(score['n']==22 and round(score['brier'],3)==v,'historical Brier '+k)
        expect(not self.root.read(),'historical replay contaminated session')

    def M(self):
        self.register()
        self.run(self.a,'test','start','trial')
        self.finish()
        self.run(self.a,'merge_ready','--pr',142,'--bench',12,'--tests','trial','--head','a'*40)
        self.run(self.c,'head','--pr',142,'--head','b'*40)
        q = self.run(self.a,'owner-queue','--offline')
        expect(len(q)==1 and q[0]['changed'] and not q[0]['verified'],'changed PR head')
        merged = ['merged','--pr',142,'--commit','c'*40,'--heard-by',self.a,'--owner-words','fixture only']
        proof = dict(state='MERGED',headRefOid='b'*40,mergeCommit={'oid':'c'*40})
        with patch.object(research,'remote',return_value=proof):
            self.reject('cannot verify',self.a,*merged)
        proof['headRefOid'] = 'a'*40
        with patch.object(research,'remote',return_value=proof):
            self.run(self.a,*merged)
        expect(not self.run(self.a,'owner-queue','--offline'),'merged receipt')

    def A(self):
        ledger = self.root
        match = self.claim(self.c,'match','match','0-13',12)
        t = self.claim(self.c,'trainer','train','14-16',3,'--gpu',0)
        f = self.claim(self.a,'feeder','datagen','19',1,'--gpu',1)
        count = len(ledger.read())
        probe = ['preflight','--agent',self.c,'--kind','build','--cores',18]
        reason = self.reject('budget',self.c,*probe)
        expect(all(s in reason for s in [match,t,f]),'budget omitted conflicting claim')
        expect(len(ledger.read())==count,'preflight side effect')
        self.run(self.c,'release',match)
        expect(self.run(self.c,*probe)['allowed'],'build after release')

    def B(self):
        t = self.claim(self.c,'trainer','train','14-16',3,'--gpu',0)
        self.claim(self.a,'feeder','datagen','19',1,'--gpu',1)
        expect(self.run(self.c,'budget','--cores','0-13')['games']==12,'trainer plus feeder budget')
        self.run(self.c,'release',t)
        self.claim(self.c,'feed0','datagen','16',1,'--gpu',0)
        expect(self.run(self.c,'budget','--cores','0-15,17,18')['games']==14,'two-feeder budget')
        self.reject('overlap',self.c,'preflight','--kind','probe','--cores','19')
        self.reject('overlap',self.c,'preflight','--kind','train','--cores','17','--gpu','1')

    def D(self):
        name = 'coord-test-' + uuid4().hex
        subprocess.run(['tmux','new-session','-d','-s',name,'sleep','90'],check=True)
        try:
            ref = self.claim(self.a,'disappearing','probe','19',1,'--tmux',name)
            self.reject('overlap',self.c,'preflight','--kind','build','--cores','19')
        finally:
            subprocess.run(['tmux','kill-session','-t','='+name],check=True)
        status = self.run(self.a,'status')
        expect(not status['live'] and status['dead'][0]['id']==ref,'dead session')
        expect(self.run(self.c,'preflight','--kind','build','--cores','19')['allowed'],'reclaimed core')
        self.run('monitor','watch','--once')
        expect(any(e['kind']=='dead-claim' for e in items(self.root.read(),'incident')),'dead incident')
        self.run('monitor','watch','--once')
        expect(len(items(self.root.read(),'incident'))==1,'repeated dead incident')

    def E(self):
        first = self.claim(self.c,'quiet','gauntlet','0-15',15,'--quiet')
        repeat = self.claim(self.c,'quiet','gauntlet','0-15',15,'--quiet')
        expect(first==repeat and len(self.root.read())==1,'duplicate claim')
        for agent in (self.a,self.c):
            self.reject('quiet',agent,'preflight','--kind','build','--cores',18)
        renewal = self.run(self.c,'renew',first,'--until',future(11))
        expect(self.run(self.c,'status')['live'][0]['until']==renewal['until'],'quiet renewal')

    def H(self):
        a = self.claim(self.a,'a','probe','17',1,*self.hooks(self.a))
        b = self.claim(self.c,'b','build','16',1,*self.hooks(self.c))
        gpu = self.claim(self.a,'gpu','datagen','19',1,'--gpu',1,*self.hooks(self.a))
        self.run(self.c,'mode','gaming-hold')
        self.run(self.a,'mode','gaming-hold')
        self.reject('gaming-hold',self.c,'preflight','--kind','build','--cores',18)
        expect([c['id'] for c in self.run(self.a,'status')['live'] if c['gpu']==1]==[gpu],
               'gaming GPU exception')
        self.reject('owner-words',self.c,'mode','normal')
        self.clear(self.c,'fixture only')
        expect(self.markers()==[f'{key} {act}' for act in ('hold','resume') for key in (a,b)],
               'mode transitions or GPU exception')
        self.reject('clock',self.a,'mode','peak')
        with patch.object(resources,'peak',lambda _:True):
            self.run('monitor','watch','--once')
            self.reject('peak',self.a,'preflight','--kind','datagen','--cores','19','--gpu','1')
            expect(self.markers()[-1]==gpu+' hold','peak covers both cards')
        self.run('monitor','watch','--once')
        self.run(self.a,'release',gpu)
        deal = self.run(self.a,'loan','offer','--resource','gpu:1','--to',self.c,
                        '--start',future(-1),'--minutes',12)
        self.run(self.c,'loan','start',deal['id'])
        self.reject('loan',self.a,'preflight','--kind','datagen','--cores','19','--gpu','1')
        self.run(self.c,'loan','return',deal['id'])

    def I(self):
        job = self.claim(self.a,'flag-check','analysis','19',.1,*self.hooks(self.a))
        self.register()
        self.run(self.a,'test','start','trial')
        start = time.monotonic()
        self.log.write_bytes(b'Finished game 1 (A vs B): 0-1 {White loses on time}\n')
        self.run('monitor','watch','--once')
        self.run('monitor','watch','--once')
        events = items(self.root.read(),'incident')
        expect(len(events)==1 and events[0]['kind']=='time-forfeit' and events[0]['count']==1 and
               events[0]['test']=='trial' and self.markers()==[job+' flags'] and time.monotonic()-start<90,
               'one flag event after restart')
        with self.log.open('ab') as out:
            out.write(b'Finished game 2 (B vs A): 1-0 {Black loses on time}\n')
        self.run('monitor','watch','--once')
        expect(self.markers()==[job+' flags']*2 and self.run(self.a,'status')['tests'][0]['forfeits']==2,
               'second flag incident')
        hit = self.run(self.a,'wait','--after',job,'--timeout',0)
        expect(hit.get('kind')=='time-forfeit','incident did not reach claimant')


def run(args):
    selected = ALL if args.checks.lower()=='all' else args.checks.upper().replace(',','')
    require(selected and set(selected)<=set(ALL),'choose checks A through M')
    if os.name=='nt' and set(selected)-set('FGKLM'):
        cmd = ['python3','-I','-B',wsl_path(HERE/'coord.py'),'selftest','--checks',selected,
               '--json','--load-core',str(args.load_core)]
        if args.load:
            cmd.append('--load')
        if args.deadline:
            cmd.extend(['--deadline',args.deadline])
        result = subprocess.run(machine.ubuntu(cmd),text=True,capture_output=True)
        require(not result.returncode,'Ubuntu selftest '+result.stderr.strip()[:350])
        return json.loads(result.stdout)
    output = {}
    normal = machine.observe
    def sample(proofs,size,measure=False):
        # Replay A, B and mode transitions at their recorded load points.
        # Real PID/tmux evidence remains live. Only C/J sample actual host load.
        x = normal(proofs,size,False)
        x['usage'] = {str(i):0 for i in range(size)} if measure else {}
        return x
    for letter in dict.fromkeys(selected):
        load = letter in 'CJ'
        if load and not args.load:
            output[letter] = 'SKIP (use --load only in an idle interval)'
            continue
        folder = HERE.parent if letter=='J' else None
        with TemporaryDirectory(prefix='chesssi-coord-',dir=folder) as temp:
            case = Checks(Path(temp).resolve())
            if load:
                import cross
                output[letter] = cross.run(letter,case,args)
            else:
                if os.name!='nt':
                    with subprocess.Popen(['sleep','90']) as dummy:
                        try:
                            case.p = dummy.pid
                            with patch.object(machine,'observe',sample), patch.object(resources,'peak',lambda _:False):
                                getattr(case,letter)()
                        finally:
                            dummy.terminate()
                else:
                    getattr(case,letter)()
                output[letter] = 'PASS'
    return output
