"""Operational regressions. Reuse Coordination's temporary ledger fixture."""
from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace

import ledger
import bootstrap
import release
import subprocess
import json
import sys
import machine
import observer
import resources
from ledger import Ledger, Refused, wire
from selftest import future


class ReleaseCases:
    def test_overdue_running_match_protects_until_evidence_dies(self):
        key = self.claim(self.c,'lane','match','0-13',12)
        later = ledger.timestamp()+timedelta(minutes=12)
        with patch.object(resources,'timestamp',lambda:later):
            status = self.do(self.a,'status')
            self.assertEqual(status['overdue'],[key])
            self.assertEqual(status['declared'],12)
            self.h.reject('overlap',self.a,'preflight','--kind','build','--cores',1)
            self.h.reject('budget',self.c,'preflight','--kind','build','--cores','14-19')
            self.do('monitor','watch','--once')
            self.assertEqual(self.do(self.a,'status')['incidents'][-1]['kind'],'lease-expired')
            self.h.reject('future',self.c,'renew',key,'--until',future(11))
            self.do(self.c,'renew',key,'--until',future(20))
            self.assertFalse(self.do(self.c,'status')['overdue'])
            self.generation = 'different supervisor'
            self.assertEqual(self.do(self.c,'status')['dead'][0]['id'],key)

    def test_budget_respects_policy_and_names_the_predecessor(self):
        key = self.claim(self.c,'lane','match','0-13',12)
        self.claim(self.c,'trainer','train','14-16',3,'--gpu',0)
        self.claim(self.a,'feeder','datagen','19',1,'--gpu',1)
        self.busy = set(range(12))|{14,15,16,19}
        q = self.do(self.c,'budget','--cores','0-13')
        self.assertEqual((q['games'],q['replace']),(12,key))
        self.assertEqual(self.do(self.c,'budget','--cores','0-12')['games'],0)
        self.assertEqual(self.do(self.c,'budget','--cores','0-12','--replace',key)['games'],12)
        self.h.reject('own live match',self.a,'budget','--cores','0-12','--replace',key)
        self.assertEqual(self.do(self.c,'budget','--cores','0-14','--replace',key)['games'],0)
        self.do(self.c,'mode','gaming-hold')
        self.assertEqual(self.do(self.c,'budget','--cores','0-13')['games'],0)
        self.h.reject('owner-words',self.c,'mode','normal')
        self.h.reject('direct listener',self.c,'mode','normal','--on-word-of',self.a,'--owner-words','fixture')
        self.h.clear(self.a,'direct fixture')
        with patch.object(resources,'peak',lambda _:True):
            self.assertEqual(self.do(self.c,'budget','--cores','0-13')['games'],0)
            self.h.reject('clock',self.a,'mode','normal')
        self.do(self.c,'release',key)
        self.busy.clear()
        self.claim(self.c,'quiet','gauntlet','0-13',12)
        self.assertEqual(self.do(self.c,'budget','--cores','0-13')['games'],0)
        self.assertEqual(self.do(self.a,'budget','--cores','17-18')['games'],0)

    def test_measured_fractions_and_conservative_predecessor(self):
        def evidence(proofs,size,measure):
            use = {str(i):.8 for i in range(size)} if measure else {}
            return dict(usage=use,tokens={wire(p):self.generation for p in proofs})
        self.claim(self.c,'lane','match','0-15,17,18',15)
        self.claim(self.c,'trainer','train','16',1)
        with patch.object(machine,'observe',evidence):
            s = self.do(self.a,'status')
            self.assertEqual((len(s['busy_cores']),s['measured'],s['in_use']),(20,16,16))
            self.assertFalse(self.do('monitor','watch','--once')['events'])
            self.assertEqual(self.do(self.c,'budget','--cores','0-15,17,18')['games'],14)

    def test_resume_survives_dead_tmux_and_a_fresh_client(self):
        job = self.claim(self.c,'lane','match','0-13',12,*self.h.hooks(self.c))
        with patch.object(machine,'hook',return_value='marker') as hook:
            self.do(self.a,'mode','gaming-hold')
            self.generation = 'boot2/unrelated'
            self.assertFalse(self.do(self.c,'status')['live'])
            # No terminal release during a temporary pause.
            with patch.object(resources,'peak',lambda _:True):
                self.do('monitor','watch','--once')
                self.h.clear(self.a,'fixture only')
                self.assertEqual(hook.call_count,1)
            self.do('monitor','watch','--once')
            self.do('monitor','watch','--once')
            self.assertEqual([(call.args[1]['id'],call.args[3]) for call in hook.call_args_list],
                             [(job,'hold'),(job,'resume')])
            self.assertFalse(observer.held_claims(self.root.read()))

    def test_crash_after_hold_reports_ambiguous_stop_once(self):
        job = self.claim(self.c,'lane','match','0-13',12,*self.h.hooks(self.c))
        with patch.object(machine,'hook',side_effect=RuntimeError('power cut')) as hook:
            with self.assertRaisesRegex(RuntimeError,'power cut'):
                self.do(self.a,'mode','gaming-hold')
            self.generation = 'stopped'
            now = ledger.timestamp()+timedelta(minutes=2)
            with patch.object(observer,'timestamp',lambda:now):
                self.h.clear(self.a,'direct fixture')
                self.do('monitor','watch','--once')
                self.do('monitor','watch','--once')
            self.assertEqual(hook.call_count,1)
        rows = self.root.read()
        alert, = [r for r in ledger.items(rows,'incident') if r['kind']=='unconfirmed-hold']
        self.assertEqual(alert['claims'],[job])
        self.assertEqual(ledger.find(rows,alert['attempt'])['action'],'hold')
        self.assertFalse(observer.held_claims(rows,True))

    def test_gaming_interrupts_a_pre_peak_trainer_and_defers_resume(self):
        job = self.claim(self.c,'trainer','train','16',1,'--gpu',0,*self.h.hooks(self.c))
        now = ledger.timestamp()+timedelta(days=2)
        def instant():
            return now
        with patch.object(machine,'hook',return_value='ok') as dispatch:
            with patch.object(resources,'peak',lambda _:True), patch.object(resources,'timestamp',instant), \
                    patch.object(observer,'timestamp',instant):
                self.do('monitor','watch','--once')
                dispatch.assert_not_called()
                self.h.reject('peak',self.a,'preflight','--kind','train','--cores',19,'--gpu',1)
                self.do(self.a,'mode','gaming-hold')
                self.assertEqual(dispatch.call_args.args[3],'hold')
                self.generation = 'boot2/stopped'
                self.h.clear(self.c,'direct owner release')
                self.assertEqual(dispatch.call_count,1)
            self.do('monitor','watch','--once')
            self.assertEqual(dispatch.call_count,2)
            self.assertEqual(dispatch.call_args.args[3],'resume')
            self.assertEqual(dispatch.call_args.args[1]['id'],job)

    def test_gaming_gpu_exemption_is_narrow(self):
        self.do(self.a,'mode','gaming-hold')
        request = ('preflight','--kind','datagen','--gpu',1,'--cores')
        self.assertTrue(self.do(self.c,*request,19)['allowed'])
        self.h.reject('gaming-hold',self.c,*request,18)
        self.h.reject('gaming-hold',self.c,*request,'18-19')
        self.do(self.a,'mode','gaming-hold','--reserved-gpu',1)
        self.h.reject('gaming-hold',self.c,*request,19)
        self.do(self.c,'mode','gaming-hold')
        self.h.reject('gaming-hold',self.c,*request,19)
        self.h.reject('relax',self.c,'mode','gaming-hold','--reserved-gpu',0)

    def test_deadline_inside_ubuntu_and_hook_failure_bound(self):
        job = self.claim(self.c,'task','probe','18',1,*self.h.hooks(self.c))
        claim = ledger.find(self.root.read(),job)
        def fake(cmd,**kwargs):
            self.assertIn('timeout',cmd)
            self.assertIn('--kill-after=2s',cmd)
            self.assertLess(int(cmd[cmd.index('--kill-after=2s')+1].rstrip('s')),kwargs['timeout'])
            kwargs['stdout'].write(b'failure detail')
            return SimpleNamespace(returncode=124)
        with patch.object(machine.subprocess,'run',side_effect=fake) as proc:
            self.h.reject('check hooks',self.c,'mode','gaming-hold')
            for minute in range(1,7):
                when = ledger.timestamp()+timedelta(minutes=minute)
                with patch.object(observer,'timestamp',lambda:when):
                    observer.dispatch(self.root)
            self.assertEqual(proc.call_count,3)
        receipt, = observer.check_hooks(self.root)
        self.assertEqual((receipt['status'],receipt['claim']),('exhausted',claim['id']))
        self.assertIn('failure detail',receipt['note'])

    def test_config_proposal_is_inert_until_recorded(self):
        before = self.do(self.a,'status')
        config = self.path/'config.json'
        proposal = dict(self.root.cfg,max_busy=13)
        config.write_bytes((wire(proposal)+'\n').encode())
        pending = self.do(self.c,'status')
        self.assertTrue(pending['config_pending'])
        self.assertEqual(pending['max_busy'],16)
        self.h.reject('changed',self.a,'preflight','--cores',4,'--kind','analysis')
        self.h.reject('changed',self.c,'budget','--cores','0-13')
        self.h.reject('SHA-256',self.a,'config-record','--sha256',before['config_sha256'],'--reason','fixture')
        new = self.do(self.a,'config-record','--sha256',pending['file_sha256'],'--reason','fixture')
        active = self.do(self.c,'status')
        self.assertFalse(active['config_pending'])
        self.assertEqual(active['max_busy'],13)
        self.assertEqual(active['config_sha256'],pending['file_sha256'])
        self.assertEqual(new['previous'],before['config_sha256'])
        self.assertEqual(active['config_record'],new['id'])
        self.assertEqual(self.do(self.a,'init')['instance'],before['instance'])

    def test_provisional_limit_reverts_on_first_flag(self):
        start = self.h.register()
        self.do(self.a,'test','start','trial')
        cfg = dict(self.root.cfg,max_busy=16.5,trial=dict(after=start['id']))
        (self.path/'config.json').write_bytes(wire(cfg).encode())
        fingerprint = self.do(self.a,'status')['file_sha256']
        self.do(self.a,'config-record','--sha256',fingerprint,'--reason','synthetic local trial')
        args = ['budget','--cores','0-15,17,18']
        self.claim(self.c,'trainer','train','16',1,'--gpu',0)
        self.claim(self.c,'feeder','datagen','19',.12,'--gpu',1,'--share-with',self.a)
        self.claim(self.a,'screen','analysis','19',.15,'--share-with',self.c)
        self.assertEqual(self.do(self.c,*args)['games'],15)
        self.h.log.write_bytes(b'Finished game 1 (A vs B): 1-0 {Black loses on time}\n')
        obs = self.do('monitor','watch','--once')
        budget = self.do(self.c,*args)
        self.assertEqual((budget['games'],budget['max_busy'],budget['rollback']),(14,16,obs['events'][0]['id']))
        self.h.reject('budget',self.c,'preflight','--kind','match','--cores',args[-1],'--busy',15)

    def test_cache_is_optional_rebuildable_and_not_authority(self):
        with patch.object(ledger,'CHUNK',4):
            for i in range(9):
                self.root.commit(lambda rows:dict(type='fixture',value=i))
            def cold():
                return Ledger(self.path,self.a,'cold')
            cached = self.root.cache(4)
            self.assertTrue(cached.is_file())
            expected = self.root.read()
            self.assertEqual(cold().read(),expected)
            cached.write_bytes(b'bad bytes')
            self.assertEqual(cold().read(),expected)
            self.assertEqual(self.do(self.a,'rebuild')['verified_packs'],2)
            self.assertEqual(cold().unpack(0),expected[:4])
            self.root.path(1).rename(self.path/'missing')
            with self.assertRaisesRegex(Refused,'missing record'):
                cold().read()

    def test_log_truncation_replacement_and_size_limits(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.h.log.write_bytes(b'Finished game 1 (A vs B): 1-0 {Black loses on time}\n')
        self.assertEqual(self.do('monitor','watch','--once')['flags'],{'trial':1})
        self.h.log.write_bytes(b'x\n')
        after = self.do('monitor','watch','--once')
        self.assertIn('truncated',after['missing_logs'][0])
        self.assertEqual(after['events'][0]['kind'],'log-unavailable')
        self.h.log.write_bytes(b'x'*200+b'\n')
        self.assertIn('prefix changed',self.do('monitor','watch','--once')['missing_logs'][0])
        self.assertIsNone(self.do(self.a,'status')['tests'][0]['forfeits'])
        with patch.object(observer.matchlog,'MAX_LOG',100),self.assertRaisesRegex(Refused,'larger'):
            observer.count_flags(self.h.log)
        with patch.object(observer.matchlog,'MAX_LINE',30),self.assertRaisesRegex(Refused,'oversized'):
            observer.count_flags(self.h.log)
        with patch.object(observer.matchlog,'inspect',side_effect=MemoryError):
            self.assertTrue(self.do('monitor','watch','--once')['missing_logs'])

    def test_finish_requires_terminal_log_and_does_not_flag_historical_jobs(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.claim(self.c,'job','probe',19,1,*self.h.hooks(self.c))
        self.h.log.write_bytes(b'Finished game 1 (A vs B): 0-1 {White loses on time}\n')
        args = ['test','finish','trial','--games',100,'--llr',2.99,'--elo',5.8,
                '--err',2.2,'--ptnml','0,10,28,12,0','--verdict','H1','--forfeits']
        self.h.reject('complete final',self.a,*args,1)
        self.h.final_log()
        self.h.reject('forfeits',self.a,*args,0)
        self.h.reject('estimates',self.a,*args,1,'--elo',98)
        self.h.reject('finished result',self.a,'test','stop','trial','--games',100,'--note','not valid')
        result = self.do(self.a,*args,1)
        self.assertEqual(result['log_state']['games'],100)
        with patch.object(machine,'hook') as called:
            self.do('monitor','watch','--once')
            called.assert_not_called()

    def test_started_stop_preserves_forecast(self):
        self.h.register()
        self.predict()
        self.do(self.a,'test','start','trial')
        self.h.log.write_bytes(b'Finished game 1 (A vs B): 1-0 {White wins}\n')
        self.h.reject('count differs',self.a,'test','stop','trial','--note','interrupted')
        self.do(self.a,'test','stop','trial','--games',1,'--note','interrupted')
        results = self.do(self.c,'score')
        self.assertEqual(results['calls'][0]['outcome'],'STOPPED')
        self.assertEqual(results['calls'][0]['brier'],.75**2)
        self.assertEqual(results['families']['eval']['finished'],0)

    def test_archive_uses_checkout_root_for_subtree(self):
        from io import BytesIO
        import tarfile
        source = self.path/'checkout/scripts/coord'
        commit = 'f'*40
        names = ('bootstrap.py','ledger.py','release.py','coord','coord.py','coord.cmd','config.json')
        data = BytesIO()
        with tarfile.open(fileobj=data,mode='w:') as tar:
            for name in names:
                entry = tarfile.TarInfo(name)
                entry.size = 1
                tar.addfile(entry,BytesIO(b'x'))
        def read(command,cwd,timeout):
            self.assertEqual(cwd,self.path/'checkout')
            self.assertEqual(command[-1],commit+':scripts/coord')
            return data.getvalue()
        with patch.object(release,'HERE',source),patch.object(subprocess,'check_output',read):
            self.assertEqual(release.bundle(commit),dict.fromkeys(names,b'x'))

    def test_pinned_release_recovery_and_integrity(self):
        commit = 'a'*40
        root = ledger.HERE
        files = {p.name:p.read_bytes() for p in root.iterdir()
                 if p.is_file() and (p.suffix=='.py' or p.name in ('config.json','coord','coord.cmd'))}
        folder = release.stage(self.path,commit,files)
        self.assertEqual(folder,release.stage(self.path,commit,files))
        args = (self.root,commit,files,'none','sample/engine')
        with patch.object(release,'write',side_effect=OSError('interrupted')),self.assertRaises(OSError):
            release.activate(*args)
        self.h.reject('activation pending',self.c,'preflight','--kind','analysis','--cores',19)
        self.assertTrue(self.do(self.c,'status')['activating'])
        other = Ledger(self.path,self.c,'other')
        with self.assertRaisesRegex(Refused,'another activation'):
            release.activate(other,*args[1:])
        row = release.activate(*args)
        self.assertEqual(row['release'],commit)
        self.assertEqual(bootstrap.select(self.path)[0],folder)
        self.assertFalse(self.root.pending_install())
        self.h.reject('pinned launcher',self.a,'preflight','--kind','analysis','--cores',19)
        # Import decoy in the launcher directory must never execute.
        (self.path/'hashlib.py').write_text('raise RuntimeError("imported local decoy")')
        cmd = [sys.executable,'-I','-B',str(self.path/'coord.py'),'mode','--json']
        result = subprocess.run(cmd,capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn(json.loads(result.stdout)['mode'],('normal','peak'))
        (folder/'coord.py').write_bytes(b'raise RuntimeError("swapped")')
        with self.assertRaisesRegex(ValueError,'installed release differs'):
            bootstrap.select(self.path)
        with self.assertRaisesRegex(Refused,'release differs'):
            release.stage(self.path,commit,files)

    def test_release_refuses_unrecognized_entry_or_active_lease(self):
        commit = 'b'*40
        files = dict((name,(ledger.HERE/name).read_bytes())
                     for name in ('bootstrap.py','coord.py','coord','coord.cmd'))
        release.stage(self.path,commit,files)
        args = (self.root,commit,files,'none','sample/repo')
        job = self.claim(self.a,'busy','probe',19,1)
        with self.assertRaisesRegex(Refused,'live claims'):
            release.activate(*args)
        self.do(self.a,'release',job)
        (self.path/'coord.cmd').write_text('existing launcher')
        with self.assertRaisesRegex(Refused,'unrecognized'):
            release.activate(*args)
        self.assertEqual((self.path/'coord.cmd').read_text(),'existing launcher')
        self.assertFalse(self.root.pending_install())

    def test_trial_trainer_limit_applies_in_both_start_orders(self):
        first = self.h.register()
        cfg = dict(self.root.cfg,max_busy=16.5,trial=dict(after=first['id']))
        (self.path/'config.json').write_bytes(wire(cfg).encode())
        fingerprint = self.do(self.a,'status')['file_sha256']
        self.do(self.a,'config-record','--sha256',fingerprint,'--reason','limit fixture')
        job = self.claim(self.c,'lane','match','0-13',13)
        self.h.reject('trial ceiling',self.c,'preflight','--kind','train','--gpu',0,'--cores','14-16')
        self.do(self.c,'release',job)
        self.claim(self.c,'trainer','train','14-16',3,'--gpu',0)
        self.assertEqual(self.do(self.c,'budget','--cores','0-13')['games'],12)
        self.h.reject('trial ceiling',self.c,'preflight','--kind','match','--busy',13,'--cores','0-13')
