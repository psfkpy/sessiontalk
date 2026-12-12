"""Grok adapter against the shared fake server. No live Grok session."""
import importlib.util
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "devserver"))
import fake_server  # noqa: E402

SID = "sid-test-1"
HOOK_PATH = Path(__file__).resolve().parents[1] / "scripts" / "st_hook.py"


def load_hook():
    spec = importlib.util.spec_from_file_location("st_hook_grok", HOOK_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HookTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="stgrok-")
        self.hub = fake_server.FakeHub().start()
        os.environ["SESSIONTALK_HOME"] = self.home
        os.environ["SESSIONTALK_BASE_URL"] = self.hub.url
        os.environ.pop("GROK_SESSION_ID", None)
        self.hook = load_hook()

    def tearDown(self):
        self.hub.stop()
        os.environ.pop("SESSIONTALK_HOME", None)
        os.environ.pop("SESSIONTALK_BASE_URL", None)

    def event(self, **extra):
        base = {"sessionId": SID, "cwd": "/work/demo"}
        base.update(extra)
        return base

    def connect(self):
        code = self.hub.issue_code()
        reply = self.hook.handle(self.event(
            hookEventName="UserPromptSubmit", prompt="/sessiontalk " + code,
        ))
        self.code = code
        self.tag = self.hub.tag_of("grok", SID)
        return reply

    def test_claim_hides_code_and_reports_idle_false(self):
        reply = self.connect()
        self.assertEqual(reply["decision"], "block")
        self.assertNotIn(self.code, reply["reason"])
        self.assertIn("시험 계정", reply["reason"])
        self.assertIsNotNone(self.tag)
        auth = Path(self.home) / "auth.json"
        self.assertEqual(stat.S_IMODE(auth.stat().st_mode), 0o600)
        self.hub.advance(91)
        self.assertEqual(self.hub.screen_state(self.tag), "쉼")

    def test_bad_code_is_not_sent(self):
        reply = self.hook.handle(self.event(
            hookEventName="UserPromptSubmit", prompt="/sessiontalk once-code-9",
        ))
        self.assertEqual(reply["decision"], "block")
        self.assertIn("연결 코드 형식이 아닙니다", reply["reason"])
        self.assertIsNone(self.hub.tag_of("grok", SID))

    def test_missing_prompt_field_does_not_block(self):
        self.assertEqual(self.hook.handle(self.event(hookEventName="UserPromptSubmit")), {})

    def test_stop_holds_until_transcript_matches(self):
        self.connect()
        self.hub.push(self.tag, "안녕")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        self.assertEqual(first["decision"], "block")
        self.assertIn("안녕", first["reason"])
        self.assertIn("st:", first["reason"])
        self.assertTrue(self.hub.acks(self.tag, "holding"))
        self.assertFalse(self.hub.acks(self.tag, "delivered"))
        second = self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", stopHookActive=True,
            lastAssistantMessage="이어가기 답",
        ))
        self.assertNotIn("decision", second)
        self.assertFalse(self.hub.acks(self.tag, "delivered"))
        self.assertEqual(self.hub.answers(self.tag), [])
        path = Path(self.home) / "transcript.jsonl"
        path.write_text(json.dumps({
            "type": "user",
            "message": {"role": "user", "content": first["reason"]},
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        third = self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", stopHookActive=True,
            transcript_path=str(path), lastAssistantMessage="기록으로 확인된 답",
        ))
        self.assertNotIn("decision", third)
        self.assertTrue(self.hub.acks(self.tag, "delivered"))
        answers = self.hub.answers(self.tag)
        self.assertEqual(len(answers), 1)
        self.assertIn("기록으로 확인된 답", answers[0]["text"])
        self.assertTrue(answers[0]["reply_to"])

    def test_assistant_echo_is_not_evidence(self):
        self.connect()
        self.hub.push(self.tag, "메아리")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        path = Path(self.home) / "echo.jsonl"
        path.write_text(json.dumps({
            "type": "assistant",
            "message": {"role": "assistant", "content": first["reason"]},
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", stopHookActive=True,
            transcript_path=str(path), lastAssistantMessage="따라 적음",
        ))
        self.assertFalse(self.hub.acks(self.tag, "delivered"))

    def test_cancel_drops_binding(self):
        self.connect()
        self.hub.push(self.tag, "중단")
        self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        self.hook.handle(self.event(hookEventName="StopCancelled", reason="user_interrupt"))
        self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", lastAssistantMessage="다른 답",
        ))
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_seventh_inject_is_the_last(self):
        self.connect()
        self.hub.push(self.tag, "첫째")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        path = Path(self.home) / "cap.jsonl"
        path.write_text(json.dumps({
            "type": "user",
            "message": {"role": "user", "content": first["reason"]},
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        session = self.hook.S.Session("grok", SID)
        session.update(lambda st: st.update(block_streak=7))
        self.hub.push(self.tag, "둘째")
        capped = self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", stopHookActive=True,
            transcript_path=str(path), lastAssistantMessage="일곱 다음",
        ))
        self.assertNotIn("decision", capped)
        self.assertNotIn("둘째", json.dumps(capped, ensure_ascii=False))

    def test_clipped_answer_is_not_uploaded(self):
        self.connect()
        self.hub.push(self.tag, "잘림")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        path = Path(self.home) / "clip.jsonl"
        path.write_text(json.dumps({
            "type": "user",
            "message": {"role": "user", "content": first["reason"]},
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", stopHookActive=True,
            transcript_path=str(path),
            lastAssistantMessage="앞부분 … [+400 chars]",
        ))
        self.assertEqual(self.hub.answers(self.tag), [])
        self.assertTrue(self.hub.acks(self.tag, "delivered"))


    def test_quoted_injection_is_not_evidence(self):
        self.connect()
        self.hub.push(self.tag, "인용")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        path = Path(self.home) / "quote.jsonl"
        path.write_text(json.dumps({
            "type": "user",
            "message": {"role": "user", "content": "앞에 " + first["reason"] + " 뒤"},
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", stopHookActive=True,
            transcript_path=str(path), lastAssistantMessage="인용 답",
        ))
        self.assertFalse(self.hub.acks(self.tag, "delivered"))
        self.assertEqual(self.hub.answers(self.tag), [])

    def test_surrounding_whitespace_still_matches(self):
        self.connect()
        self.hub.push(self.tag, "여백")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        path = Path(self.home) / "ws.jsonl"
        path.write_text(json.dumps({
            "type": "user",
            "message": {"role": "user", "content": "\n" + first["reason"] + "\r\n"},
        }, ensure_ascii=False) + "\n", encoding="utf-8")
        self.hook.handle(self.event(
            hookEventName="Stop", reason="end_turn", stopHookActive=True,
            transcript_path=str(path), lastAssistantMessage="여백 답",
        ))
        self.assertTrue(self.hub.acks(self.tag, "delivered"))
        self.assertIn("여백 답", self.hub.answers(self.tag)[0]["text"])

    def test_measured_stop_prefix_confirms_only_that_shape(self):
        """Grok 1.0.106 headless: Stop hook feedback, newline, bullet, then the two-line injection."""
        self.connect()
        self.hub.push(self.tag, "실측글")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        reason = first["reason"]
        self.assertEqual(len(reason.split("\n")), 2)
        self.assertTrue(reason.startswith("[세션톡 · "))
        self.assertIn("st:", reason.split("\n", 1)[1])
        prefix = self.hook.STOP_FEEDBACK_PREFIX
        measured = prefix + reason
        self.assertTrue(self.hook.S.input_matches(measured, reason, self.hook.PREFIXES))
        self.assertFalse(self.hook.S.input_matches(measured, reason, ("",)))
        self.assertFalse(self.hook.S.input_matches(
            measured, reason, ("Stop hook feedback:\n",)))
        path = Path(self.home) / "measured.jsonl"

        def cell(text):
            return json.dumps({
                "type": "user",
                "synthetic_reason": "stop_hook_feedback",
                "content": [{"type": "text", "text": text}],
            }, ensure_ascii=False) + "\n"

        def turn(text, answer):
            path.write_text(cell(text), encoding="utf-8")
            return self.hook.handle(self.event(
                hookEventName="Stop", reason="end_turn", stopHookActive=True,
                transcript_path=str(path), lastAssistantMessage=answer,
            ))

        turn("Stop hook feedback:\n" + reason, "다른 접두 답")
        self.assertFalse(self.hub.acks(self.tag, "delivered"))
        self.assertEqual(self.hub.answers(self.tag), [])
        turn(reason + " 덧붙임", "접두 없는 덧붙임")
        self.assertFalse(self.hub.acks(self.tag, "delivered"))
        self.assertEqual(self.hub.answers(self.tag), [])
        turn(measured, "실측 답")
        self.assertTrue(self.hub.acks(self.tag, "delivered"))
        answers = self.hub.answers(self.tag)
        self.assertEqual(len(answers), 1)
        self.assertIn("실측 답", answers[0]["text"])

    def test_interactive_transcript_is_updates_but_input_is_in_chat_history(self):
        """〔실측 2026-12-12 · Grok 1.0.106 · 대화형〕 훅의 transcript_path 는 updates.jsonl 이고 넣은 글의 입력 칸은
        같은 폴더 chat_history.jsonl 에만 있다 — 그 파일로 확인해 답이 올라가야 한다(종전 판은 영원히 holding)."""
        self.connect()
        self.hub.push(self.tag, "대화형글")
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn"))
        reason = first["reason"]
        sess_dir = Path(self.home) / "grok-session"
        sess_dir.mkdir()
        updates = sess_dir / "updates.jsonl"
        # updates.jsonl 에는 훅 실행·안내 기록만(입력 칸 아님) — 실측 모양
        updates.write_text(json.dumps({"method": "_x.ai/session/update", "params": {"update": {
            "sessionUpdate": "hook_annotation", "message": "↩ Stop blocked by plugin, continuing: " + reason}}},
            ensure_ascii=False) + "\n", encoding="utf-8")
        stop = dict(hookEventName="Stop", reason="end_turn", stopHookActive=True,
                    transcript_path=str(updates), lastAssistantMessage="대화형 답")
        self.hook.handle(self.event(**stop))
        self.assertFalse(self.hub.acks(self.tag, "delivered"))       # chat_history 가 없으면 확인 안 됨
        (sess_dir / "chat_history.jsonl").write_text(json.dumps({
            "type": "user", "content": [{"type": "text", "text": self.hook.STOP_FEEDBACK_PREFIX + reason + "\n"}],
            "synthetic_reason": "stop_hook_feedback"}, ensure_ascii=False) + "\n", encoding="utf-8")
        self.hook.handle(self.event(**stop))
        self.assertTrue(self.hub.acks(self.tag, "delivered"))
        answers = self.hub.answers(self.tag)
        self.assertEqual(len(answers), 1)
        self.assertIn("대화형 답", answers[0]["text"])

    def test_hook_does_not_import_host(self):
        text = HOOK_PATH.read_text(encoding="utf-8")
        self.assertNotIn("pmhub", text)
        self.assertNotIn("import server", text)
        self.assertNotIn("from lib", text)


if __name__ == "__main__":
    unittest.main()
