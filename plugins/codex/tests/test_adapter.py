"""Synthetic native hooks against FakeHub. Never start Codex or a model.

Standalone distribution checks live in test_scaffold.py; integration needs the
sibling devserver, or SESSIONTALK_TEST_FAKE_SERVER naming its directory.
"""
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
        delivery = next(d for d in self.sess.state()['deliveries'].values() if d.get('confirmed_at'))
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
        self.assertTrue(any(d.get('confirmed_at') for d in self.sess.state()['deliveries'].values()))
        self.event('Stop', 'remote', last_assistant_message='cancelled')
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_delivered_ack_has_offered_identity(self):
        text = self.offer()
        did = next(iter(self.sess.state()['deliveries'].values()))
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
        self.assertEqual(result['decision'], 'block')
        self.assertNotIn('hookSpecificOutput', result)

    def assert_command_blocked(self, result, prompt):
        self.assertEqual(result.get('decision'), 'block')
        self.assertNotIn('hookSpecificOutput', result)
        encoded = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(prompt, encoded)
        self.assertNotIn('stc_', encoded)
        self.assertNotIn('stp_', encoded)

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


if __name__ == '__main__':
    unittest.main()
