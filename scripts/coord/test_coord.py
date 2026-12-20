"""Unit checks with synthetic load, a local clock, no worker launches and no network."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import inbox
import ledger
import machine
import observer
import research
import resources
from ledger import Ledger, Refused, wire
from selftest import Checks, future
from review_cases import ReleaseCases
from recovery_cases import RecoveryCases


class Coordination(ReleaseCases, RecoveryCases, TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.h = Checks(Path(temp.name).resolve())
        self.a, self.c = self.h.a, self.h.c
        self.root = self.h.root
        self.path = self.h.path
        self.do = self.h.run
        self.claim = self.h.claim
        self.generation = 'boot1/start1'
        self.busy = set()
        def observe(proofs,size,measure=False):
            usage = {str(i):float(i in self.busy) for i in range(size)} if measure else {}
            return dict(usage=usage,tokens={wire(p):self.generation for p in proofs})
        self.mock(machine,'observe',observe)
        self.mock(resources,'peak',lambda _:False)

    def mock(self, module, name, replacement):
        context = patch.object(module,name,replacement)
        self.addCleanup(context.stop)
        return context.start()

    def test_race_rechecks_entire_admission(self):
        # Both writers observed the same prefix. Publish the peer just before
        # writer A tries to install. A must lose the race and refuse overlap.
        publish = ledger.install
        other = []
        def race(path,data):
            if not other:
                other.append('in progress')
                other.append(self.claim(self.c,'peer','analysis','19',.1))
            return publish(path,data)
        with patch.object(ledger,'install',race), self.assertRaisesRegex(Refused,'overlap'):
            self.claim(self.a,'first','analysis','19',.15)
        rows = self.root.read()
        self.assertEqual([r['id'] for r in rows],[other[-1]])
        self.assertEqual(rows[0]['agent'],self.c)

    def test_simultaneous_start_and_forecast(self):
        self.h.register()
        publish = ledger.install
        seen = []
        def race(path,data):
            if not seen:
                seen.append(True)
                self.do(self.a,'test','start','trial')
            return publish(path,data)
        with patch.object(ledger,'install',race):
            f = self.predict()
        self.assertTrue(f['late'])
        self.assertEqual(f['seq'],3)

    def test_ignore_temp_refuse_broken_prefix(self):
        (self.root.folder/'.unfinished.tmp').write_bytes(b'{')
        self.assertEqual(self.root.read(),[])
        one = self.h.register()
        self.assertFalse(ledger.install(self.root.path(1),b'overwrite'))
        self.assertEqual(self.root.read(),[one])
        self.root.path(3).write_bytes(b'{}')
        with self.assertRaisesRegex(Refused,'missing record 2'):
            Ledger(self.path,self.a,'cold').read()

    def test_no_config_side_effect_on_preflight(self):
        scratch = self.path/'elsewhere'
        pool = Ledger(scratch,self.a,'preflight')
        import coord
        args = coord.options(['preflight','--kind','build','--cores','0'])
        with self.assertRaisesRegex(Refused,'uninitialized'):
            resources.admission(pool,args,False)
        self.assertFalse(scratch.exists())

    def test_counter_boundary_and_guest_time(self):
        path = self.path/'stat'
        path.write_text('cpu 5\ncpu0 10 4 6 40 5 0 2 3 20 20\ncpu1 0 0 0 50 0 0 0 0\n')
        a = machine.counters(path)
        self.assertEqual(a[0],(70,45))
        b = {0:(170,95),1:(150,99)}
        self.assertEqual(machine.busy(a,b,2),{'0':.5,'1':.51})
        with self.assertRaisesRegex(Refused,'missing'):
            machine.busy(a,b,3)
        self.assertEqual(ledger.cores('0-4,3,7',8),[0,1,2,3,4,7])
        for s in ('8','3-2','-1','2,','*'):
            with self.assertRaises(Refused):
                ledger.cores(s,8)

    def test_load_including_unclaimed_and_fractional(self):
        self.claim(self.c,'lane','match','0-13',12)
        self.claim(self.a,'replay','analysis','19',.15)
        self.assertEqual(self.do(self.a,'budget','--cores','0-18')['games'],0)
        self.assertEqual(self.do(self.a,'budget','--cores','14-18')['games'],3)
        self.busy = set(range(16))
        self.h.reject('budget',self.a,'preflight','--kind','probe','--cores','18','--busy','.01')
        s = self.do(self.a,'status')
        self.assertEqual((s['in_use'],s['free'],s['undeclared_cores']),(16,0,[14,15]))
        self.assertEqual(self.do('monitor','watch','--once')['events'][0]['kind'],'undeclared-load')

    def test_share_requires_two_opt_ins_and_matching_jobs(self):
        # A single CPU is the only shareable resource, never a card.
        peer = self.claim(self.c,'gpu','datagen','19',.2,'--gpu',1,'--share-with',self.a)
        args = ['preflight','--kind','analysis','--cores',19,'--busy',.15]
        self.h.reject('overlap',self.a,*args)
        self.h.reject('overlap','other',*args,'--share-with',self.c)
        self.h.reject('sharing',self.a,*args,'--share-with',self.c,'--gpu',1)
        self.h.reject('sharing',self.a,*args[:-1],.16,'--share-with',self.c)
        self.assertTrue(self.do(self.a,*args,'--share-with',self.c)['allowed'])
        client = self.claim(self.a,'task','analysis','19',.15,'--share-with',self.c)
        self.h.reject('overlap',self.a,*args,'--share-with',self.c)
        self.do(self.c,'release',peer)
        self.h.reject('overlap',self.c,'preflight','--kind','datagen','--cores',19,
                      '--busy',.9,'--gpu',1,'--share-with',self.a)
        self.assertEqual(self.do(self.a,'status')['live'][0]['id'],client)

    def test_observation_never_dispatches_or_consumes_flags(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.claim(self.a,'replay','analysis','19',.15,*self.h.hooks(self.a))
        self.h.log.write_bytes(b'Player loses on time\n')
        with patch.object(machine,'hook',return_value='fixture') as hook:
            one = self.do('monitor','watch','--once','--observe-only')
            hook.assert_not_called()
            self.assertEqual(one['flags'],{'trial':1})
            self.assertEqual(one['cpu_equiv'],0)
            self.assertFalse(one['events'])
            self.do('monitor','watch','--once')
            hook.assert_called_once()
        self.h.reject('require --once','monitor','watch','--observe-only')

    def test_dead_pid_renewal_and_release(self):
        k = self.claim(self.a,'a','probe','19',1)
        self.h.reject('key belongs',self.c,'claim','--kind','probe','--key','a','--cores','19',
                      '--until',future(),'--pid',8)
        self.h.reject('claimant',self.c,'release',k)
        self.h.reject('extend',self.a,'renew',k,'--until',future(1))
        self.generation = 'boot2/reused'
        self.h.reject('dead',self.a,'renew',k,'--until',future(20))
        repl = self.claim(self.c,'next','probe','19',1)
        first = self.do(self.c,'release',repl)
        self.assertEqual(first,self.do(self.c,'release',repl))
        self.assertEqual(self.do(self.a,'status')['dead'][0]['id'],k)

    def test_lease_expiry_and_loan_window(self):
        k = self.claim(self.a,'a','probe','19',1,'--gpu',1)
        loan = self.do(self.a,'loan','offer','--resource','gpu:1','--to',self.c,
                       '--start',future(-1),'--minutes',5)
        self.h.reject('release before',self.c,'loan','start',loan['id'])
        self.do(self.a,'release',k)
        start = self.do(self.c,'loan','start',loan['id'])
        with self.assertRaisesRegex(Refused,'loan'):
            self.claim(self.c,'too-long','train','19',1,'--gpu',1)
        client = self.do(self.c,'claim','--gpu',1,'--kind','train','--pid',21,'--cores',19,
                         '--until',future(2),'--key','short')
        self.h.reject('loan',self.c,'renew',client['id'],'--until',future(6))
        later = ledger.timestamp()+timedelta(minutes=3)
        with patch.object(resources,'timestamp',lambda:later):
            self.assertEqual(self.do(self.a,'status')['overdue'],[client['id']])
            self.h.reject('release before',self.c,'loan','return',start['id'])
            self.do(self.c,'release',client['id'])
            self.do(self.c,'loan','return',start['id'])
        self.assertFalse(self.do(self.c,'status')['loans'])

    def test_calendar_over_hold_and_expiry(self):
        self.assertTrue(ledger.peak(datetime.fromisoformat('2026-12-18T23:00:00+00:00')))
        self.assertFalse(ledger.peak(datetime.fromisoformat('2026-12-19T02:00:00+00:00')))
        self.assertFalse(ledger.peak(datetime.fromisoformat('2026-12-19T23:00:00+00:00')))
        self.h.reject('never expire',self.a,'mode','gaming-hold','--until',future(4))
        self.do(self.a,'mode','gaming-hold')
        self.h.reject('gaming-hold',self.c,'preflight','--kind','train','--cores','1-4','--gpu',1)
        with patch.object(resources,'peak',lambda _:True):
            self.assertEqual(self.do(self.c,'mode')['mode'],'peak')
            self.do('monitor','watch','--once')
            self.h.reject('peak',self.a,'preflight','--kind','datagen','--cores','19','--gpu',1)
        self.do('monitor','watch','--once')
        self.assertEqual(self.do(self.c,'mode')['mode'],'gaming-hold')
        self.assertEqual(resources.policy(self.root.read(),ledger.timestamp()+timedelta(days=1))[0],'gaming-hold')

    def test_script_integrity_and_scope(self):
        self.h.hooks(self.c)
        self.h.hooks(self.a)
        for path in ('../claude/mark.sh','../x.sh','/tmp/not-in-this-ledger.sh'):
            with self.assertRaises(Refused):
                machine.script(self.path,self.a,path)
        self.claim(self.a,'signed','probe','15',1,'--hold','mark.sh')
        hook = self.path/'hooks'/self.a/'mark.sh'
        hook.write_bytes(b'echo replaced\n')
        with patch.object(machine.subprocess,'run') as p:
            self.h.reject('check hooks',self.c,'mode','gaming-hold')
            p.assert_not_called()
        self.assertEqual(observer.check_hooks(self.root)[0]['status'],'failed')
        self.h.clear(self.c,'fixture release')
        self.assertFalse(observer.check_hooks(self.root))

    def test_unread_not_authority(self):
        m = self.do(self.c,'send','--to',self.a,'--body-file',self.h.b,'--needs-reply','--relay')
        self.do(self.a,'ack',m['id'],'--status','read')
        self.assertTrue(inbox.boxes(self.root.read())[0]['outstanding'])
        self.do(self.a,'send','--to',self.c,'--re',m['id'],'--body-file',self.h.b)
        self.assertFalse(inbox.boxes(self.root.read())[0]['outstanding'])
        self.assertEqual(self.do(self.c,'mode')['mode'],'normal')
        self.assertFalse(self.do(self.c,'owner-queue','--offline'))
        self.h.reject('direct listener',self.c,'send','--to',self.a,'--body-file',self.h.b,
                      '--relay','--heard-by',self.a)
        self.h.reject('direct listener',self.c,'merged','--pr',1,'--commit','c'*40,
                      '--owner-words','synthetic','--heard-by',self.a)

    def predict(self, who='astra'):
        return self.do(who,'forecast','--test','trial','--p-pass',.75,'--p-fail',.1,
                       '--median-elo',3,'--why','fixture')

    def test_prelaunch_cutoff_and_history(self):
        self.h.register()
        prior = self.predict()
        duplicate = self.predict()
        self.assertEqual(duplicate['duplicate'],prior['id'])
        self.h.log.write_text('Started game 1 of 200 (A vs B)\n')
        self.assertTrue(self.predict(self.c)['late'])
        self.do(self.a,'test','start','trial')
        self.h.finish()
        score = self.do(self.a,'score','--only','trial')
        self.assertEqual(score['sources']['astra/judgment']['brier'],.0625)
        self.assertEqual([e['reason'] for e in score['excluded']],['duplicate','late'])
        self.assertIsNone(score['families']['eval']['selected_elo_per_core_hour'])
        self.assertEqual(self.do(self.a,'score','--trials',ledger.HERE/'trials.tsv')['calls'][0]['name'],'1')
        self.assertEqual(self.do(self.a,'score'),score)

    def test_cap_and_stopped(self):
        self.h.register()
        self.predict()
        self.do(self.a,'test','start','trial')
        args = ['test','finish','trial','--games',200,'--llr',2,'--elo',2,'--err',5,
                '--ptnml','0,20,55,25,0','--forfeits',0,'--core-hours',1]
        self.h.reject('LLR',self.a,*args,'--verdict','H1')
        self.h.final_log('CAP',200,2,5,2,'0,20,55,25,0',55,50)
        self.do(self.a,*args,'--verdict','CAP')
        self.do(self.c,'test','register','other','--log',self.h.log,'--family','eval',
                '--new','aaaaaaa,ddddddd,10','--base','aaaaaaa,ccccccc,11',
                '--tc','10+0.1','--bounds','-5,0','--cap',200)
        self.do(self.c,'test','stop','other','--core-hours',.5,'--note','cancelled before play')
        score = self.do(self.c,'score')
        self.assertEqual(score['calls'][0]['brier'],.5625)
        self.assertEqual(score['families']['eval']['stopped'],1)
        self.assertEqual(score['families']['eval']['reported_core_hours'],1.5)

    def test_final_flag_and_load_envelope(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.h.log.write_bytes(b'not a flag\nB loses on ti')
        self.assertEqual(observer.count_flags(self.h.log),0)
        self.busy = {1,2,3}
        self.do('monitor','watch','--once')
        self.busy.add(4)
        self.do('monitor','watch','--once')
        self.do('monitor','watch','--once')
        with self.h.log.open('ab') as stream:
            stream.write(b'me\n')
        self.h.final_log('H0',100,-2,5,-3,'0,20,20,10,0',20,30)
        row = self.do(self.a,'test','finish','trial','--games',100,'--llr',-3,'--elo',-2,
                      '--err',5,'--ptnml','0,20,20,10,0','--forfeits',1,'--verdict','H0')
        self.assertEqual(row['load']['max_busy'],4)
        self.assertEqual(len(row['load']['samples']),2)
        self.do('monitor','watch','--once')
        self.do('monitor','watch','--once')
        self.assertEqual(len([e for e in ledger.items(self.root.read(),'incident')
                              if e['kind']=='time-forfeit']),1)

    def test_monitor_singleton(self):
        self.root.commit(lambda _:dict(type='monitor',event='started',alive={'pid':2},
                                       token=self.generation))
        fake = SimpleNamespace(name='posix',getpid=lambda:3)
        with patch.object(observer,'os',fake),self.assertRaisesRegex(Refused,'already running'):
            observer.watch(self.root,False,self.fail)

    def test_different_bench_and_old_review(self):
        self.h.register()
        self.predict()
        self.do(self.a,'test','start','trial')
        self.h.finish()
        self.assertEqual(self.do(self.a,'test','show','trial')['score']['calls'][0]['outcome'],'H1')
        head = 'b'*40
        command = ['merge-ready','--pr',2,'--tests','trial','--head',head,'--bench']
        self.h.reject('bench differs',self.a,*command,20)
        self.do(self.a,*command,12)
        review = ['review','--target','pr:2','--checked','bench','--why','fixture','--verdict','objection']
        self.do(self.c,*review,'--head','c'*40)
        self.assertFalse(self.do(self.a,'owner-queue','--offline')[0]['objections'])
        obj = self.do(self.c,*review,'--head',head)
        self.assertEqual(self.do(self.a,'read',obj['id']),obj)
        with patch.object(research,'remote',return_value=dict(headRefOid=head,state='OPEN')):
            ticket, = self.do(self.a,'owner-queue')
            self.assertTrue(ticket['verified'])
            self.assertEqual(ticket['objections'],[obj['id']])
        self.assertEqual(ticket['candidates'][0]['bench'],12)

    def test_forecasters_compared_only_on_shared_trials(self):
        rows = [dict(source='a',name='easy',family='search',brier=0),
                dict(source='b',name='hard',family='search',brier=1)]
        self.assertEqual(research.paired(rows),[])
        for n,f,d in [('n1','eval',.5),('n2','eval',0),('n3','speed',.25)]:
            rows += [dict(source='a',name=n,family=f,brier=d),
                     dict(source='b',name=n,family=f,brier=1-d)]
        pair, = research.paired(rows)
        self.assertEqual((pair['a'],pair['b'],pair['shared'],pair['ties']),('a','b',3,1))
        self.assertAlmostEqual(pair['brier_a_minus_b'],-.5)
        self.assertEqual(pair['b_lower'],0)
        self.assertEqual(pair['a_lower'],2)
        self.assertEqual(pair['families'],2)

    def test_reader_cannot_change_records(self):
        self.h.register()
        before = self.root.path(1).read_bytes()
        with patch.object(research,'remote',side_effect=AssertionError('unexpected remote')):
            self.do(self.a,'status')
            self.do(self.a,'owner-queue','--offline')
        self.assertEqual(self.root.path(1).read_bytes(),before)
        self.assertEqual(json.loads(before)['event'],'registered')

if __name__=='__main__':
    main()
