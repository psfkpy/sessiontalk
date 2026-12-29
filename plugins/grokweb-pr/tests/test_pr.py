"""grok.com/build PR 구독판 — 기존 grokweb 시험 전부 + PR 구독(깨우기 중계) 시험. 원 설명: grok.com/build(Cursor식 클라우드 훅) 어댑터 — 2026-12-13 회장님 계정 탐침으로 본 실제 훅 입력 모양 그대로 시험한다.
설치(install.sh) → /sessiontalk 연결 → 사용자 턴 → 턴 끝 후속 글 주입 → 후속 실행 표지로 수신 확인 → 답 업로드."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(PKG, "tests"))
from _util import HubCase  # noqa: E402

WEB = os.path.join(PKG, "grokweb_pr")
CONV = "bc-6f4e48a6-dd51-48a8-ac34-3bdbdfe8c648"


class CursorHookTest(HubCase):
    def setUp(self):
        super().setUp()
        import stplugin as _S
        _S.save_config(wake_url="")          # 기본은 중계 없음(실제 중계로 나가지 않게) — PR 시험만 가짜 중계를 켠다
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh")], cwd=self.repo, capture_output=True, text=True,
                           env=self.env(SESSIONTALK_SRC=WEB), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def ev(self, name, **kw):
        base = {"conversation_id": CONV, "session_id": CONV, "hook_event_name": name, "model": "cursor-grok-4.5-high",
                "cursor_version": "1.0.0", "workspace_roots": [self.repo], "user_email": None, "transcript_path": None}
        base.update(kw)
        p = subprocess.run([sys.executable, ".cursor/sessiontalk/st_cursor.py", name], input=json.dumps(base),
                           capture_output=True, text=True, cwd=self.repo, env=self.env(), timeout=30)
        self.outputs += [p.stdout, p.stderr]
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout or "{}")

    def connect_web(self):
        code = self.hub.issue_code("acc_test")
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk " + code, generation_id="g0")
        self.assertIs(out.get("continue"), False)
        self.assertIn("연결", out.get("user_message", ""))
        self.assertNotIn(code, json.dumps(out, ensure_ascii=False))
        return self.hub.tag_of("grok", CONV, "acc_test")

    def test_installed_copy_reads_bundled_wake_url(self):
        """〔실측 2026-12-14 회귀〕 설치본(.cursor/sessiontalk/)은 config.json 에 wake_url 이 없으면 꾸러미 defaults.json 의 주소를 써야 한다
        (종전: load_config 가 base_url 만 옮겨 no_wake → PR 요청 0건). config 에 빈 값이 있으면 끈 것으로 존중한다."""
        prog = ("import json,os,sys;sys.path.insert(0,'.cursor/sessiontalk');import stplugin as S;"
                "p=S.config_path();c=json.load(open(p)) if os.path.exists(p) else {};c.pop('wake_url',None);json.dump(c,open(p,'w'));"
                "import st_cursor as C;a=C._wake_url();S.save_config(wake_url='');b=C._wake_url();print(json.dumps([a,b]))")
        p = subprocess.run([sys.executable, "-c", prog], capture_output=True, text=True, cwd=self.repo, env=self.env(), timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        a, b = json.loads(p.stdout.strip().splitlines()[-1])
        bundled = json.load(open(os.path.join(WEB, "defaults.json")))["wake_url"].rstrip("/")
        self.assertEqual(a, bundled)
        self.assertTrue(a.startswith("https://"))
        self.assertEqual(b, "")

    def test_install_merges_and_excludes(self):
        hooks = json.load(open(os.path.join(self.repo, ".cursor", "hooks.json")))
        self.assertEqual(sorted(hooks["hooks"]), ["afterAgentResponse", "beforeSubmitPrompt", "stop"])
        ex = open(os.path.join(self.repo, ".git", "info", "exclude")).read().split()
        self.assertIn(".cursor/sessiontalk/", ex)
        # 다시 설치해도 줄이 겹치지 않고, 기존 다른 훅은 남는다
        hooks["hooks"]["stop"].insert(0, {"command": "echo other"})
        with open(os.path.join(self.repo, ".cursor", "hooks.json"), "w") as f:
            json.dump(hooks, f)
        subprocess.run(["sh", os.path.join(WEB, "install.sh")], cwd=self.repo, capture_output=True,
                       env=self.env(SESSIONTALK_SRC=WEB), timeout=30, check=True)
        again = json.load(open(os.path.join(self.repo, ".cursor", "hooks.json")))
        self.assertEqual([x["command"] for x in again["hooks"]["stop"]],
                         ["echo other", "python3 .cursor/sessiontalk/st_cursor.py stop"])

    def _install_with_code(self, code):
        repo2 = os.path.join(self.tmp, "repo_code")
        os.makedirs(os.path.join(repo2, ".git"), exist_ok=True)
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh"), code], cwd=repo2, capture_output=True, text=True,
                           env=self.env(SESSIONTALK_SRC=WEB), timeout=30)
        self.outputs += [r.stdout, r.stderr]
        return r

    def test_one_line_connect_via_next_prompt(self):
        code = self.hub.issue_code("acc_test")
        r = self._install_with_code(code)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("저절로", r.stdout)
        self.assertNotIn(code, r.stdout + r.stderr)
        pend = os.path.join(self.home, "pending_connect.json")
        self.assertEqual(oct(os.stat(pend).st_mode & 0o777), "0o600")
        out = self.ev("beforeSubmitPrompt", prompt="세션톡 연결 확인", generation_id="g1")
        self.assertIs(out.get("continue"), True)
        self.assertIn("연결", out.get("user_message", ""))
        self.assertNotIn(code, json.dumps(out, ensure_ascii=False))
        self.assertFalse(os.path.exists(pend))
        self.assertTrue(self.hub.tag_of("grok", CONV, "acc_test"))

    def test_one_line_connect_via_stop_announces(self):
        code = self.hub.issue_code("acc_test")
        self.assertEqual(self._install_with_code(code).returncode, 0)
        out = self.ev("stop", status="completed", loop_count=0, generation_id="run-t")
        self.assertIn("[세션톡 연결 상태]", out.get("followup_message", ""))
        self.assertNotIn(code, json.dumps(out, ensure_ascii=False))
        self.assertTrue(self.hub.tag_of("grok", CONV, "acc_test"))

    def test_one_line_bad_or_stale_code(self):
        r = self._install_with_code("hello")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.home, "pending_connect.json")))
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "pending_connect.json"), "w") as f:
            json.dump({"code": self.hub.issue_code("acc_test"), "ts": 1.0}, f)     # 오래된 보관 코드
        self.assertEqual(self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g"), {"continue": True})
        self.assertFalse(os.path.exists(os.path.join(self.home, "pending_connect.json")))

    def test_keep_mode_does_not_exclude(self):
        repo2 = os.path.join(self.tmp, "repo2")
        os.makedirs(os.path.join(repo2, ".git"))
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh")], cwd=repo2, capture_output=True, text=True,
                           env=self.env(SESSIONTALK_SRC=WEB, SESSIONTALK_KEEP="1"), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("저장소 방식", r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(repo2, ".cursor", "sessiontalk", "st_cursor.py")))
        self.assertFalse(os.path.exists(os.path.join(repo2, ".git", "info", "exclude")))

    def test_roundtrip_followup_marker(self):
        tag = self.connect_web()
        self.hub.push(tag, "대한민국 수도는?")
        self.assertEqual(self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1"), {"continue": True})
        self.ev("afterAgentResponse", text="안녕하세요", generation_id="a1")
        out = self.ev("stop", status="completed", loop_count=0, generation_id="run-1")
        inj = out.get("followup_message", "")
        self.assertIn("대한민국 수도는?", inj)
        self.assertFalse(self.hub.answers(tag))                       # 사용자 턴의 답은 올리지 않는다
        self.ev("afterAgentResponse", text="서울", generation_id="a2")
        self.ev("stop", status="completed", loop_count=1,
                generation_id="stop-hook-followup:%s:run-1:55c7477c62990cbe:1:run" % CONV)
        self.assertTrue(self.hub.acks(tag, "delivered"))
        answers = self.hub.answers(tag)
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0]["text"], "서울")

    def test_answer_arrives_after_stop(self):
        """〔실측 2026-12-13〕 답 직후 훅이 턴 끝 훅보다 늦게 와도 답이 올라가야 한다(종전 판은 확인만 되고 답 0건)."""
        tag = self.connect_web()
        self.hub.push(tag, "한국 수도는?")
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.assertIn("followup_message", self.ev("stop", status="completed", loop_count=0, generation_id="run-1"))
        # 후속 실행의 턴 끝이 먼저(답 글 없음) — 확인을 미루고, 답은 아직 없다
        out = self.ev("stop", status="completed", loop_count=1,
                      generation_id="stop-hook-followup:%s:run-1:abc:1:run" % CONV)
        self.assertNotIn("followup_message", out)
        self.assertFalse(self.hub.answers(tag))
        # 그 뒤에 답 직후 훅 — 이때 결속·업로드
        self.ev("afterAgentResponse", text="서울", generation_id="a2")
        self.assertTrue(self.hub.acks(tag, "delivered"))
        self.assertEqual([a["text"] for a in self.hub.answers(tag)], ["서울"])

    def test_wrapped_injection_prompt_does_not_steal_binding(self):
        """후속 실행에서 넣은 글이 다른 틀에 감싸인 채 입력 훅으로 다시 와도(사용자 턴으로 오판 금지) 답이 올라가야 한다."""
        tag = self.connect_web()
        self.hub.push(tag, "프랑스 수도는?")
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        inj = self.ev("stop", status="completed", loop_count=0, generation_id="run-1")["followup_message"]
        out = self.ev("beforeSubmitPrompt", prompt="[stop hook followup]\n" + inj + "\n(end)", generation_id="g2")
        self.assertEqual(out, {"continue": True})
        self.ev("afterAgentResponse", text="파리", generation_id="a2")
        self.ev("stop", status="completed", loop_count=1,
                generation_id="stop-hook-followup:%s:run-1:abc:1:run" % CONV)
        self.assertEqual([a["text"] for a in self.hub.answers(tag)], ["파리"])

    def test_binding_forced_by_followup_marker(self):
        """어떤 경로로든 결속 대상이 «사용자» 로 바뀌었어도, 후속 실행 표지로 확인되면 그 글의 답으로 올린다."""
        tag = self.connect_web()
        self.hub.push(tag, "독일 수도는?")
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.ev("stop", status="completed", loop_count=0, generation_id="run-1")
        import stplugin as S2   # 같은 공통 부품(시험 경로) — 결속 대상을 사용자로 바꿔 놓는다
        S2.Session("grok", CONV).update(turn_origin="user")
        self.ev("afterAgentResponse", text="베를린", generation_id="a2")
        self.ev("stop", status="completed", loop_count=1,
                generation_id="stop-hook-followup:%s:run-1:abc:1:run" % CONV)
        self.assertEqual([a["text"] for a in self.hub.answers(tag)], ["베를린"])

    def test_real_length_generation_ids(self):
        """〔실측 2026-12-13〕 실제 generation_id 길이(후속 실행 122자)로 왕복 — 공통 부품의 120자 자름에 걸리지 않아야 한다."""
        tag = self.connect_web()
        self.hub.push(tag, "영국 수도는?")
        run = "run-6223d338-50de-4498-a6df-027e17a6d3f1"
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="266073a1-82d1-4bfb-b581-057d4244f388")
        self.assertIn("followup_message", self.ev("stop", status="completed", loop_count=0, generation_id=run))
        follow = "stop-hook-followup:%s:%s:55c7477c62990cbe:1:run" % (CONV, run)
        self.assertGreater(len(follow), 120)
        self.ev("afterAgentResponse", text="런던", generation_id="ab6a17af-debc-5892-b2a0-ec2d7c11799a")
        self.ev("stop", status="completed", loop_count=1, generation_id=follow)
        self.assertEqual([a["text"] for a in self.hub.answers(tag)], ["런던"])

    def test_other_run_marker_is_not_receipt(self):
        tag = self.connect_web()
        self.hub.push(tag, "질문")
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.assertIn("followup_message", self.ev("stop", status="completed", loop_count=0, generation_id="run-1"))
        self.ev("afterAgentResponse", text="엉뚱한 답", generation_id="a2")
        self.ev("stop", status="completed", loop_count=1,
                generation_id="stop-hook-followup:%s:run-OTHER:x:1:run" % CONV)
        self.assertFalse(self.hub.acks(tag, "delivered"))
        self.assertFalse(self.hub.answers(tag))

    def test_no_inject_at_loop_cap_or_error(self):
        tag = self.connect_web()
        self.hub.push(tag, "질문")
        self.assertNotIn("followup_message", self.ev("stop", status="completed", loop_count=4, generation_id="r"))
        self.assertNotIn("followup_message", self.ev("stop", status="error", loop_count=0, generation_id="r2"))
        self.assertIn("followup_message", self.ev("stop", status="completed", loop_count=0, generation_id="r3"))

    def test_keepalive_passes_prompt_and_asks_timer(self):
        self.connect_web()
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk keepalive on 1", generation_id="g1")
        self.assertIs(out.get("continue"), True)
        self.assertIn("깨어 있기 켬", out.get("user_message", ""))
        fu = self.ev("stop", status="completed", loop_count=0, generation_id="run-k").get("followup_message", "")
        self.assertIn("subscribe_timer", fu)
        self.assertNotIn("followup_message", self.ev("stop", status="completed", loop_count=1, generation_id="run-k2"))
        self.ev("beforeSubmitPrompt", prompt="/sessiontalk keepalive off", generation_id="g2")
        self.assertIn("해제", self.ev("stop", status="completed", loop_count=0, generation_id="run-k3").get("followup_message", ""))

    def test_unconnected_is_silent(self):
        self.assertEqual(self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g"), {"continue": True})
        self.assertEqual(self.ev("stop", status="completed", loop_count=0, generation_id="r"), {})


class PrSubscribeTest(CursorHookTest):
    """연결 뒤 첫 쉬는 턴 끝에 중계에서 PR 을 받아 구독 지시를 넣는다 · leave 때 PR 을 닫는다 · 중계가 실패하면 기존 방식 그대로."""

    def setUp(self):
        super().setUp()
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        calls = self.relay_calls = []
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                calls.append((self.path, sorted(body)))
                ok = owner.relay_ok
                out = {"ok": True, "pr": owner.pr_url, "created": True} if ok else {"ok": False, "code": "github"}
                b = json.dumps(out).encode()
                self.send_response(200 if ok else 502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
        self.relay_ok = True
        self.pr_url = "https://github.com/psfkpy/sessiontalk-wake/pull/9"
        # 본체(가짜)가 받은 등록 본문의 capabilities 를 기록 — 가짜 본체는 wake 를 무시하므로 감싸서 본다
        self.reg_caps = []
        self.reg_fail = False
        real_register = self.hub._register

        def rec_register(tok, body, ok_status):
            self.reg_caps.append(json.loads(json.dumps(body.get("capabilities"))))
            if self.reg_fail and "wake" in (body.get("capabilities") or {}):
                return self.hub._err(503, "busy", "잠시 뒤")
            return real_register(tok, body, ok_status)
        self.hub._register = rec_register
        self.relay = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.relay.serve_forever, daemon=True).start()
        import stplugin as _S
        _S.save_config(wake_url="http://127.0.0.1:%d/st-wake" % self.relay.server_port)

    def tearDown(self):
        self.relay.shutdown()
        self.relay.server_close()
        super().tearDown()

    def test_subscribe_instruction_after_connect(self):
        self.connect_web()
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        out = self.ev("stop", status="completed", loop_count=0, generation_id="run-1")
        fu = out.get("followup_message", "")
        self.assertIn("subscribe_github_pr", fu)
        self.assertIn("https://github.com/psfkpy/sessiontalk-wake/pull/9", fu)
        self.assertEqual(self.relay_calls[0], ("/st-wake/pr", ["tag", "token"]))
        # 한 번만 — 다음 턴 끝에는 다시 넣지 않는다
        self.assertNotIn("subscribe_github_pr", json.dumps(self.ev("stop", status="completed", loop_count=1, generation_id="run-2"), ensure_ascii=False))
        self.assertEqual(len(self.relay_calls), 1)

    def test_pending_message_goes_before_subscribe(self):
        tag = self.connect_web()
        self.hub.push(tag, "스페인 수도는?")
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.assertIn("스페인 수도는?", self.ev("stop", status="completed", loop_count=0, generation_id="run-1")["followup_message"])
        self.ev("afterAgentResponse", text="마드리드", generation_id="a2")
        out = self.ev("stop", status="completed", loop_count=1, generation_id="stop-hook-followup:%s:run-1:x:1:run" % CONV)
        self.assertEqual([a["text"] for a in self.hub.answers(tag)], ["마드리드"])
        self.assertIn("subscribe_github_pr", out.get("followup_message", ""))

    def test_relay_failure_keeps_old_behavior(self):
        self.relay_ok = False
        self.connect_web()
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.assertEqual(self.ev("stop", status="completed", loop_count=0, generation_id="run-1"), {})
        self.assertEqual(len(self.relay_calls), 1)
        self.assertEqual(self.ev("stop", status="completed", loop_count=0, generation_id="run-2"), {})   # 5분 안에는 다시 안 부른다
        self.assertEqual(len(self.relay_calls), 1)

    def test_keepalive_passes_prompt_and_asks_timer(self):
        """(PR 판에서는) 구독 지시가 먼저, 깨어 있기 타이머 지시는 그다음 턴 끝에 — 둘 다 빠지지 않는다."""
        self.connect_web()
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk keepalive on 1", generation_id="g1")
        self.assertIs(out.get("continue"), True)
        first = self.ev("stop", status="completed", loop_count=0, generation_id="run-k").get("followup_message", "")
        second = self.ev("stop", status="completed", loop_count=1, generation_id="run-k2").get("followup_message", "")
        self.assertIn("subscribe_github_pr", first)
        self.assertIn("subscribe_timer", second)

    def test_leave_closes_pr(self):
        self.connect_web()
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.ev("stop", status="completed", loop_count=0, generation_id="run-1")
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk leave", generation_id="g2")
        self.assertIs(out.get("continue"), False)
        self.assertEqual([c[0] for c in self.relay_calls], ["/st-wake/pr", "/st-wake/close"])

    # ── 본체에 깨우기 능력 신고(capabilities.wake) ──
    def wakes(self):
        return [c["wake"] for c in self.reg_caps if isinstance(c, dict) and "wake" in c]

    def test_declares_wake_capability_once(self):
        tag = self.connect_web()
        self.assertEqual(self.wakes(), [])                    # 연결(claim) 때는 wake 를 보내지 않는다(키 없음 = 본체 저장값 유지)
        self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.ev("stop", status="completed", loop_count=0, generation_id="run-1")
        self.assertEqual(self.wakes(), [{"type": "github_pr", "pr": self.pr_url}])
        self.assertEqual(self.reg_caps[-1], {"idle_receive": False, "wake": {"type": "github_pr", "pr": self.pr_url}})
        self.assertEqual(self.hub.tag_of("grok", CONV, "acc_test"), tag)      # 재등록 = 같은 세션
        for i in range(3):                                    # 이후 턴 끝에는 다시 보내지 않는다
            self.ev("stop", status="completed", loop_count=1, generation_id="run-x%d" % i)
        self.assertEqual(len(self.wakes()), 1)
        self.assertEqual(len(self.relay_calls), 1)
        # 새 코드로 다시 연결(claim)해도 wake 키는 보내지 않는다(본체 저장값 유지)
        n = len(self.reg_caps)
        self.ev("beforeSubmitPrompt", prompt="/sessiontalk " + self.hub.issue_code("acc_test"), generation_id="g2")
        self.assertEqual(len(self.reg_caps), n + 1)
        self.assertNotIn("wake", self.reg_caps[-1])

    def test_wake_redeclared_when_pr_changes(self):
        self.connect_web()
        self.ev("stop", status="completed", loop_count=0, generation_id="run-1")
        import stplugin as _S
        sess = _S.Session("grok", CONV)
        new = "https://github.com/psfkpy/sessiontalk-wake/pull/10"
        sess.update(gw_pr_sub=new)                            # 중계가 새 PR 을 준 경우(예: 다시 받음)
        self.ev("stop", status="completed", loop_count=1, generation_id="run-2")
        self.assertEqual([w["pr"] for w in self.wakes()], [self.pr_url, new])

    def test_wake_declare_failure_retries_later(self):
        self.reg_fail = True
        self.connect_web()
        out = self.ev("stop", status="completed", loop_count=0, generation_id="run-1")
        self.assertIn("subscribe_github_pr", out.get("followup_message", ""))   # 신고 실패해도 구독 지시는 나간다
        self.assertEqual(len(self.wakes()), 1)
        self.reg_fail = False
        self.ev("stop", status="completed", loop_count=1, generation_id="run-2")
        self.assertEqual(len(self.wakes()), 1)                # 60초 안에는 다시 안 보낸다
        import stplugin as _S
        _S.Session("grok", CONV).update(gw_wake_try_ts=0)     # 시간이 지났다고 치고
        self.ev("stop", status="completed", loop_count=1, generation_id="run-3")
        self.assertEqual(len(self.wakes()), 2)
        self.ev("stop", status="completed", loop_count=1, generation_id="run-4")
        self.assertEqual(len(self.wakes()), 2)                # 성공 뒤로는 그만


if __name__ == "__main__":
    unittest.main()
