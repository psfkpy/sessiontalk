"""grok.com/build(Cursor식 클라우드 훅) 어댑터 — 2026-12-13 회장님 계정 탐침으로 본 실제 훅 입력 모양 그대로 시험한다.
설치(install.sh) → /sessiontalk 연결 → 사용자 턴 → 턴 끝 후속 글 주입 → 후속 실행 표지로 수신 확인 → 답 업로드."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(PKG, "tests"))
from _util import HubCase  # noqa: E402

WEB = os.path.join(PKG, "grokweb")


def rd(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def wr(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
CONV = "bc-6f4e48a6-dd51-48a8-ac34-3bdbdfe8c648"


class CursorHookTest(HubCase):
    def setUp(self):
        super().setUp()
        # 훅의 스스로 업데이트·설치는 시험에서 공개 저장소가 아니라 이 폴더를 본다(망에 나가지 않는다 · 같은 판이라 바꾸지 않음)
        self._old_src = os.environ.get("SESSIONTALK_SRC")
        os.environ["SESSIONTALK_SRC"] = WEB
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh")], cwd=self.repo, capture_output=True, text=True,
                           env=self.env(SESSIONTALK_SRC=WEB), timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def tearDown(self):
        if self._old_src is None:
            os.environ.pop("SESSIONTALK_SRC", None)
        else:
            os.environ["SESSIONTALK_SRC"] = self._old_src
        super().tearDown()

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
        # 연결되면 입력을 모델로 통과시킨다 — 그 턴 끝 훅이 대기 지시를 넣는다(막으면 턴이 안 돌아 대기로 못 들어간다)
        self.assertIs(out.get("continue"), True)
        self.assertIn("연결", out.get("user_message", ""))
        self.assertIn("대기 모드 켬", out.get("user_message", ""))
        self.assertIn("/sessiontalk wait off", out.get("user_message", ""))
        self.assertNotIn(code, json.dumps(out, ensure_ascii=False))
        self.last_code = code
        return self.hub.tag_of("grok", CONV, "acc_test")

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

    def test_one_line_connect_with_address(self):
        """(0.6.1) 한 줄 연결 `… | sh -s -- <코드> <세션톡 주소>` — 보관 파일에 주소도 두고, 다음 훅이 그 주소로 붙어 저장한다."""
        import stplugin as S
        S.save_config(base_url="https://old-server.invalid/pm/api/v1/st/plugin/v1")
        code = self.hub.issue_code("acc_test")
        repo3 = os.path.join(self.tmp, "repo_addr")
        os.makedirs(os.path.join(repo3, ".git"), exist_ok=True)
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh"), code, self.hub.url], cwd=repo3, capture_output=True, text=True,
                           env=self.env(SESSIONTALK_SRC=WEB), timeout=30)
        self.outputs += [r.stdout, r.stderr]
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.load(open(os.path.join(self.home, "pending_connect.json")))["base_url"], self.hub.url.rstrip("/"))
        out = self.ev("beforeSubmitPrompt", prompt="세션톡 연결 확인", generation_id="g1")
        self.assertIn("연결", out.get("user_message", ""))
        self.assertTrue(self.hub.tag_of("grok", CONV, "acc_test"))
        self.assertEqual(S.load_config()["base_url"], self.hub.url.rstrip("/"))
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh"), self.hub.issue_code("acc_test"), "http://3.38.60.10:8001/x"], cwd=repo3,
                           capture_output=True, text=True, env=self.env(SESSIONTALK_SRC=WEB), timeout=30)
        self.outputs += [r.stdout, r.stderr]
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("https://", r.stdout + r.stderr)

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
        self.assertIn("[세션톡 대기 모드]", self.ev("stop", status="completed", loop_count=0,
                                                 generation_id="run-c").get("followup_message", ""))   # 연결 턴 끝
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk keepalive on 1", generation_id="g1")
        self.assertIs(out.get("continue"), True)
        self.assertIn("깨어 있기 켬", out.get("user_message", ""))
        fu = self.ev("stop", status="completed", loop_count=0, generation_id="run-k").get("followup_message", "")
        self.assertIn("subscribe_timer", fu)
        self.assertNotIn("followup_message", self.ev("stop", status="completed", loop_count=1, generation_id="run-k2"))
        self.ev("beforeSubmitPrompt", prompt="/sessiontalk keepalive off", generation_id="g2")
        self.assertIn("해제", self.ev("stop", status="completed", loop_count=0, generation_id="run-k3").get("followup_message", ""))

    def test_marketplace_plugin_form_roundtrip(self):
        """마켓플레이스 판: .cursor-plugin/plugin.json + hooks/hooks.json(./scripts/st_cursor.sh · 인자 없음 · 훅 이름은 입력의 hook_event_name)."""
        man = json.load(open(os.path.join(WEB, ".cursor-plugin", "plugin.json"), encoding="utf-8"))
        self.assertEqual(man["name"], "sessiontalk")
        self.assertRegex(man["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
        hooks = json.load(open(os.path.join(WEB, man["hooks"]), encoding="utf-8"))["hooks"]
        self.assertEqual(sorted(hooks), ["afterAgentResponse", "beforeSubmitPrompt", "stop"])
        cmds = {h["command"] for v in hooks.values() for h in v}
        self.assertEqual(cmds, {"./scripts/st_cursor.sh"})
        self.assertTrue(os.access(os.path.join(WEB, "scripts", "st_cursor.sh"), os.X_OK))

        def run(name, **kw):
            ev = {"conversation_id": CONV, "session_id": CONV, "hook_event_name": name, "transcript_path": None}
            ev.update(kw)
            p = subprocess.run(["./scripts/st_cursor.sh"], input=json.dumps(ev), capture_output=True, text=True,
                               cwd=WEB, env=self.env(), timeout=30)
            self.outputs += [p.stdout, p.stderr]
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout or "{}")

        code = self.hub.issue_code("acc_test")
        self.assertIs(run("beforeSubmitPrompt", prompt="/sessiontalk " + code).get("continue"), True)
        tag = self.hub.tag_of("grok", CONV, "acc_test")
        self.hub.push(tag, "일본 수도는?")
        run("beforeSubmitPrompt", prompt="안녕")
        self.assertIn("일본 수도는?", run("stop", status="completed", loop_count=0, generation_id="run-9")["followup_message"])
        run("afterAgentResponse", text="도쿄")
        run("stop", status="completed", loop_count=1, generation_id="stop-hook-followup:%s:run-9:z:1:run" % CONV)
        self.assertEqual([a["text"] for a in self.hub.answers(tag)], ["도쿄"])

    # ── 세션톡 대기 모드(wait · reply) ──
    def run_cli(self, *args, stdin="", timeout=60):
        p = subprocess.run([sys.executable, ".cursor/sessiontalk/st_cursor.py"] + list(args), input=stdin,
                           capture_output=True, text=True, cwd=self.repo, env=self.env(), timeout=timeout)
        self.outputs += [p.stdout, p.stderr]
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, "")
        return p.stdout

    def bg_cli(self, *args):
        p = subprocess.Popen([sys.executable, ".cursor/sessiontalk/st_cursor.py"] + list(args), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, cwd=self.repo, env=self.env())
        self.procs.append(p)
        return p

    def reply_id(self, out):
        import re
        m = re.search(r"답 번호 (d[0-9a-f]{12})", out)
        self.assertTrue(m, out)
        return m.group(1)

    def test_wait_magic_prompt_followup_and_off(self):
        tag = self.connect_web()
        out = self.ev("beforeSubmitPrompt", prompt="세션톡 대기 모드", generation_id="g1")
        self.assertIs(out.get("continue"), True)                      # 입력은 모델로 간다(글을 바꿔 쓸 수 없다)
        self.assertIn("대기 모드 켬", out.get("user_message", ""))
        self.hub.push(tag, "받은 글은 후속으로 넣지 말 것")
        fu = self.ev("stop", status="completed", loop_count=0, generation_id="run-w").get("followup_message", "")
        for s in ("[세션톡 대기 모드]", "subscribe_timer", '"sessiontalk-wait"', "delaySeconds 60",
                  "python3 .cursor/sessiontalk/st_cursor.py wait", "세션톡 대기 모드(/sessiontalk wait) — 셸에서",
                  "/sessiontalk wait off"):
            self.assertIn(s, fu)
        self.assertNotIn("받은 글은 후속으로", fu)
        # 한 번만 — 다음 턴 끝에는 대기 지시가 아니라 보통 전달(받은 글 주입)
        nxt = self.ev("stop", status="completed", loop_count=1, generation_id="run-w2").get("followup_message", "")
        self.assertNotIn("[세션톡 대기 모드]", nxt)
        # 슬래시 형태도 같다 · 끄기
        self.assertIs(self.ev("beforeSubmitPrompt", prompt="/sessiontalk wait", generation_id="g2").get("continue"), True)
        out = self.ev("beforeSubmitPrompt", prompt="세션톡 대기 끝", generation_id="g3")
        self.assertIs(out.get("continue"), True)
        off = self.ev("stop", status="completed", loop_count=0, generation_id="run-o").get("followup_message", "")
        self.assertIn("해제", off)
        self.assertIn("sessiontalk-wait", off)
        self.assertIn("꺼져 있습니다", self.run_cli("wait", "--max-min", "0.05"))

    def test_connect_line_with_address_enters_wait_mode_and_status(self):
        """(0.6.2) 저장소 방식의 매번 줄 «/sessiontalk <코드> <주소>» — 입력 훅이 그 주소로 연결하고 대기 모드에 들어간다(전에는 두 낱말이면
        연결만 되고 대기 모드가 켜지지 않았다) · status 는 «{}» 대신 판·서버·연결·대기 모드·자동 답 계수를 찍는다."""
        import stplugin as S
        S.save_config(base_url="https://old-server.invalid/pm/api/v1/st/plugin/v1")
        self.assertIn("연결: 없음", self.run_cli("status"))
        code = self.hub.issue_code("acc_test")
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk %s %s" % (code, self.hub.url), generation_id="g0")
        self.assertIs(out.get("continue"), True, out)
        self.assertIn("대기 모드 켬", out.get("user_message", ""))
        self.assertTrue(self.hub.tag_of("grok", CONV, "acc_test"))
        self.assertEqual(S.load_config()["base_url"], self.hub.url.rstrip("/"))
        st = self.run_cli("status")
        self.assertTrue(st.startswith("세션톡 도구 판 0.6.5\n연결할 서버: 127.0.0.1:"), st)
        self.assertIn("연결: 됨", st)
        self.assertIn("대기 모드: 켬 · 타이머 이름 sessiontalk-wait", st)
        self.assertIn("자동 답: 상한 없음(공통 부품 0.5.4)", st)
        self.assertNotIn(code, st + json.dumps(out, ensure_ascii=False))

    def test_connect_enters_wait_mode(self):
        """/sessiontalk <코드> 한 번으로 연결 + 대기 모드 — 그 턴 끝 훅이 연결 상태와 대기 지시(타이머 포함)를 후속 글로 넣는다."""
        tag = self.connect_web()
        self.assertTrue(tag)
        self.hub.push(tag, "받은 글은 대기 명령이 받는다")
        self.ev("afterAgentResponse", text="알 수 없는 명령입니다", generation_id="a0")
        fu = self.ev("stop", status="completed", loop_count=0, generation_id="run-c").get("followup_message", "")
        for s in ("[세션톡 연결 상태]", "세션톡 연결됨", "1회용 연결 코드", "되풀이하지 마세요", "[세션톡 대기 모드]",
                  "subscribe_timer", '"sessiontalk-wait"', "python3 .cursor/sessiontalk/st_cursor.py wait"):
            self.assertIn(s, fu)
        self.assertNotIn(self.last_code, fu)
        self.assertNotIn("받은 글은 대기 명령이", fu)                 # 같은 글을 두 길로 넣지 않는다
        self.assertFalse(self.hub.answers(tag))                       # 연결 턴의 답은 올리지 않는다
        # 한 번만
        nxt = self.ev("stop", status="completed", loop_count=1, generation_id="run-c2").get("followup_message", "")
        self.assertNotIn("[세션톡 연결 상태]", nxt)
        # 대기 명령이 그 글을 받는다
        self.assertIn("받은 글은 대기 명령이 받는다", self.run_cli("wait", "--max-min", "0.2"))

    def test_connect_then_other_prompt_cancels_pending_wait(self):
        """연결 턴이 끝나기 전에 사용자가 다른 글을 쓰면 대기 지시는 거두고(연결 안내도 같이) 보통 전달로 돈다 · /sessiontalk wait 로 다시 켠다."""
        tag = self.connect_web()
        self.hub.push(tag, "질문")
        self.ev("beforeSubmitPrompt", prompt="다른 일", generation_id="g1")
        fu = self.ev("stop", status="completed", loop_count=0, generation_id="run-1").get("followup_message", "")
        self.assertIn("질문", fu)
        self.assertNotIn("[세션톡 대기 모드]", fu)
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk wait", generation_id="g2")
        self.assertIs(out.get("continue"), True)
        self.assertIn("/sessiontalk wait off", out.get("user_message", ""))
        fu = self.ev("stop", status="completed", loop_count=0, generation_id="run-2").get("followup_message", "")
        self.assertIn("[세션톡 대기 모드]", fu)
        self.assertNotIn("[세션톡 연결 상태]", fu)

    def test_connect_failure_blocks_and_no_wait(self):
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk stc_doesnotexist0000", generation_id="g0")
        self.assertIs(out.get("continue"), False)
        self.assertNotIn("stc_doesnotexist0000", json.dumps(out, ensure_ascii=False))
        self.assertEqual(self.ev("stop", status="completed", loop_count=0, generation_id="r"), {})

    def test_slash_wait_off_and_on(self):
        self.connect_web()
        self.ev("stop", status="completed", loop_count=0, generation_id="run-c")
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk wait off", generation_id="g1")
        self.assertIs(out.get("continue"), True)
        self.assertIn("대기 모드 끔", out.get("user_message", ""))
        self.assertIn("/sessiontalk wait", out.get("user_message", ""))
        off = self.ev("stop", status="completed", loop_count=0, generation_id="run-o").get("followup_message", "")
        self.assertIn("[세션톡 대기 끝]", off)
        self.assertIn("sessiontalk-wait", off)
        w = self.run_cli("wait", "--max-min", "0.05")
        self.assertIn("/sessiontalk wait off", w)
        self.assertIn("/sessiontalk wait 입니다", w)
        self.ev("beforeSubmitPrompt", prompt="/sessiontalk wait on", generation_id="g2")
        on = self.ev("stop", status="completed", loop_count=0, generation_id="run-on").get("followup_message", "")
        self.assertIn("[세션톡 대기 모드]", on)
        # 옛 말도 그대로
        self.ev("beforeSubmitPrompt", prompt="세션톡 대기 끝", generation_id="g3")
        self.assertIn("[세션톡 대기 끝]", self.ev("stop", status="completed", loop_count=0,
                                                 generation_id="run-o2").get("followup_message", ""))

    def test_status_and_leave_still_blocked(self):
        self.connect_web()
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk status", generation_id="g1")
        self.assertIs(out.get("continue"), False)
        out = self.ev("beforeSubmitPrompt", prompt="/sessiontalk leave", generation_id="g2")
        self.assertIs(out.get("continue"), False)
        self.assertIn("연결돼 있지 않아", self.run_cli("wait", "--max-min", "0.02"))

    def test_wait_then_reply_posts_once(self):
        tag = self.connect_web()
        self.ev("beforeSubmitPrompt", prompt="세션톡 대기 모드", generation_id="g1")
        p = self.bg_cli("wait", "--max-min", "1")
        import time as _t
        _t.sleep(0.6)
        self.assertIsNone(p.poll())                                  # 글이 없으면 막고 있다
        msg = self.hub.push(tag, "대한민국 수도는?")
        code, out, err = self.finish(p, timeout=30)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("대한민국 수도는?", out)
        self.assertIn("python3 .cursor/sessiontalk/st_cursor.py reply ", out)
        rid = self.reply_id(out)
        self.assertFalse(self.hub.answers(tag))
        # 같은 글은 답하기 전까지 같은 답 번호로 다시 찍힌다(두 번째 wait · 멱등)
        self.assertEqual(self.reply_id(self.run_cli("wait", "--max-min", "0.2")), rid)
        answer = "서울입니다.\n그는 \"수도\"라고 했고, 'it's' $HOME `x` 도 그대로."
        r = self.run_cli("reply", rid, stdin=answer + "\n")
        self.assertTrue(r.startswith("보냄"), r)
        answers = self.hub.answers(tag)
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0]["text"], answer)
        self.assertEqual(answers[0]["reply_to"], msg["id"])
        self.assertTrue(self.hub.acks(tag, "delivered"))
        self.assertIn("이미 보냈습니다", self.run_cli("reply", rid, stdin="또"))
        # 긴 턴이 끝날 때(답 직후 훅 + 턴 끝 훅) 같은 답을 또 올리지 않는다
        self.ev("afterAgentResponse", text="서울이라고 답했습니다", generation_id="a9")
        self.ev("stop", status="completed", loop_count=0, generation_id="run-end")
        self.assertEqual(len(self.hub.answers(tag)), 1)

    def test_wait_timeout_and_not_connected(self):
        self.assertIn("연결돼 있지 않아", self.run_cli("wait", "--max-min", "0.02"))
        self.assertIn("연결돼 있지 않아", self.run_cli("reply", "d0123456789ab", stdin="답"))
        self.assertIn("사용법", self.run_cli("wait", "--max-min", "500"))
        self.assertIn("사용법", self.run_cli("reply", "bad", stdin="답"))
        self.connect_web()
        out = self.run_cli("wait", "--max-min", "0.02")
        self.assertEqual(out.strip(), "대기 시간 끝 — 같은 명령을 다시 실행해 계속 기다리세요")
        self.assertIn("비었습니다", self.run_cli("reply", "d0123456789ab", stdin="  \n"))
        self.assertIn("찾지 못했습니다", self.run_cli("reply", "d0123456789ab", stdin="답"))

    def test_wait_stops_on_user_prompt_and_newer_wait(self):
        self.connect_web()
        p1 = self.bg_cli("wait", "--max-min", "1")
        import time as _t
        _t.sleep(0.6)
        p2 = self.bg_cli("wait", "--max-min", "1")                   # 나중 대기가 이어받는다
        code, out1, _ = self.finish(p1, timeout=20)
        self.assertIn("이어받았습니다", out1)
        _t.sleep(0.3)
        self.ev("beforeSubmitPrompt", prompt="다른 일 해줘", generation_id="gx")
        code, out2, _ = self.finish(p2, timeout=20)
        self.assertIn("새 글을 입력했습니다", out2)

    def test_one_line_connect_then_wait_intent(self):
        """한 줄 연결 직후 타이머 프롬프트로 wait 가 먼저 돌면(입력 훅 없이) — 턴을 끝내라고 하고, 턴 끝 훅이 연결과 대기 지시를 함께 넣는다."""
        code = self.hub.issue_code("acc_test")
        self.assertEqual(self._install_with_code(code).returncode, 0)
        self.assertIn("마무리하는 중", self.run_cli("wait", "--max-min", "0.05"))
        fu = self.ev("stop", status="completed", loop_count=0, generation_id="run-c").get("followup_message", "")
        self.assertIn("[세션톡 연결 상태]", fu)
        self.assertIn("[세션톡 대기 모드]", fu)
        self.assertNotIn(code, fu)
        self.assertTrue(self.hub.tag_of("grok", CONV, "acc_test"))

    def test_one_line_connect_via_timer_prompt(self):
        """한 줄 연결 뒤 타이머 프롬프트(«세션톡 대기 모드 — …») 가 입력 훅을 거치면 — 그 자리에서 연결하고 대기 모드를 켠다."""
        code = self.hub.issue_code("acc_test")
        self.assertEqual(self._install_with_code(code).returncode, 0)
        tp = "세션톡 대기 모드 — 셸에서 python3 .cursor/sessiontalk/st_cursor.py wait 를 실행하고 그 출력의 안내를 따르세요"
        out = self.ev("beforeSubmitPrompt", prompt=tp, generation_id="g1")
        self.assertIs(out.get("continue"), True)
        self.assertIn("대기 모드 켬", out.get("user_message", ""))
        self.assertNotIn(code, json.dumps(out, ensure_ascii=False))
        self.assertTrue(self.hub.tag_of("grok", CONV, "acc_test"))
        self.assertEqual(self.run_cli("wait", "--max-min", "0.02").strip(),
                         "대기 시간 끝 — 같은 명령을 다시 실행해 계속 기다리세요")
        # 모델이 이미 wait 를 돌렸으므로 턴 끝에 대기 지시를 또 넣지 않는다
        self.assertNotIn("followup_message", self.ev("stop", status="completed", loop_count=0, generation_id="run-t"))

    # ── 스스로 업데이트(연결 성공 때 · 6시간에 한 번 · 검사 통과분만 · 상한 안에서) ──
    def make_src(self, name, version="9.9.0", mutate=None):
        src = os.path.join(self.tmp, name)
        shutil.copytree(WEB, src)
        p = os.path.join(src, "scripts", "st_cursor.py")
        body = rd(p)
        self.assertIn('TOOL_VERSION = "0.6.5"', body)
        body = body.replace('TOOL_VERSION = "0.6.5"', 'TOOL_VERSION = "%s"' % version) + "\n# NEW-BUILD-MARK\n"
        with open(p, "w", encoding="utf-8") as f:
            f.write(body)
        if mutate:
            mutate(src)
        return src

    def installed(self, name="st_cursor.py"):
        return rd(os.path.join(self.repo, ".cursor", "sessiontalk", name))

    def ev_src(self, src, name, **kw):
        old = os.environ["SESSIONTALK_SRC"]
        os.environ["SESSIONTALK_SRC"] = src
        try:
            return self.ev(name, **kw)
        finally:
            os.environ["SESSIONTALK_SRC"] = old

    def update_cli(self, src, *args, timeout=60):
        p = subprocess.run([sys.executable, ".cursor/sessiontalk/st_cursor.py", "update"] + list(args), capture_output=True,
                           text=True, cwd=self.repo, env=self.env(SESSIONTALK_SRC=src), timeout=timeout)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return p.stdout

    def test_self_update_on_connect_applies_newer(self):
        src = self.make_src("newer")
        # 연결 성공 → 간격 무시하고 확인 → 새 판을 받아 바꿔 놓는다
        stamp = os.path.join(self.home, "grokweb_update.json")
        with open(stamp, "w") as f:
            json.dump({"ts": time.time()}, f)                       # 방금 확인한 것처럼 — 그래도 연결 성공 때는 확인한다
        code = self.hub.issue_code("acc_test")
        out = self.ev_src(src, "beforeSubmitPrompt", prompt="/sessiontalk " + code, generation_id="g0")
        self.assertIs(out.get("continue"), True)                    # 훅 출력은 그대로
        self.assertIn('TOOL_VERSION = "9.9.0"', self.installed())
        self.assertIn("NEW-BUILD-MARK", self.installed())
        self.assertIn('TOOL_VERSION = "0.6.5"', rd(os.path.join(self.home, "grokweb_backup", "st_cursor.py")))
        self.assertEqual([n for n in os.listdir(os.path.join(self.repo, ".cursor", "sessiontalk")) if n.endswith(".st-new")], [])
        # 바뀐 설치로 훅이 계속 돈다
        self.assertEqual(self.ev("afterAgentResponse", text="답"), {})
        self.assertIn("최신", self.update_cli(src, "--force"))

    def test_self_update_throttled_on_plain_prompt(self):
        src = self.make_src("newer2")
        stamp = os.path.join(self.home, "grokweb_update.json")
        with open(stamp, "w") as f:
            json.dump({"ts": time.time()}, f)
        self.ev_src(src, "beforeSubmitPrompt", prompt="안녕", generation_id="g1")
        self.assertIn('TOOL_VERSION = "0.6.5"', self.installed())    # 6시간 안 — 확인하지 않는다
        with open(stamp, "w") as f:
            json.dump({"ts": time.time() - 7 * 3600}, f)
        self.ev_src(src, "beforeSubmitPrompt", prompt="안녕", generation_id="g2")
        self.assertIn('TOOL_VERSION = "9.9.0"', self.installed())    # 간격이 지나면 보통 입력에서도 확인
        self.assertIn("최근에 확인", self.update_cli(src))

    def test_self_update_same_version_no_change(self):
        before = self.installed()
        self.assertIn("최신", self.update_cli(WEB, "--force"))
        self.assertEqual(self.installed(), before)
        self.assertFalse(os.path.exists(os.path.join(self.home, "grokweb_backup")))

    def test_self_update_rejects_broken_and_keeps_old(self):
        def syntax(src):
            with open(os.path.join(src, "scripts", "stplugin.py"), "w") as f:
                f.write("def broken(:\n")

        def empty(src):
            wr(os.path.join(src, "defaults.json"), "")

        def badjson(src):
            with open(os.path.join(src, "repo-hooks.json"), "w") as f:
                f.write("{not json")
        before = {n: self.installed(n) for n in ("st_cursor.py", "stplugin.py", "defaults.json", "repo-hooks.json")}
        for i, mut in enumerate((syntax, empty, badjson)):
            out = self.update_cli(self.make_src("bad%d" % i, mutate=mut), "--force")
            self.assertIn("검사에 실패", out)
            for n, body in before.items():
                self.assertEqual(self.installed(n), body, n)
        # 판 표시 파일만 망가진 경우도(compile 실패) 바꾸지 않는다
        def bad_main(src):
            with open(os.path.join(src, "scripts", "st_cursor.py"), "a") as f:
                f.write("\nif (:\n")
        self.assertIn("검사에 실패", self.update_cli(self.make_src("bad_main", mutate=bad_main), "--force"))
        self.assertEqual(self.installed(), before["st_cursor.py"])
        # 고장 난 설치가 아니다 — 훅이 그대로 돈다
        self.assertEqual(self.ev("afterAgentResponse", text="답"), {})

    def test_self_update_time_bounded_and_silent(self):
        import socket
        import threading
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        held = []

        def accept():                                   # 받기만 하고 답하지 않는 서버(망이 멈춘 경우)
            while True:
                try:
                    c, _a = srv.accept()
                except OSError:
                    return
                held.append(c)
        threading.Thread(target=accept, daemon=True).start()
        try:
            url = "http://127.0.0.1:%d/x" % srv.getsockname()[1]
            before = self.installed()
            t0 = time.time()
            out = self.update_cli(url, "--force")
            self.assertLess(time.time() - t0, 8)        # 상한 3초 + 파이썬 기동
            self.assertIn("확인하지 못했습니다", out)
            t0 = time.time()
            code = self.hub.issue_code("acc_test")
            res = self.ev_src(url, "beforeSubmitPrompt", prompt="/sessiontalk " + code, generation_id="g0")
            self.assertIs(res.get("continue"), True)    # 업데이트 실패는 연결·훅 출력에 영향 없음
            self.assertLess(time.time() - t0, 15)
            self.assertEqual(self.installed(), before)
        finally:
            srv.close()
            for c in held:
                c.close()

    def test_self_update_off_switch_and_not_installed_dir(self):
        src = self.make_src("newer3")
        p = subprocess.run([sys.executable, ".cursor/sessiontalk/st_cursor.py", "update", "--force"], capture_output=True,
                           text=True, cwd=self.repo, env=self.env(SESSIONTALK_SRC=src, SESSIONTALK_AUTO_UPDATE="0"), timeout=30)
        self.assertIn("꺼져 있거나", p.stdout)
        self.assertIn('TOOL_VERSION = "0.6.5"', self.installed())
        # 개발 저장소의 원본(설치 위치가 아님)은 절대 바꾸지 않는다
        p = subprocess.run([sys.executable, os.path.join(WEB, "scripts", "st_cursor.py"), "update", "--force"],
                           capture_output=True, text=True, cwd=self.repo, env=self.env(SESSIONTALK_SRC=src), timeout=30)
        self.assertIn("꺼져 있거나", p.stdout)

    def test_install_validates_and_keeps_old(self):
        before = self.installed("stplugin.py")
        bad = self.make_src("bad_inst", mutate=lambda src: wr(os.path.join(src, "scripts", "stplugin.py"), ""))
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh")], cwd=self.repo, capture_output=True, text=True,
                           env=self.env(SESSIONTALK_SRC=bad), timeout=30)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("있던 설치는 그대로", r.stdout + r.stderr)
        self.assertEqual(self.installed("stplugin.py"), before)

    def test_install_real_git_tracked_hooks_stays_clean(self):
        repo = os.path.join(self.tmp, "gitrepo")
        os.makedirs(os.path.join(repo, ".cursor"))
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        mine = {"version": 1, "hooks": {"stop": [{"command": "echo mine"}]}}
        with open(os.path.join(repo, ".cursor", "hooks.json"), "w") as f:
            json.dump(mine, f)
        subprocess.run(g + ["init", "-q"], cwd=repo, check=True)
        subprocess.run(g + ["add", "-A"], cwd=repo, check=True)
        subprocess.run(g + ["commit", "-q", "-m", "i"], cwd=repo, check=True)
        for _ in range(2):
            r = subprocess.run(["sh", os.path.join(WEB, "install.sh")], cwd=repo, capture_output=True, text=True,
                               env=self.env(SESSIONTALK_SRC=WEB), timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            st = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=repo, capture_output=True,
                                text=True).stdout
            self.assertEqual(st, "")
        hooks = json.loads(rd(os.path.join(repo, ".cursor", "hooks.json")))
        self.assertEqual([x["command"] for x in hooks["hooks"]["stop"]],
                         ["echo mine", "python3 .cursor/sessiontalk/st_cursor.py stop"])

    def test_unconnected_is_silent(self):
        self.assertEqual(self.ev("beforeSubmitPrompt", prompt="안녕", generation_id="g"), {"continue": True})
        self.assertEqual(self.ev("stop", status="completed", loop_count=0, generation_id="r"), {})


if __name__ == "__main__":
    unittest.main()
