"""Synthetic native hooks against FakeHub. Never start Codex or a model.

Standalone distribution checks live in test_scaffold.py; integration needs the
sibling devserver, or SESSIONTALK_TEST_FAKE_SERVER naming its directory.
"""
import time
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / 'scripts'))
import sessiontalk as A
S = A.S
FAKE = Path(os.environ.get('SESSIONTALK_TEST_FAKE_SERVER', str(PLUGIN.parent / 'devserver')))
sys.path.insert(0, str(FAKE))
try:
    import fake_server
except ImportError:
    fake_server = None
SID = '11111111-2222-4333-8444-555555555555'
REAL_WAIT_BUDGET_S = A.WAIT_BUDGET_S


@unittest.skipIf(fake_server is None, 'FakeHub is not bundled with the standalone plugin')
class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hub = fake_server.FakeHub().start()
        self.addCleanup(self.hub.stop)
        self.env = mock.patch.dict(os.environ, {'SESSIONTALK_HOME': self.tmp.name + '/st',
            'SESSIONTALK_BASE_URL': self.hub.url, 'HOME': self.tmp.name}, clear=False)
        self.env.start(); self.addCleanup(self.env.stop)
        self.command = self.event('UserPromptSubmit', prompt='$sessiontalk ' + self.hub.issue_code())
        self.tag = self.hub.tag_of('codex', SID)
        self.assertIsNotNone(self.tag)
        self.sess = S.Session('codex', SID)
        # (0.2.5) 연결 = 대기 모드 켬. 이 묶음의 시험들은 «대기 모드 꺼짐» 을 전제로 짜여 있어(Stop 이 570초 기다리지 않게) 여기서 끈다 —
        #   연결로 켜지는 것 자체는 test_command_only_hook_stdin_no_secret_output·test_connect_turns_wait_mode_on 이 본다.
        if S.read_json(os.path.join(self.sess.dir, 'codex-wait.json'), {}).get('on'):
            A._wait_set(self.sess, False, 'test_setup')
        AdapterTests.drain_selftest(self)                   # WaitModeTests 는 상속 없이 이 setUp 을 빌려 쓴다

    def drain_selftest(self, tag=None):
        """(0.2.9) 연결은 자가점검 글 한 건을 본체에 넣고 로컬에 점검 기록을 만든다 — 이 묶음의 기존 시험은 «받은 글 없음» 을 전제로 하므로 둘 다 치운다
        (자가점검 흐름 자체는 test_connect_selftest_round_trip_then_st_ok 가 본다)."""
        tag = tag or self.tag
        with self.hub.cv:
            self.hub.msgs[tag] = [r for r in self.hub.msgs.get(tag, []) if not r['msg']['text'].startswith('[세션톡 자가점검]')]
        try:
            os.remove(os.path.join(S.Session('codex', SID).dir, A.SELFTEST_FILE))
        except OSError:
            pass

    def event(self, name, turn='turn-1', **extra):
        return A.handle(dict(session_id=SID, hook_event_name=name, turn_id=turn, cwd='/example', **extra))

    def begin(self, turn, prompt):
        self.event('UserPromptSubmit', turn, prompt=prompt)
        self.event('PreModelRequest', turn)

    def offer(self):
        self.hub.push(self.tag, 'ordinary synthetic question')
        self.begin('local', 'continue')
        r = self.event('Stop', 'local', last_assistant_message='local answer')
        self.assertEqual(r.get('decision'), 'block')
        self.assertEqual(self.hub.answers(self.tag), [])
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        return r['reason']

    def test_complete_turn_receipt_then_reply_and_duplicate_stop(self):
        text = self.offer()
        self.event('UserPromptSubmit', 'remote', prompt=text)
        self.assertFalse(any(d.get('confirmed_at') for d in S.open_deliveries(self.sess)))
        self.event('PreModelRequest', 'remote')
        self.event('PreModelRequest', 'remote')
        self.event('Stop', 'remote', last_assistant_message='remote answer')
        self.event('Stop', 'remote', last_assistant_message='duplicate answer')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['remote answer'])
        self.assertEqual(len(self.hub.acks(self.tag, 'delivered')), 1)
        self.assertTrue(self.hub.answers(self.tag)[0]['reply_to'])

    def test_native_turn_is_stored_by_common_and_passed_to_finish(self):
        text = self.offer()
        self.begin('remote', text)
        delivery = next(d for d in (self.sess.state().get('deliveries') or {}).values() if d.get('confirmed_at'))
        self.assertEqual(delivery.get('engine_turn'), 'remote')
        with mock.patch.object(S, 'turn_end', wraps=S.turn_end) as end:
            self.event('Stop', 'remote', last_assistant_message='turn bound answer')
        self.assertEqual(end.call_args.kwargs['turn_id'], 'remote')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['turn bound answer'])

    def test_common_failure_does_not_finish_native_stop(self):
        text = self.offer()
        self.begin('remote', text)
        with mock.patch.object(S, 'turn_end', return_value={'ok':False, 'answer':'locked'}):
            self.event('Stop', 'remote', last_assistant_message='retry answer')
        state = S.read_json(os.path.join(self.sess.dir, 'codex.json'), {})
        self.assertFalse(state['finished'])
        self.event('Stop', 'remote', last_assistant_message='retry answer')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['retry answer'])

    def test_common_prompt_boundary_failure_does_not_admit_candidate(self):
        text = self.offer()
        with mock.patch.object(S, 'user_prompt', return_value={'ok':False, 'confirmed':[]}):
            self.event('UserPromptSubmit', 'remote', prompt=text)
        self.event('PreModelRequest', 'remote')
        self.event('Stop', 'remote', last_assistant_message='not accepted')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.assertEqual(self.hub.answers(self.tag), [])
        self.begin('remote', text)
        self.event('Stop', 'remote', last_assistant_message='accepted')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['accepted'])

    def test_interrupt_uses_public_boundary_preserving_receipt(self):
        text = self.offer()
        self.begin('remote', text)
        with mock.patch.object(S, 'user_prompt', wraps=S.user_prompt) as boundary:
            self.event('Interrupt', 'remote')
        self.assertEqual(boundary.call_args.kwargs['turn_id'], 'remote')
        self.assertIsNone(boundary.call_args.args[2])
        self.assertTrue(any(d.get('confirmed_at') for d in (self.sess.state().get('deliveries') or {}).values()))
        self.event('Stop', 'remote', last_assistant_message='cancelled')
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_delivered_ack_has_offered_identity(self):
        text = self.offer()
        did = next(iter((self.sess.state().get('deliveries') or {}).values()))
        offer_id = did['offer_id']
        self.assertTrue(offer_id)
        self.begin('remote', text)
        self.event('Stop', 'remote', last_assistant_message='bound')
        ack = self.hub.acks(self.tag, 'delivered')
        self.assertEqual(len(ack), 1)
        self.assertEqual(ack[0]['offer_id'], offer_id)

    def test_other_hook_blocks_prompt_no_receipt(self):
        text = self.offer()
        self.event('UserPromptSubmit', 'blocked', prompt=text)
        self.event('Stop', 'blocked', stop_hook_active=True, last_assistant_message='stale')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.assertEqual(self.hub.answers(self.tag), [])
        self.assertTrue(S.open_deliveries(self.sess))

    def test_quoted_input_is_not_exact_receipt_even_with_weak_config(self):
        text = self.offer()
        S.save_config(weak_confirm=True, mirror=True)
        self.begin('quote', 'Please inspect this quoted text:\n' + text)
        self.event('Stop', 'quote', stop_hook_active=True, last_assistant_message=text)
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_marker_only_is_not_receipt(self):
        text = self.offer()
        marker = S.DELIVERY_RE.search(text).group(0)
        self.begin('marker', marker)
        self.event('Stop', 'marker', last_assistant_message='answer')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])

    def test_wrong_turn_model_and_stop_cannot_consume(self):
        text = self.offer()
        self.event('UserPromptSubmit', 'remote', prompt=text)
        self.event('PreModelRequest', 'other')
        self.event('Stop', 'other', last_assistant_message='wrong')
        self.assertEqual(self.hub.answers(self.tag), [])
        self.assertTrue(S.open_deliveries(self.sess))

    def test_interrupt_discards_answer_and_stale_interrupt_cannot_clear_new_turn(self):
        text = self.offer()
        self.begin('remote', text)
        self.event('Interrupt', 'remote')
        self.event('Stop', 'remote', last_assistant_message='partial')
        self.assertEqual(self.hub.answers(self.tag), [])
        self.begin('new', 'direct')
        self.event('Interrupt', 'remote')
        state = S.read_json(os.path.join(self.sess.dir, 'codex.json'), {})
        self.assertFalse(state['interrupted'])

    def test_missing_turn_and_null_answer_fail_closed(self):
        text = self.offer()
        self.event('UserPromptSubmit', None, prompt=text)
        self.event('PreModelRequest', None)
        self.event('Stop', None, last_assistant_message='no id')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.begin('remote', text)
        self.event('Stop', 'remote', last_assistant_message=None)
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_new_manual_turn_clears_prior_delivery(self):
        text = self.offer()
        self.begin('remote', text)
        self.begin('manual', 'different question')
        self.event('Stop', 'remote', last_assistant_message='late remote answer')
        self.event('Stop', 'manual', last_assistant_message='manual answer')
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_session_resume_and_subagent_have_no_receipt(self):
        text = self.offer()
        self.event('UserPromptSubmit', 'remote', prompt=text, agent_id='child')
        self.event('PreModelRequest', 'remote', agent_id='child')
        self.event('SessionStart')
        self.event('Stop', 'remote', last_assistant_message='resume')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])

    def test_off_inactive_no_network_or_files(self):
        S.set_enabled('codex', SID, False)
        before = {str(p): p.read_bytes() for p in Path(self.tmp.name).rglob('*') if p.is_file()}
        n = len(self.hub.requests)
        for event in A.EVENTS:
            self.event(event, prompt='normal', last_assistant_message='normal')
        self.assertEqual(len(self.hub.requests), n)
        self.assertEqual(before, {str(p): p.read_bytes() for p in Path(self.tmp.name).rglob('*') if p.is_file()})

    def test_command_only_hook_stdin_no_secret_output(self):
        code = self.hub.issue_code()
        ev = dict(session_id=SID, hook_event_name='UserPromptSubmit', turn_id='command',
                  prompt='$sessiontalk ' + code, cwd='/example')
        p = subprocess.run([sys.executable, '-I', str(PLUGIN/'scripts/sessiontalk.py'), 'hook', 'UserPromptSubmit'],
                           input=json.dumps(ev), text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0)
        self.assertNotIn(code, p.stdout + p.stderr)
        self.assertNotIn(ev['prompt'], p.stdout + p.stderr)
        self.assertNotIn('stp_', p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertIn('연결됨', result['systemMessage'])
        self.assertEqual(result['decision'], 'block')     # 이미 연결된 세션(setUp)에 다시 보낸 연결 줄은 막는다 — 새 연결은 test_connect_turns_wait_mode_on
        self.assertNotIn('hookSpecificOutput', result)

    def assert_command_blocked(self, result, prompt):
        self.assertEqual(result.get('decision'), 'block')
        self.assertNotIn('hookSpecificOutput', result)
        encoded = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(prompt, encoded)
        self.assertNotIn('stc_', encoded)
        self.assertNotIn('stp_', encoded)

    def test_connect_turns_wait_mode_on(self):
        """(0.2.5 · 12-23 PM 실측 «쉬는 창에 보낸 글 240초 무응답») 새 연결 = 곧바로 상주: 대기 모드가 켜지고 연결 입력은 막지 않는다 ·
        이미 연결된 세션의 /sessiontalk(상태)·실패한 연결은 그대로 막는다."""
        A._wait_set(self.sess, False, 'test')
        S.leave('codex', SID)
        r = self.event('UserPromptSubmit', 'reconnect', prompt='$sessiontalk ' + self.hub.issue_code())
        self.assertNotIn('decision', r)
        self.assertIn('세션톡 대기 모드 켬(연결과 함께)', r['systemMessage'])
        # (0.2.9 · T1229-035009-5b11) 연결 직후 = «자동 점검 중»(①②③ ✓ · ④⑤ ⏳) · ST-OK 는 아직 없다
        self.assertIn('연결 완료 · 자동 점검 중 — ① 훅 실행 ✓ ② 계정 연결 ✓ ③ 세션 등록 ✓ (세션톡 연결됨', r['systemMessage'])
        self.assertNotIn('ST-OK', r['systemMessage'])
        self.drain_selftest(self.hub.tag_of('codex', SID))
        ctx = r['hookSpecificOutput']                                                   # (0.2.6) 모델이 읽는 문맥 — 도구 금지 · «대기» 한 단어
        self.assertEqual(ctx['hookEventName'], 'UserPromptSubmit')
        for need in ('이미 처리했습니다', '도구를 쓰지 마세요', '스킬 파일도 열지 마세요', '«대기» 한 단어만 답하고'):
            self.assertIn(need, ctx['additionalContext'])
        self.assertNotIn('stc_', json.dumps(r, ensure_ascii=False))
        self.assertTrue(S.read_json(os.path.join(self.sess.dir, 'codex-wait.json'), {}).get('on'))
        self.assertEqual(S.read_json(os.path.join(self.sess.dir, 'codex.json'), {}).get('turn'), 'reconnect')   # 턴 기록(그 턴의 Stop 이 기다리게)
        r = self.event('UserPromptSubmit', 'status', prompt='$sessiontalk')
        self.assertEqual(r.get('decision'), 'block')                                   # 연결된 뒤의 상태 명령은 막는다

    def _stop_proc(self, turn, budget):
        ev = dict(session_id=SID, hook_event_name='Stop', turn_id=turn, cwd='/example', last_assistant_message='대기',
                  transcript_path=str(Path(self.tmp.name) / 'none.jsonl'))
        env = dict(os.environ, SESSIONTALK_CODEX_WAIT_BUDGET_S=str(budget))
        t0 = time.time()
        p = subprocess.Popen([sys.executable, '-I', str(PLUGIN / 'scripts/sessiontalk.py'), 'hook', 'Stop'], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        p.stdin.write(json.dumps(ev)); p.stdin.close()
        return p, t0

    def test_connect_turn_end_really_waits_in_a_live_hook_process(self):
        """(0.2.6 · PM 재실측 «쉬는 창에 보낸 글 180초 무응답 — Stop 훅이 기다리지 않음») 실제 프로세스로: 연결 줄 → 모델 진입 → 그 턴의
        Stop 훅 프로세스가 대기 시간만큼 살아 있다가 «대기 계속» 을 내고 · 기다리는 중 글이 오면 곧바로 그 글을 넣는다."""
        A._wait_set(self.sess, False, 'test')
        S.leave('codex', SID)
        r = self.event('UserPromptSubmit', 'live', prompt='$sessiontalk ' + self.hub.issue_code())
        self.assertNotIn('decision', r)
        self.drain_selftest(self.hub.tag_of('codex', SID))                              # (0.2.9) 이 시험은 «글 없이 기다림» 을 본다
        self.event('PreModelRequest', 'live')
        p, t0 = self._stop_proc('live', 3)
        time.sleep(1.5)
        self.assertIsNone(p.poll())                                                     # 턴이 끝났는데 훅 프로세스가 살아서 기다린다
        out = p.stdout.read(); p.wait(30)
        self.assertGreaterEqual(time.time() - t0, 2.8)
        self.assertEqual(json.loads(out), {'decision': 'block', 'reason': A.WAIT_RENEW_TEXT})
        # 이어가기 턴('대기')의 Stop 도 다시 기다리고, 그사이 온 글은 곧바로 넣는다
        self.event('PreModelRequest', 'live')
        p, t0 = self._stop_proc('live', 20)
        time.sleep(1.0)
        self.assertIsNone(p.poll())
        self.hub.push(self.hub.tag_of('codex', SID), '쉬는 창에 보낸 글')               # 다시 연결해 tag 가 새로 생겼다
        out = p.stdout.read(); p.wait(30)
        self.assertLess(time.time() - t0, 15)
        r = json.loads(out)
        self.assertEqual(r.get('decision'), 'block')
        self.assertIn('쉬는 창에 보낸 글', r['reason'])

    def test_command_failure_still_blocks_original_prompt(self):
        prompt = '/sessiontalk ' + self.hub.issue_code()
        with mock.patch.object(S, 'run_command', return_value={'line': '연결 실패'}):
            result = self.event('UserPromptSubmit', 'failed-command', prompt=prompt)
        self.assert_command_blocked(result, prompt)
        self.assertEqual(result['systemMessage'], '연결 실패')

    def test_command_lock_contention_still_blocks_original_prompt(self):
        prompt = '$sessiontalk ' + self.hub.issue_code()
        with mock.patch.object(S.FileLock, 'acquire', return_value=False):
            result = self.event('UserPromptSubmit', 'busy-command', prompt=prompt)
        self.assert_command_blocked(result, prompt)

    def test_command_exception_still_blocks_without_exception_text(self):
        prompt = '$sessiontalk ' + self.hub.issue_code()
        with mock.patch.object(S, 'run_command', side_effect=OSError(prompt)):
            result = self.event('UserPromptSubmit', 'error-command', prompt=prompt)
        self.assert_command_blocked(result, prompt)

    def test_command_missing_native_identity_blocks_without_exchange(self):
        prompt = '$sessiontalk ' + self.hub.issue_code()
        with mock.patch.object(S, 'run_command') as run:
            result = A.handle({'hook_event_name': 'UserPromptSubmit', 'prompt': prompt})
        run.assert_not_called()
        self.assert_command_blocked(result, prompt)

    def test_command_result_cannot_echo_credentials(self):
        prompt = '$sessiontalk ' + self.hub.issue_code()
        with mock.patch.object(S, 'run_command', return_value={'line': prompt}):
            result = self.event('UserPromptSubmit', 'bad-line', prompt=prompt)
        self.assert_command_blocked(result, prompt)

    def test_duplicate_command_hook_does_not_exchange_code_twice(self):
        code = self.hub.issue_code()
        prompt = '$sessiontalk ' + code
        first = self.event('UserPromptSubmit', 'command-2', prompt=prompt)
        n = len([r for r in self.hub.requests if r['path'] == '/claim'])
        second = self.event('UserPromptSubmit', 'command-2', prompt=prompt)
        self.assertEqual(first, second)
        self.assertEqual(len([r for r in self.hub.requests if r['path'] == '/claim']), n)
        self.assertNotIn(code, json.dumps(first))

    def test_common_receipt_survives_adapter_receipt_write_failure(self):
        text = self.offer()
        self.event('UserPromptSubmit', 'remote', prompt=text)
        real = S.write_json
        def fail_receipt(path, value):
            if str(path).endswith('codex.json') and value.get('receipt'):
                raise OSError('synthetic adapter disk failure')
            return real(path, value)
        with mock.patch.object(S, 'write_json', side_effect=fail_receipt):
            with self.assertRaises(OSError):
                self.event('PreModelRequest', 'remote')
        self.event('Stop', 'remote', last_assistant_message='recovered')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['recovered'])

    def test_consumption_lease_failure_does_not_inject(self):
        self.hub.push(self.tag, 'question')
        self.begin('local', 'continue')
        with mock.patch.object(S.Api, 'ack', return_value={'ok':False, 'status':503, 'code':'unavailable'}):
            r = self.event('Stop', 'local', last_assistant_message='local')
        self.assertNotIn('reason', r)
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])

    def test_adapter_serializes_native_events(self):
        lock = S.FileLock(os.path.join(self.sess.dir, 'codex-adapter.lock'))
        self.assertTrue(lock.acquire())
        try:
            self.assertEqual(self.event('UserPromptSubmit', prompt='hello'), {})
        finally:
            lock.release()

    def test_account_binding_change_blocks_stale_stop(self):
        text = self.offer()
        self.begin('remote', text)
        self.sess.update(turn_origin=None)
        with mock.patch.object(S, 'current_binding', return_value={'account_id':'another'}):
            self.event('Stop', 'remote', last_assistant_message='old account')
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_duplicate_prompt_after_model_does_not_reset_receipt(self):
        text = self.offer()
        self.begin('remote', text)
        self.event('UserPromptSubmit', 'remote', prompt=text)
        self.event('Stop', 'remote', last_assistant_message='once')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['once'])

    def native_offer(self):
        self.transcript = Path(self.tmp.name) / 'native.jsonl'
        self.transcript.write_text(json.dumps({'type':'session_meta', 'payload':{'id':SID}}) + '\n')
        self.append_native({'type':'turn_context', 'payload':{'turn_id':'local'}})
        self.hub.push(self.tag, 'native continuation question')
        self.begin('local', 'continue')
        result = self.event('Stop', 'local', transcript_path=str(self.transcript), last_assistant_message='direct answer')
        self.assertEqual(result.get('decision'), 'block')
        return result['reason']

    def append_native(self, row):
        with self.transcript.open('a') as f:
            f.write(json.dumps(row) + '\n')

    def native_input(self, text, role='user', hook=None):
        hook = hook or 'stop:4:' + str(PLUGIN/'hooks/hooks.json')
        self.append_native({'type':'response_item', 'payload':{'type':'message', 'role':role,
            'content':[{'type':'input_text', 'text':'<hook_prompt hook_run_id="' + hook + '">' + text + '</hook_prompt>'}]}})

    def native_model(self, turn='local'):
        return self.event('PreModelRequest', turn, transcript_path=str(self.transcript))

    def test_same_turn_native_continuation_receipt_and_reply(self):
        text = self.native_offer()
        self.event('Stop', 'local', last_assistant_message='duplicate direct answer')
        self.assertEqual(self.hub.answers(self.tag), [])
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.native_input(text)
        self.native_model()
        self.native_model()
        self.event('Stop', 'local', last_assistant_message='42')
        self.event('Stop', 'local', last_assistant_message='duplicate')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['42'])
        self.assertEqual(len(self.hub.acks(self.tag, 'delivered')), 1)

    def test_same_turn_can_deliver_two_distinct_answers(self):
        text = self.native_offer()
        self.native_input(text); self.native_model()
        self.hub.push(self.tag, 'second question')
        result = self.event('Stop', 'local', transcript_path=str(self.transcript), last_assistant_message='first answer')
        self.assertEqual(result.get('decision'), 'block')
        self.native_input(result['reason']); self.native_model()
        self.event('Stop', 'local', last_assistant_message='second answer')
        answers = self.hub.answers(self.tag)
        self.assertEqual([x['text'] for x in answers], ['first answer', 'second answer'])
        self.assertNotEqual(answers[0]['reply_to'], answers[1]['reply_to'])

    def test_continuation_rejects_non_exact_or_wrong_source_evidence(self):
        text = self.native_offer()
        baseline = self.transcript.read_bytes()
        for role, body, source in [('assistant', text, None), ('user', 'quote: '+text, None),
                                    ('user', text, 'stop:4:/another/hooks.json'),
                                    ('user', S.DELIVERY_RE.search(text).group(0), None)]:
            with self.subTest(role=role, source=source, exact=body==text):
                self.transcript.write_bytes(baseline)
                self.native_input(body, role, source); self.native_model()
                self.event('Stop', 'local', last_assistant_message='not remote')
                self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
                self.assertEqual(self.hub.answers(self.tag), [])

    def test_continuation_rejects_wrong_turn_and_later_direct_input(self):
        text = self.native_offer()
        self.native_input(text)
        self.native_model('other')
        self.assertFalse(any(d.get('confirmed_at') for d in S.open_deliveries(self.sess)))
        self.append_native({'type':'turn_context', 'payload':{'turn_id':'other'}})
        self.native_model()
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.event('UserPromptSubmit', 'manual', prompt='different input')
        self.native_model('manual')
        self.event('Stop', 'manual', last_assistant_message='direct answer')
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_continuation_requires_unchanged_transcript_identity(self):
        text = self.native_offer()
        self.native_input(text)
        replacement = self.transcript.with_suffix('.replacement')
        replacement.write_bytes(self.transcript.read_bytes())
        replacement.replace(self.transcript)
        self.native_model()
        self.event('Stop', 'local', last_assistant_message='unproven')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_continuation_interrupt_and_restart_do_not_upload(self):
        text = self.native_offer()
        self.native_input(text)
        self.event('Interrupt', 'local')
        self.native_model()
        self.event('Stop', 'local', last_assistant_message='cancelled')
        self.event('SessionStart')
        self.native_model()
        self.event('Stop', 'local', last_assistant_message='resumed')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_native_receipt_write_failure_recovers_without_reinjection(self):
        text = self.native_offer()
        self.native_input(text)
        real = S.write_json
        def fail_receipt(path, value):
            if str(path).endswith('codex.json') and value.get('receipt'):
                raise OSError('synthetic adapter receipt write failure')
            return real(path, value)
        with mock.patch.object(S, 'write_json', side_effect=fail_receipt):
            with self.assertRaises(OSError):
                self.native_model()
        self.event('Stop', 'local', last_assistant_message='recovered native answer')
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['recovered native answer'])

    def test_native_closed_turn_record_is_not_receipt(self):
        text = self.native_offer()
        self.native_input(text)
        self.append_native({'type':'event_msg', 'payload':{'type':'task_complete', 'turn_id':'local'}})
        self.native_model()
        self.event('Stop', 'local', last_assistant_message='stale')
        self.assertEqual(self.hub.acks(self.tag, 'delivered'), [])
        self.assertEqual(self.hub.answers(self.tag), [])


@unittest.skipIf(fake_server is None, 'FakeHub is not bundled with the standalone plugin')
class WaitModeTests(unittest.TestCase):
    """세션톡 대기 모드: Stop 훅 안에서 기다리다 글이 오면 같은 턴 이어가기로 넣는다(시간 상수는 짧게 바꿔 시험)."""
    event = AdapterTests.event
    begin = AdapterTests.begin
    append_native = AdapterTests.append_native
    native_input = AdapterTests.native_input
    native_model = AdapterTests.native_model

    def setUp(self):
        AdapterTests.setUp(self)
        for name, value in (('WAIT_BUDGET_S', 8.0), ('WAIT_POLL_S', 0.05)):
            p = mock.patch.object(A, name, value)
            p.start(); self.addCleanup(p.stop)
        self.transcript = Path(self.tmp.name) / 'native.jsonl'
        self.transcript.write_text(json.dumps({'type':'session_meta', 'payload':{'id':SID}}) + '\n')

    def wait_file(self):
        return S.read_json(os.path.join(self.sess.dir, 'codex-wait.json'), {})

    def wait_on(self, turn='w', prompt='세션톡 대기 모드'):
        r = self.event('UserPromptSubmit', turn, prompt=prompt)
        self.assertNotEqual(r.get('decision'), 'block')            # 켜는 입력은 모델로 간다(그 턴의 Stop 에서 기다림)
        self.assertEqual(r.get('systemMessage'), A.WAIT_ON_LINE)
        self.assertTrue(self.wait_file().get('on'))
        self.event('PreModelRequest', turn, transcript_path=str(self.transcript))
        return r

    def stop_bg(self, turn='w', last='대기'):
        import threading
        box = {}
        def run():
            box['r'] = self.event('Stop', turn, transcript_path=str(self.transcript), last_assistant_message=last)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t, box

    def until(self, cond, timeout=10.0):
        import time
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.02)
        return False

    def waiting(self):
        return os.path.exists(os.path.join(self.sess.dir, 'codex-wait.lock'))

    def test_hooks_json_stop_timeout_matches_budget(self):
        hooks = json.loads((PLUGIN / 'hooks/hooks.json').read_text())
        stop = hooks['hooks']['Stop'][0]['hooks'][0]
        self.assertEqual(stop['timeout'], A.WAIT_STOP_TIMEOUT_S)
        self.assertLess(REAL_WAIT_BUDGET_S + 20, A.WAIT_STOP_TIMEOUT_S)     # 패치 전 상수(570 < 600)
        self.assertEqual(json.loads((PLUGIN / 'plugin.json').read_text())['version'], '0.2.9')

    def test_connect_selftest_round_trip_then_st_ok(self):
        """(0.2.9 · T1229-035009-5b11) 연결 줄 1회 → ①②③ 즉시(«연결 완료 · 자동 점검 중» · ST-OK 없음) → 본체에 자가점검 글 요청 →
        Stop 대기 루프가 ⑤ 시작 → 자가점검 글을 받아 플러그인이 스스로 답(④ 왕복 · 본체 접수 201 · 받음 확인) → 다섯 항목 통과한 Stop 에서만 ST-OK.
        모델에는 자가점검 글이 들어가지 않는다."""
        A._wait_set(self.sess, False, 'test')
        S.leave('codex', SID)
        r = self.event('UserPromptSubmit', 'st1', prompt='$sessiontalk ' + self.hub.issue_code())
        self.assertNotIn('decision', r)
        self.assertIn('연결 완료 · 자동 점검 중 — ① 훅 실행 ✓ ② 계정 연결 ✓ ③ 세션 등록 ✓', r['systemMessage'])
        self.assertIn('④ 메시지 왕복 ⏳ ⑤ 대기 준비 ⏳', r['systemMessage'])
        self.assertNotIn('ST-OK', r['systemMessage'])
        tag = self.hub.tag_of('codex', SID)
        pending = [row['msg']['text'] for row in self.hub.msgs.get(tag, [])]
        self.assertEqual(len(pending), 1)                                 # 본체가 자가점검 글 한 건을 넣었다
        self.assertTrue(pending[0].startswith('[세션톡 자가점검]'))
        self.native_model('st1')
        t, box = self.stop_bg(turn='st1')
        t.join(20)
        self.assertFalse(t.is_alive())
        out = box['r']
        self.assertEqual((out.get('decision'), out.get('reason')), ('block', A.ST_OK_CONTINUE))
        self.assertEqual(out.get('systemMessage'), A.ST_OK_LINE)
        answers = self.hub.answers(tag)
        self.assertEqual([(a['text'], a['reply_to'] is not None) for a in answers], [(A.SELFTEST_REPLY, True)])
        self.assertEqual(len(self.hub.acks(tag, 'delivered')), 1)
        rec = S.read_json(os.path.join(self.sess.dir, A.SELFTEST_FILE), {})
        self.assertEqual(sorted(k for k, v in rec['steps'].items() if v['ok']), ['1', '2', '3', '4', '5'])
        self.assertNotIn('[세션톡 자가점검]', out['reason'])                 # 모델에 넣지 않는다
        self.assertEqual(self.sess.state().get('stored') or {}, {})         # 로컬에도 남지 않는다
        # 두 번째 Stop(이어가기 턴 '대기')은 평소 대기(ST-OK 는 한 번만) — 대기 갱신 시험과 같은 순서
        self.event('PreModelRequest', 'st1', transcript_path=str(self.transcript))
        t2, box2 = self.stop_bg(turn='st1')
        self.assertTrue(self.until(self.waiting))
        self.event('UserPromptSubmit', 'off', prompt='세션톡 대기 끝')
        t2.join(10)
        self.assertNotIn('ST-OK', json.dumps(box2.get('r') or {}, ensure_ascii=False))

    def test_code_missing_line_reaches_user(self):
        """(0.2.8 · T1229-023136-db44) 주소만 있고 코드 없는 연결 줄 → 공통 0.5.4 안내가 그대로 사용자에게(«stc_…» 자리표시를 비밀로 오인해 지우지 않는다) · 실제 코드 모양은 여전히 가린다."""
        S.leave('codex', SID)
        r = self.event('UserPromptSubmit', 'nocode', prompt='$sessiontalk ' + self.hub.url)
        self.assertEqual(r.get('decision'), 'block')
        self.assertIn('연결 줄에 연결 코드(stc_…)가 빠졌습니다', r['systemMessage'])
        self.assertIn('더보기 › 연결 › 터미널(CLI)', r['systemMessage'])
        self.assertEqual(A.command_line('x stc_abcdefghijklmnop y'), '세션톡 처리 결과를 확인하지 못했습니다. 상태를 확인한 뒤 다시 시도하세요.')
        self.assertEqual(A.command_line('연결 줄에 연결 코드(stc_…)가 빠졌습니다'), '연결 줄에 연결 코드(stc_…)가 빠졌습니다')

    def test_wait_commands_on_off_and_not_connected(self):
        for i, (on, off) in enumerate((('세션톡 대기 모드', '세션톡 대기 끝'), ('$sessiontalk wait', '$sessiontalk wait off'),
                                       ('  세션톡  대기 모드 ', '/sessiontalk wait off'))):
            with self.subTest(on=on):
                self.wait_on('t%d' % i, on)
                r = self.event('UserPromptSubmit', 'off', prompt=off)
                self.assertEqual(r.get('decision'), 'block')
                self.assertEqual(r.get('systemMessage'), A.WAIT_OFF_LINE)
                self.assertFalse(self.wait_file().get('on'))
        other = A.handle(dict(session_id='99999999-2222-4333-8444-555555555555', hook_event_name='UserPromptSubmit',
                              turn_id='x', cwd='/example', prompt='$sessiontalk wait'))
        self.assertEqual(other.get('decision'), 'block')
        self.assertEqual(other.get('systemMessage'), A.WAIT_NOT_CONNECTED)
        # 비슷하지만 다른 입력은 대기 명령이 아니다(모델로 간다·켜지지 않음)
        self.event('UserPromptSubmit', 'n', prompt='세션톡 대기 모드가 뭐야?')
        self.assertFalse(self.wait_file().get('on'))
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(A.main(['status']), 0)
        status = json.loads(out.getvalue())
        self.assertFalse(status['idle_receive'])
        self.assertFalse(status['queue_enabled'])
        self.assertEqual(status['wait_mode'], 'on_connect_stop_hook')

    def test_wait_off_stop_returns_immediately(self):
        self.begin('plain', 'hello')
        r = self.event('Stop', 'plain', last_assistant_message='hi')
        self.assertEqual(r, {})
        self.assertFalse(self.waiting())

    def test_message_during_wait_injects_then_answer_uploaded_once(self):
        self.wait_on()
        t, box = self.stop_bg()
        self.assertTrue(self.until(self.waiting))
        self.assertEqual(self.hub.answers(self.tag), [])            # '대기' 같은 턴 끝 답은 올리지 않는다
        self.hub.push(self.tag, 'question while idle')
        t.join(10)
        self.assertFalse(t.is_alive())
        r = box['r']
        self.assertEqual(r.get('decision'), 'block')
        self.assertIn('question while idle', r['reason'])
        self.assertTrue(S.DELIVERY_RE.search(r['reason']))
        offered = [d for d in (self.sess.state().get('deliveries') or {}).values() if d.get('via') == 'wait']
        self.assertEqual(len(offered), 1)
        # 같은 턴 이어가기 수신 확인 → 답 → 업로드 1회
        self.native_input(r['reason']); self.native_model('w')
        t2, box2 = self.stop_bg(last='idle answer')
        self.assertTrue(self.until(lambda: self.hub.answers(self.tag)))
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['idle answer'])
        self.assertTrue(self.until(lambda: self.hub.acks(self.tag, 'delivered')))
        self.assertEqual(len(self.hub.acks(self.tag, 'delivered')), 1)
        self.assertTrue(self.until(self.waiting))                    # 답을 올린 뒤 다시 기다린다
        self.event('UserPromptSubmit', 'off', prompt='세션톡 대기 끝')
        t2.join(10)
        self.assertFalse(t2.is_alive())
        self.assertEqual(box2['r'], {})
        self.assertEqual([x['text'] for x in self.hub.answers(self.tag)], ['idle answer'])

    def test_budget_expiry_returns_short_continuation_then_waits_again(self):
        A.WAIT_BUDGET_S = 0.3
        self.wait_on()
        r = self.event('Stop', 'w', transcript_path=str(self.transcript), last_assistant_message='대기')
        self.assertEqual(r, {'decision': 'block', 'reason': A.WAIT_RENEW_TEXT})
        self.assertEqual(self.wait_file().get('renews'), 1)
        self.event('PreModelRequest', 'w', transcript_path=str(self.transcript))
        r = self.event('Stop', 'w', transcript_path=str(self.transcript), last_assistant_message='대기')
        self.assertEqual(r, {'decision': 'block', 'reason': A.WAIT_RENEW_TEXT})
        self.assertEqual(self.wait_file().get('renews'), 2)
        self.assertEqual(self.hub.answers(self.tag), [])
        # (0.2.5) 이어가기 한 주기(≈24시간)가 끝나도 끄지 않고 다음 주기로 — 끌 때까지 자동 연장
        with mock.patch.object(A, 'WAIT_RENEW_MAX', 2):
            self.event('PreModelRequest', 'w', transcript_path=str(self.transcript))
            r = self.event('Stop', 'w', transcript_path=str(self.transcript), last_assistant_message='대기')
        self.assertEqual(r, {'decision': 'block', 'reason': A.WAIT_RENEW_TEXT})
        self.assertTrue(self.wait_file().get('on'))
        self.assertEqual((self.wait_file().get('renews'), self.wait_file().get('cycles')), (1, 1))
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_no_auto_answer_cap_even_after_many_turns(self):
        """(0.5.2 · 회장님 결정 12-22) 자동 답 상한 없음 — 예전 상한(8)을 크게 넘은 연속 계수에서도 대기 중 글을 그대로 넣는다."""
        self.wait_on()
        self.sess.update(consecutive=50, daily=500, day=time.strftime('%Y-%m-%d', time.gmtime()), auto_at=time.time())
        self.hub.push(self.tag, 'still answered', kind='session', engine='grok', sender='다른 세션')
        r = self.event('Stop', 'w', transcript_path=str(self.transcript), last_assistant_message='대기')
        self.assertNotIn('상한', json.dumps(r, ensure_ascii=False))
        self.assertTrue(r.get('decision') == 'block' or self.until(self.waiting))

    def test_interrupt_ends_waiting_and_turns_mode_off(self):
        self.wait_on()
        t, box = self.stop_bg()
        self.assertTrue(self.until(self.waiting))
        self.event('Interrupt', 'w')
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual(box['r'], {})
        self.assertFalse(self.wait_file().get('on'))
        self.assertEqual(self.wait_file().get('off_reason'), 'interrupt')
        self.hub.push(self.tag, 'after interrupt')
        self.begin('next', 'hello')
        r = self.event('Stop', 'next', last_assistant_message='hi')
        self.assertEqual(r.get('decision'), 'block')                 # 일반 턴 끝 수신은 그대로
        self.assertFalse(self.waiting())

    def test_user_prompt_while_waiting_releases_stop(self):
        self.wait_on()
        t, box = self.stop_bg()
        self.assertTrue(self.until(self.waiting))
        self.event('UserPromptSubmit', 'typed', prompt='a direct question')
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual(box['r'], {})
        self.assertTrue(self.wait_file().get('on'))                  # 대기 모드는 켜진 채 — 그 턴이 끝나면 다시 기다린다

    def test_second_concurrent_stop_does_not_double_wait(self):
        self.wait_on()
        t, box = self.stop_bg()
        self.assertTrue(self.until(self.waiting))
        r = self.event('Stop', 'w', transcript_path=str(self.transcript), last_assistant_message='dup')
        self.assertEqual(r, {})
        self.hub.push(self.tag, 'one message')
        t.join(10)
        self.assertEqual(box['r'].get('decision'), 'block')
        self.assertEqual(len([d for d in (self.sess.state().get('deliveries') or {}).values() if d.get('via') == 'wait']), 1)

    def test_leave_while_waiting_ends_wait(self):
        self.wait_on()
        t, box = self.stop_bg()
        self.assertTrue(self.until(self.waiting))
        S.set_enabled('codex', SID, False)
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual(box['r'], {})


if __name__ == '__main__':
    unittest.main()
