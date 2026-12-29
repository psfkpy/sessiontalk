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
        # (0.2.7) 연결 뒤 Stop 훅은 감시가 없으면 «모니터를 붙여라» 를 넣는다 — 이 묶음의 기존 시험은 그 지시가 없다는 전제라 끈다
        #   (새 동작은 WatchTests 가 본다)
        self.hook.S.Session("grok", SID).update(gw_watch_tries=self.hook.WATCH_TRIES_MAX)
        return reply

    def test_claim_hides_code_and_reports_idle_false(self):
        reply = self.connect()
        self.assertEqual(reply, {})                                     # (0.2.7) 새 연결은 막지 않는다(그 턴의 Stop 이 모니터를 붙이게 함)
        line = self.hook.S.Session("grok", SID).state().get("gw_connect_line") or ""
        self.assertNotIn(self.code, line)
        self.assertIn("시험 계정", line)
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



class WatchTests(HookTest):
    """(0.2.7 · PM 실측 12-23 Grok 1.0.116: 모니터 출력 한 줄이 쉬는 창에 새 턴을 연다 · Stop 계속하기는 한 턴 8회 한도)
    연결 → 그 턴의 Stop 이 «감시 스크립트에 모니터를 붙여라»(최대 3번) → 감시 스크립트는 끝나지 않고 새 글마다 한 줄 → 깨어난 턴의 Stop 이 글을 넣는다."""
    for _n in [n for n in dir(HookTest) if n.startswith("test_")]:
        locals()[_n] = None                                              # HookTest 의 시험은 다시 돌리지 않는다
    del _n

    def readline(self, p, timeout=20):
        import select
        ready, _, _ = select.select([p.stdout], [], [], timeout)
        self.assertTrue(ready, "감시 스크립트가 %d초 안에 한 줄을 출력하지 않음" % timeout)
        return p.stdout.readline()

    def connect_fresh(self):
        code = self.hub.issue_code()
        reply = self.hook.handle(self.event(hookEventName="UserPromptSubmit", prompt="/sessiontalk " + code))
        self.tag = self.hub.tag_of("grok", SID)
        return reply, code

    def test_connect_passes_and_stop_orders_monitor_until_watch_alive(self):
        reply, code = self.connect_fresh()
        self.assertEqual(reply, {})
        stop = lambda: self.hook.handle(self.event(hookEventName="Stop", reason="end_turn", lastAssistantMessage="확인"))  # noqa: E731
        first = stop()
        self.assertEqual(first.get("decision"), "block")
        self.assertIn("[세션톡 상주]", first["reason"])
        self.assertIn("st_hook.py watch " + SID, first["reason"])
        self.assertIn("«붙임» 한 단어만", first["reason"])
        self.assertIn("모니터 도구를 호출해", first["reason"])
        self.assertIn("«세션톡 감시 시작됨» 줄이 보인 뒤에만", first["reason"])       # (0.2.8) 도구를 부르지 않고 «붙임» 만 답하지 않게
        self.assertNotIn(code, first["reason"])
        again = [stop() for _ in range(3)]
        self.assertEqual([r.get("decision") for r in again], ["block", "block", None])   # 연달아 3번까지만
        self.assertTrue(again[0]["reason"].startswith("[세션톡 상주] 아직 안 붙음 — 플러그인이 방금 확인했습니다: 감시 명령의 «살아 있음» 기록이 없습니다"))
        self.assertIn("파일·프로세스를 찾아보지 마세요", again[0]["reason"])        # (0.2.8 · PM 실측 2분 51초) 무엇이 없는지 정확히
        self.assertIn("st_hook.py watch " + SID, again[0]["reason"])
        self.assertIn("(2/3번째 알림)", again[0]["reason"])
        self.assertIn("(3/3번째 알림)", again[1]["reason"])
        sess = self.hook.S.Session("grok", SID)
        self.hook.S.write_json(os.path.join(sess.dir, self.hook.WATCH_FILE), {"pid": os.getpid(), "ts": __import__("time").time()})
        self.assertEqual(stop(), {})                                     # 감시가 살아 있으면 지시 없음
        self.assertEqual(sess.state().get("gw_watch_tries"), 0)
        # 이미 연결된 세션에 다시 보낸 연결 줄은 막는다
        again_code = self.hub.issue_code()
        r = self.hook.handle(self.event(hookEventName="UserPromptSubmit", prompt="/sessiontalk " + again_code))
        self.assertEqual(r.get("decision"), "block")

    def test_on_after_off_passes_and_reorders_monitor(self):
        """(0.2.8 · PM 실측 12-24) /sessiontalk off → on: on 을 막으면 턴이 없어 Stop 이 돌지 않아 감시가 다시 붙지 않았다 →
        on 도 모델로 보내고(막지 않음) 그 턴의 Stop 이 모니터 지시를 넣는다 · off 는 그대로 막는다 · 연결 안 된 세션의 on 은 막는다."""
        self.connect_fresh()
        sess = self.hook.S.Session("grok", SID)
        self.hook.S.write_json(os.path.join(sess.dir, self.hook.WATCH_FILE), {"pid": os.getpid(), "ts": __import__("time").time()})
        stop = lambda: self.hook.handle(self.event(hookEventName="Stop", reason="end_turn", lastAssistantMessage="확인"))  # noqa: E731
        self.assertEqual(stop(), {})                                     # 감시가 살아 있음
        off = self.hook.handle(self.event(hookEventName="UserPromptSubmit", prompt="/sessiontalk off"))
        self.assertEqual(off.get("decision"), "block")
        self.assertIn("껐습니다", off["reason"])
        self.assertEqual(stop(), {})                                     # 끈 동안은 지시 없음
        self.hook.S.write_json(os.path.join(sess.dir, self.hook.WATCH_FILE), {})   # off 로 감시가 끝남(실측 «Task completed»)
        on = self.hook.handle(self.event(hookEventName="UserPromptSubmit", prompt="/sessiontalk on"))
        self.assertEqual(on, {})                                         # 막지 않는다 — 턴이 생긴다
        r = stop()
        self.assertEqual(r.get("decision"), "block")
        self.assertIn("[세션톡 상주]", r["reason"])
        self.assertIn("켰습니다", r["reason"])                             # 머리 = on 결과 줄
        self.assertIn("st_hook.py watch " + SID, r["reason"])
        self.hook.handle(self.event(hookEventName="UserPromptSubmit", prompt="/sessiontalk leave"))
        again = self.hook.handle(self.event(hookEventName="UserPromptSubmit", prompt="/sessiontalk on"))
        self.assertEqual(again.get("decision"), "block")                 # 연결이 없으면 on 은 막는다(턴 없음)

    def test_no_second_order_while_new_watch_is_starting(self):
        """PM 실측(0.2.7): 모델이 모니터를 붙이고 곧바로 턴을 끝내면 감시가 첫 «살아 있음» 을 적기 전에 Stop 이 돌아 지시가 한 번 더 들어갔다
        («붙임» 두 번) → 지시 직후의 Stop 은 감시가 뜰 때까지 잠깐 기다린 뒤 판정한다."""
        import threading, time
        self.connect_fresh()
        first = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn", lastAssistantMessage="확인"))
        self.assertEqual(first.get("decision"), "block")
        sess = self.hook.S.Session("grok", SID)
        beat = lambda: self.hook.S.write_json(os.path.join(sess.dir, self.hook.WATCH_FILE), {"pid": os.getpid(), "ts": time.time()})  # noqa: E731
        threading.Timer(1.0, beat).start()                               # 감시가 1초 뒤에야 «살아 있음» 을 적는다
        t0 = time.time()
        second = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn", lastAssistantMessage="붙임"))
        self.assertEqual(second, {})                                     # 두 번째 지시 없음
        self.assertLess(time.time() - t0, self.hook.WATCH_WAIT_S + 1.5)

    def test_watch_process_prints_one_line_per_new_message_and_keeps_running(self):
        import subprocess, time
        self.connect_fresh()
        self.hook.handle(self.event(hookEventName="Stop", reason="end_turn", lastAssistantMessage="확인"))   # 연결 턴이 끝남(모니터 지시)
        env = dict(os.environ)
        p = subprocess.Popen([sys.executable, str(HOOK_PATH), "watch", SID], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait(5)))
        sess = self.hook.S.Session("grok", SID)
        deadline = time.time() + 15
        while time.time() < deadline and not self.hook.watch_alive(sess):
            time.sleep(0.2)
        self.assertTrue(self.hook.watch_alive(sess))                     # «살아 있음» 을 적는다 → Stop 이 다시 지시하지 않는다
        self.assertEqual(self.readline(p).strip(), self.hook.WATCH_START)  # (0.2.8) 뜨자마자 시작 줄 한 번 — 모델의 «붙임» 근거
        self.hub.push(self.tag, "쉬는 창 첫 글")
        self.assertEqual(self.readline(p).strip(), self.hook.WATCH_LINE)
        self.assertIsNone(p.poll())                                      # 출력한 뒤에도 끝나지 않는다(24시간+)
        # 깨어난 턴의 Stop 이 글을 넣는다(감시는 넣지 않는다)
        r = self.hook.handle(self.event(hookEventName="Stop", reason="end_turn", lastAssistantMessage="확인"))
        self.assertEqual(r.get("decision"), "block")
        self.assertIn("쉬는 창 첫 글", r["reason"])
        # 모델이 그 글에 답하고 턴이 끝남 → 답이 세션톡에 올라간다
        self.hook.handle(self.event(hookEventName="UserPromptSubmit", prompt=self.hook.STOP_FEEDBACK_PREFIX + r["reason"]))
        self.hook.handle(self.event(hookEventName="Stop", reason="end_turn", lastAssistantMessage="첫 글에 대한 답", stopHookActive=True))
        self.assertEqual([a["text"] for a in self.hub.answers(self.tag)], ["첫 글에 대한 답"])
        self.hub.push(self.tag, "두 번째 글")
        self.assertEqual(self.readline(p).strip(), self.hook.WATCH_LINE)   # 새 글마다 한 줄
        self.assertIsNone(p.poll())
        # 같은 세션에 감시가 하나 더 뜨면 조용히 끝난다(감시는 하나)
        q = subprocess.run([sys.executable, str(HOOK_PATH), "watch", SID], capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual((q.returncode, q.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
