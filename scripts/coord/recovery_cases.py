"""Cross-event failure and recovery cases in a disposable ledger."""
from datetime import timedelta
import json
import subprocess
from types import SimpleNamespace
from unittest.mock import patch

import ledger
import machine
import observer
import resources
from ledger import Ledger, Refused, wire


class RecoveryCases:
    def test_hold_nonzero_or_timeout_after_stop_raises_one_incident(self):
        for i,failure in enumerate((Refused('nonzero'),subprocess.TimeoutExpired('fixture',1))):
            key = self.claim(self.c,'lane','match','0-13',12,*self.h.hooks(self.c))
            def stop(*_):
                self.generation = f'stopped{i}'
                raise failure
            with patch.object(machine,'hook',side_effect=stop) as hook:
                self.h.reject('check hooks',self.a,'mode','gaming-hold')
                self.assertFalse(observer.held_claims(self.root.read()))
                self.h.clear(self.c,'fixture')
                observer.dispatch(self.root)
                observer.dispatch(self.root)
                self.assertEqual(hook.call_count,1)
            alerts = [r for r in ledger.items(self.root.read(),'incident')
                      if r['kind']=='unconfirmed-hold' and r['claims']==[key]]
            self.assertEqual(len(alerts),1)
            self.assertEqual(ledger.find(self.root.read(),alerts[0]['attempt'])['status'],'failed')

    def test_release_cancellation_and_key_reuse_retire_only_old_resume(self):
        for reason in ('release','cancel-resume','reuse'):
            key = self.claim(self.c,'lane','match','0-13',12,*self.h.hooks(self.c))
            with patch.object(machine,'hook',return_value='paused') as hook:
                self.do(self.a,'mode','gaming-hold')
                self.assertIn(key,observer.held_claims(self.root.read()))
                if reason=='release':
                    self.do(self.c,'release',key)
                elif reason=='cancel-resume':
                    cmd = (reason,key,'--note','retired by owner')
                    self.h.reject('only claimant',self.a,*cmd)
                    receipt = self.do(self.c,*cmd)
                    self.assertEqual(self.do(self.c,*cmd),receipt)
                    self.assertIn(key,[r['id'] for r in self.do(self.c,'status')['live']])
                else:
                    self.generation = 'reused'
                    newer = self.claim(self.c,'lane','datagen',19,1,'--gpu',1)
                    self.assertNotEqual(newer,key)
                self.assertNotIn(key,observer.held_claims(self.root.read(),True))
                self.h.clear(self.a,'clear')
                self.assertEqual(hook.call_count,1)
            self.do(self.c,'release',newer if reason=='reuse' else key)

    def test_release_inside_hold_and_cancel_racing_dispatched_resume(self):
        key = self.claim(self.c,'lane','match','0-13',12,*self.h.hooks(self.c))
        def retire(*_):
            self.do(self.c,'release',key)
        with patch.object(machine,'hook',side_effect=retire) as hook:
            self.do(self.a,'mode','gaming-hold')
            self.h.clear(self.c,'clear')
            self.assertEqual(hook.call_count,1)
        key = self.claim(self.c,'lane','match','0-13',12,*self.h.hooks(self.c))
        def inspect(_,job,event,action):
            if action=='resume':
                self.h.reject('resume in progress',self.c,'release',key)
                self.h.reject('resume in progress',self.c,'cancel-resume',key,'--note','late')
        with patch.object(machine,'hook',side_effect=inspect) as hook:
            self.do(self.c,'mode','gaming-hold')
            self.h.clear(self.c,'clear')
            self.assertEqual(hook.call_count,2)
        self.do(self.c,'release',key)

    def test_release_relay_requires_post_hold_freshness_listener_and_verbatim(self):
        words = 'Direct fixture'
        cmd = ['mode','normal','--owner-words',words]
        old = self.h.heard(self.a,words)
        self.do(self.c,'mode','gaming-hold')
        self.h.reject('--relay',self.a,*cmd)
        self.h.reject('fresh relay',self.a,*cmd,'--relay',old)
        fresh = self.h.heard(self.a,words)
        self.h.reject('listener',self.c,*cmd,'--relay',fresh)
        self.h.reject('verbatim',self.a,*cmd[:-1],'different','--relay',fresh)
        later = ledger.timestamp()+timedelta(minutes=10)
        with patch.object(observer.inbox,'timestamp',lambda:later):
            self.h.reject('fresh relay',self.a,*cmd,'--relay',fresh)
        self.assertEqual(self.do(self.a,'mode')['mode'],'gaming-hold')
        ok = self.do(self.a,*cmd,'--relay',fresh)
        self.assertEqual(ok['record']['release_relay'],fresh)
        self.do(self.a,'mode','gaming-hold')
        self.h.reject('fresh relay',self.a,*cmd,'--relay',fresh)

    def test_exhausted_peak_hold_gets_fresh_attempt_when_gaming_begins(self):
        self.claim(self.c,'lane','match','0-13',12,*self.h.hooks(self.c))
        with patch.object(machine,'hook',side_effect=[Refused('failed')]*3+['ok','ok']) as hook:
            with patch.object(resources,'peak',lambda _:True):
                self.do('monitor','watch','--once')
                for minute in (1,2,3):
                    later = ledger.timestamp()+timedelta(minutes=minute)
                    with patch.object(observer,'timestamp',lambda:later):
                        observer.dispatch(self.root)
                self.assertEqual(hook.call_count,3)
                self.assertEqual(observer.check_hooks(self.root)[0]['status'],'exhausted')
                self.do(self.c,'mode','gaming-hold')
                self.assertEqual(hook.call_count,4)
                self.assertFalse(observer.check_hooks(self.root))
                self.h.clear(self.c,'fixture')
                self.assertEqual(hook.call_count,4)
            self.do('monitor','watch','--once')
            self.assertEqual(hook.call_count,5)
            self.assertEqual(hook.call_args.args[-1],'resume')

    def test_abandoned_log_keeps_validation_failure_forecast_and_known_flags(self):
        self.h.register()
        self.predict()
        self.do(self.a,'test','start','trial')
        self.h.log.write_bytes(b'Finished game 1 (A vs B): 1-0 {Black loses on time}\n')
        self.do('monitor','watch','--once')
        stop = ['test','stop','trial','--games',1,'--note','missing archive']
        self.h.reject('intact',self.a,*stop,'--evidence-lost')
        self.h.log.write_bytes(b'old line replaced\n')
        self.h.reject('evidence-lost',self.a,*stop)
        self.h.final_log()
        self.h.reject('finished result',self.a,*stop,'--evidence-lost')
        self.h.log.rename(self.path/'displaced.log')
        self.h.reject('evidence-lost',self.a,*stop)
        row = self.do(self.a,*stop,'--evidence-lost')
        self.assertTrue(row['evidence_lost'])
        self.assertEqual((row['prior_observation']['games'],row['forfeits']),(1,1))
        self.assertEqual(self.do(self.c,'score')['calls'][0]['outcome'],'STOPPED')
        self.assertNotIn('elo',row)

    def test_truncated_log_closes_only_as_explicit_nonpass(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.h.log.write_bytes(b'Finished game 1 (A vs B): 1-0 {white wins}\n')
        self.do('monitor','watch','--once','--observe-only')
        self.h.log.write_bytes(b'')
        cmd = ('test','stop','trial','--games',1,'--note','truncated')
        self.h.reject('evidence-lost',self.a,*cmd)
        row = self.do(self.a,*cmd,'--evidence-lost')
        self.assertIn('truncated',row['log_error'])
        self.assertEqual(row['remaining_observation']['games'],0)

    def test_observer_coalesces_without_losing_live_prefix_or_flags(self):
        ref = self.h.register()['id']
        self.do(self.a,'test','start','trial')
        memory = {}
        def tick():
            return observer.observe_once(self.root,memory=memory)
        def count():
            return len(ledger.items(self.root.read(),'load'))
        self.h.log.write_bytes(b'first\n')
        tick()
        for n in range(5):
            with self.h.log.open('ab') as stream:
                stream.write(f'line {n}\n'.encode())
            tick()
        self.assertEqual(count(),1)
        raw = self.h.log.read_bytes()
        self.h.log.write_bytes(raw.replace(b'line 3',b'line 9'))
        self.assertIn('prefix changed',tick()['missing_logs'][0])
        self.h.log.write_bytes(raw+b'Finished game 1 (A vs B): 1-0 {Black loses on time}\n')
        self.assertEqual(tick()['flags']['trial'],1)
        self.assertEqual(count(),2)
        self.h.log.write_bytes(self.h.log.read_bytes()+b'next\n')
        later = ledger.timestamp()+timedelta(minutes=11)
        with patch.object(observer,'timestamp',lambda:later):
            tick()
        self.assertEqual(count(),3)
        self.assertIn(ref,memory)
        self.do(self.a,'test','stop','trial','--games',1,'--note','fixture')
        tick()
        self.assertFalse(memory)

    def test_legacy_load_counts_are_not_fraction_sums(self):
        rows = [dict(type='load',id='a',test='trial',measured=19,cpu_equiv=16.229),
                dict(type='load',id='b',test='trial',measured=16.1,cpu_equiv=16.1),
                dict(type='load',id='c',test='trial',measured=18)]
        result = observer.load_summary(rows,'trial')
        self.assertEqual((result['min_busy'],result['max_busy']),(16.1,16.229))
        self.assertEqual(result['missing_equivalents'],1)
        self.assertEqual(result['samples'],['a','b','c'])

    def test_monitor_survives_key_error_and_retries(self):
        class Done(Exception):
            pass
        out = []
        def tick(*args,**kwargs):
            if len(out)==1:
                raise KeyError('broken sample')
            raise Done
        with patch.object(observer,'os',SimpleNamespace(name='posix',getpid=lambda:1)), \
                patch.object(observer.time,'sleep',lambda _:None), \
                patch.object(observer,'observe_once',tick),self.assertRaises(Done):
            observer.watch(self.root,False,out.append)
        self.assertIn('broken sample',out[1]['error'])
        self.assertEqual(ledger.items(self.root.read(),'monitor')[-1]['event'],'stopped')

    def test_self_consistent_cache_cannot_edit_source_events(self):
        from hashlib import sha256
        with patch.object(ledger,'CHUNK',4):
            for i in range(4):
                self.root.commit(lambda _:dict(type='fixture',value=i))
            expected = self.root.read()
            path = self.root.cache(4)
            forged = json.loads(wire(expected))
            forged[0]['value'] = 91
            for forged_anchor in (False,True):
                if forged_anchor:
                    forged[-1]['block_sha256'] = ledger.block_digest(forged)
                data = wire(forged).encode()
                path.write_bytes(sha256(data).hexdigest().encode()+b'\n'+data)
                client = Ledger(self.path,self.a,'new')
                client.identify()
                self.assertIsNone(client.unpack(0))
                self.assertEqual(client.read(),expected)

    def pause_log(self,flag=False):
        lines = [b'Started game 1 of 200 (A vs B)\n']
        if flag:
            lines.append(b'Finished game 1 (A vs B): 0-1 {White loses on time}\n')
        lines += [b'Tournament was interrupted. To resume the tournament, run: fastchess -config file=config.json\n',
                  b'Finished match\nTotal Time: 00:00:23 (hours:minutes:seconds)\n\n']
        self.h.log.write_bytes(b''.join(lines))

    def test_pause_and_resume_keep_one_open_test_and_one_result(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.pause_log()
        row = self.do(self.a,'status')['tests'][0]
        self.assertEqual(row['phase'],'paused')
        for _ in range(2):
            self.do('monitor','watch','--once','--observe-only')
        loads = ledger.items(self.root.read(),'load')
        self.assertEqual(len(loads),1)
        self.assertTrue(loads[0]['paused'])
        self.assertEqual(loads[0]['claims'],[])
        self.assertIsNone(self.do(self.a,'status')['tests'][0]['load'])
        with self.h.log.open('ab') as f:
            f.write(b'Loading config file: config.json\nStarted game 1 of 200 (A vs B)\n')
        self.assertEqual(self.do(self.a,'status')['tests'][0]['phase'],'open')
        self.do('monitor','watch','--once','--observe-only')
        row = self.do(self.a,'status')['tests'][0]
        self.assertEqual(len(row['load']['samples']),1)
        self.h.final_log()
        self.assertEqual(self.do(self.a,'status')['tests'][0]['phase'],'awaiting receipt')
        result = self.do(self.a,'test','finish','trial','--games',100,'--llr',2.99,'--elo',5.8,
                         '--err',2.2,'--ptnml','0,10,28,12,0','--verdict','H1','--forfeits',0)
        self.assertEqual(result['games'],100)
        self.assertEqual(result['verdict'],'H1')
        self.assertFalse(self.do(self.a,'status')['tests'])

    def test_interrupted_marker_not_a_verdict_or_an_unrelated_flag_hook(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.pause_log(flag=True)
        self.claim(self.c,'later','probe',19,1,*self.h.hooks(self.c))
        with patch.object(machine,'hook') as hook:
            self.do('monitor','watch','--once')
            hook.assert_not_called()
        stopped = self.do(self.a,'test','stop','trial','--games',1,'--note','retired')
        self.assertEqual(stopped['forfeits'],1)
        self.assertEqual(stopped['event'],'stopped')
        self.assertFalse(stopped['log_state']['terminal'])

    def test_stale_end_cannot_certify_a_later_unfinished_summary(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        self.pause_log()
        self.h.final_log()
        args = ['test','finish','trial','--games',100,'--llr',2.99,'--elo',5.8,
                '--err',2.2,'--ptnml','0,10,28,12,0','--verdict','H1','--forfeits',0]
        prefix = self.h.log.read_bytes().rsplit(b'Finished match\n',1)[0]
        self.h.log.write_bytes(prefix)
        self.h.reject('complete final',self.a,*args)
        self.h.log.write_bytes(prefix+b'Finished match\nStarted game 101 of 200 (A vs B)\n')
        self.assertEqual(self.do(self.a,'status')['tests'][0]['phase'],'review')
        self.h.reject('complete final',self.a,*args)
        self.h.reject('finished result',self.a,'test','stop','trial','--games',100,'--note','later')

    def test_hold_incident_stays_visible_until_own_acknowledgment(self):
        claim = self.claim(self.c,'check','probe',7,1,*self.h.hooks(self.c))
        def stop(*_):
            self.generation = 'gone'
            raise Refused('receipt missing')
        with patch.object(machine,'hook',side_effect=stop) as hook:
            self.h.reject('check hooks',self.a,'mode','gaming-hold')
            observer.dispatch(self.root)
            notice = observer.unresolved(self.root.read())[0]
            for i in range(6):
                self.root.commit(lambda rows:dict(type='incident',kind='undeclared-load',
                                                  count=1,test=None,claims=[],key='new/'+str(i)))
            status = self.do(self.c,'status')
            self.assertNotIn(notice,status['incidents'])
            self.assertIn(notice,status['issues'])
            import coord
            self.assertIn('Unconfirmed hold '+notice['id'],coord.summary('status',status))
            self.h.reject('only claimant',self.a,'ack-incident',notice['id'],'--note','checked')
            self.h.reject('checked',self.c,'ack-incident',notice['id'],'--note',' ')
            self.h.reject('unconfirmed',self.c,'ack-incident',status['incidents'][-1]['id'],
                          '--note','different incident')
            cmd = ('ack-incident',notice['id'],'--note','verified no job remains')
            ack = self.do(self.c,*cmd)
            self.assertEqual(self.do(self.c,*cmd),ack)
            self.assertEqual(ack['claim'],claim)
            self.assertFalse(self.do(self.a,'status')['issues'])
            self.assertIn(notice,self.root.read())
            self.h.clear(self.c,'clear')
            self.assertEqual(hook.call_count,1)

    def test_same_name_different_owners_preserve_both_live_claims(self):
        one = self.claim(self.c,'shared','probe',0,1)
        two = self.claim(self.a,'shared','probe',18,1)
        self.assertNotEqual(one,two)
        self.assertEqual(one,self.claim(self.c,'shared','probe',0,1))
        self.assertEqual(two,self.claim(self.a,'shared','probe',18,1))
        self.assertEqual({one,two},{r['id'] for r in self.do(self.c,'status')['live']})
        self.assertNotIn(one,observer.retired(self.root.read()))

    def test_same_key_from_peer_never_cancels_a_resume(self):
        held = self.claim(self.c,'lane','probe',0,1,*self.h.hooks(self.c))
        with patch.object(machine,'hook',return_value='fixture') as hook:
            self.do(self.c,'mode','gaming-hold')
            self.generation = 'old controller exited'
            peer = self.claim(self.a,'lane','datagen',19,1,'--gpu',1)
            self.assertIn(held,observer.held_claims(self.root.read()))
            self.h.clear(self.a,'clear')
            self.assertEqual([(a.args[1]['id'],a.args[3]) for a in hook.call_args_list],
                             [(held,'hold'),(held,'resume')])
        self.assertEqual([c['id'] for c in self.do(self.a,'status')['live']],[peer])

    def test_missing_hook_hash_fails_closed_and_keeps_receipt(self):
        claim = self.claim(self.c,'old','probe',0,1,*self.h.hooks(self.c))
        job = dict(ledger.find(self.root.read(),claim))
        del job['hook_hashes']
        with self.assertRaisesRegex(Refused,'fingerprint'):
            machine.hook(self.root,job,{},'hold')
        with patch.object(machine,'hook',side_effect=KeyError('old hook')):
            self.h.reject('check hooks',self.c,'mode','gaming-hold')
        self.assertEqual(observer.check_hooks(self.root)[0]['status'],'failed')
        self.assertNotIn(claim,observer.held_claims(self.root.read()))

    def test_contradictory_end_needs_exact_review_and_only_a_nonpass(self):
        self.h.register()
        self.predict()
        self.do(self.a,'test','start','trial')
        self.h.final_log()
        with self.h.log.open('ab') as f:
            f.write(b'Tournament was interrupted. To resume the tournament, run: fastchess\n')
            f.write(b'Finished match\n')
        current = self.do(self.a,'status')['tests'][0]
        self.assertEqual(current['phase'],'review')
        digest = current['review_digest']
        self.assertEqual(len(digest),64)
        stop = ('test','stop','trial','--note','incompatible end markers')
        self.h.reject('finished result',self.a,*stop)
        self.h.reject('owner mismatch',self.c,*stop,'--conflicting-log',digest)
        self.h.reject('no verified games',self.a,*stop,'--conflicting-log',digest,'--games',100)
        with self.h.log.open('ab') as f:
            f.write(b'appendix\n')
        self.h.reject('current log hash',self.a,*stop,'--conflicting-log',digest)
        review = self.do(self.c,'status')['tests'][0]['review_digest']
        self.h.reject('peer review',self.a,*stop,'--conflicting-log',review)
        approval = self.conflict_review(review)
        row = self.do(self.a,*stop,'--conflicting-log',review)
        self.assertEqual(row['review'],approval['id'])
        self.assertEqual((row['games'],row['log_state']['games']),(0,100))
        self.assertEqual(row['log_state']['sha256'],review)
        self.assertTrue(row['conflicting_log'])
        self.assertNotIn('elo',row)
        score = self.do(self.a,'score')
        self.assertEqual(score['calls'][0]['outcome'],'STOPPED')
        self.assertEqual(score['families']['eval']['conflicting_logs'],1)
        self.assertFalse(self.do(self.c,'status')['tests'])

    def test_review_cannot_erase_an_intact_finish_or_pause(self):
        self.h.register()
        stop = ('test','stop','trial','--note','questionable','--conflicting-log','f'*64)
        self.h.reject('no started test',self.a,*stop)
        self.do(self.a,'test','start','trial')
        self.pause_log()
        self.h.reject('contradictory',self.a,*stop)
        self.h.final_log()
        self.h.reject('contradictory',self.a,*stop)
        self.assertEqual(self.do(self.a,'status')['tests'][0]['phase'],'awaiting receipt')

    def test_windows_writer_cores_must_be_in_reserved_set(self):
        import cross
        reserved = {14,15,17,18}
        self.assertEqual(cross.native_cores(None,reserved),[None,None])
        self.assertEqual(cross.native_cores('14,15',reserved),[14,15])
        for invalid in ('14','14,14','14,19','1,2,3','14,-1','14,64','14, 15'):
            with self.assertRaises(Refused):
                cross.native_cores(invalid,reserved|{64})

    def conflict_review(self, digest, verdict='no-objection', target='test:trial'):
        return self.do(self.c,'review','--target',target,'--conflicting-log',digest,
                       '--checked','pair log and settings','--why','fixture only','--verdict',verdict)

    def extra_play(self):
        self.h.final_log()
        with self.h.log.open('ab') as f:
            f.write(b'Started game 101 of 200 (A vs B)\n')
            f.write(b'Finished game 101 (A vs B): 0-1 {White loses on time}\n')
        return self.do(self.c,'status')['tests'][0]['review_digest']

    def test_disputed_stop_requires_the_other_named_agent_and_the_latest_review(self):
        self.h.register()
        start = self.do(self.a,'test','start','trial')
        digest = self.extra_play()
        stop = ('test','stop','trial','--conflicting-log',digest,'--note','fixture')
        normal = ('review','--target','test:trial','--checked','file','--why','fixture',
                  '--verdict','no-objection')
        for who in (self.a,'observer','peer'):
            self.h.reject('other agent',who,*normal,'--conflicting-log',digest)
        self.h.reject('test target',self.c,*normal,'--conflicting-log',digest,'--head','a'*40)
        self.h.reject('explain',self.c,*normal,'--conflicting-log',digest,'--why',' ')
        self.do(self.c,*normal)
        self.h.reject('peer review',self.a,*stop)
        self.conflict_review(digest)
        # A newer objection must count even under a registration alias.
        objection = self.conflict_review(digest,'objection','test:'+start['registration'])
        self.assertEqual(objection['target'],'test:trial')
        self.h.reject('peer review',self.a,*stop)
        ok = self.conflict_review(digest)
        closed = self.do(self.a,*stop)
        self.assertEqual(closed['review'],ok['id'])
        self.assertEqual(ok['registration'],closed['registration'])
        self.h.reject('started test',self.c,*normal,'--conflicting-log',digest)

    def test_disputed_stop_cannot_reuse_peer_review_after_append(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        original = self.extra_play()
        self.conflict_review(original)
        with self.h.log.open('ab') as f:
            f.write(b'updated file\n')
        new = self.do(self.a,'status')['tests'][0]['review_digest']
        self.assertNotEqual(original,new)
        self.h.reject('peer review',self.a,'test','stop','trial','--conflicting-log',new,'--note','end')
        self.h.reject('current log hash',self.c,'review','--target','test:trial',
                      '--conflicting-log',original,'--verdict','no-objection','--checked','all','--why','x')
        self.assertEqual(self.do(self.c,'status')['tests'][0]['phase'],'review')

    def observe_live_fixture(self):
        self.h.register()
        self.do(self.a,'test','start','trial')
        claim = self.claim(self.a,'original','match','14-17',3,*self.h.hooks(self.a))
        self.h.log.write_bytes(b'Started game 1 of 200 (A vs B)\n')
        self.do('monitor','watch','--once')
        return claim

    def test_conflict_flags_reach_only_verified_still_live_participants(self):
        claim = self.observe_live_fixture()
        self.extra_play()
        self.claim(self.c,'later','probe',2,1,*self.h.hooks(self.c))
        with patch.object(machine,'hook',return_value='flags') as hook:
            self.do('monitor','watch','--once')
            self.do('monitor','watch','--once')
            self.assertEqual([(a.args[1]['id'],a.args[3]) for a in hook.call_args_list],[(claim,'flags')])
        records = [r for r in ledger.items(self.root.read(),'incident') if r['kind']=='time-forfeit']
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['claims'],[claim])

    def test_reviewed_stop_between_ticks_keeps_incident_without_calling_replacement(self):
        claim = self.observe_live_fixture()
        self.do(self.a,'release',claim)
        self.claim(self.a,'original','match','14-17',3,*self.h.hooks(self.a))
        digest = self.extra_play()
        self.conflict_review(digest)
        self.do(self.a,'test','stop','trial','--conflicting-log',digest,'--note','end')
        with patch.object(machine,'hook') as hook:
            self.do('monitor','watch','--once')
            self.do('monitor','watch','--once')
            hook.assert_not_called()
        records = [r for r in ledger.items(self.root.read(),'incident') if r['kind']=='time-forfeit']
        self.assertEqual([r['claims'] for r in records],[[]])
