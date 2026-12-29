"""ChatGPT 웹 Codex 연결 도구(st_codexweb.py) — 훅 없이 에이전트가 부르는 CLI.
설치(install.sh) → connect <코드> → wait → reply(한 번·결속) → 시간 끝 · 연결 안 됨 · 연속 상한 · 상태 폴더 git 제외."""
import calendar
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(PKG, "tests"))
from _util import HubCase  # noqa: E402
import stplugin as S  # noqa: E402

WEB = os.path.join(PKG, "codexweb")
TOOL = ".sessiontalk/st_codexweb.py"
CHECKLIST = '점검 — 각 단계 직후 채팅에 그대로 한 줄씩 붙이세요: [x] 연결됨: «ST-OK connect» 줄 · [x] 예약 생성·켜짐: «ST-OK keepalive …» 줄 · [x] 자가점검: selftest 의 «✅ …» 또는 «❌ E-… » 줄 · [x] wait 실행·출력 끝까지 읽음: «ST-OK wait alive …» 줄. ST-OK 줄이 없는 단계가 있거나 «ST-MISSING» 이 찍히면 «미완료 — ②단계 다시» 처럼 쓰고 그 단계를 다시 실행하세요. selftest 가 «❌» 면 그 줄을 사용자에게 그대로 보여 주고 그 줄의 «다음:» 을 하세요. 출력을 끝까지 읽기 전에 턴을 끝내지 마세요.'


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class CodexWebTest(HubCase):
    def setUp(self):
        super().setUp()
        # 새 판 확인(status)·설치는 시험에서 공개 저장소가 아니라 이 폴더를 본다(망에 나가지 않는다)
        self._old_src = os.environ.get("SESSIONTALK_SRC")
        os.environ["SESSIONTALK_SRC"] = WEB
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        r = self.install(self.repo)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def tearDown(self):
        if self._old_src is None:
            os.environ.pop("SESSIONTALK_SRC", None)
        else:
            os.environ["SESSIONTALK_SRC"] = self._old_src
        super().tearDown()

    def install(self, repo, *args, **env):
        r = subprocess.run(["sh", os.path.join(WEB, "install.sh")] + list(args), cwd=repo, capture_output=True,
                           text=True, env=self.env(**dict({"SESSIONTALK_SRC": WEB}, **env)), timeout=60)
        self.outputs += [r.stdout, r.stderr]
        return r

    def run_cli(self, *args, stdin="", env=None, timeout=60, rc=0):
        p = subprocess.run([sys.executable, TOOL] + list(args), input=stdin, capture_output=True, text=True,
                           cwd=self.repo, env=env or self.env(), timeout=timeout)
        self.outputs += [p.stdout, p.stderr]
        self.assertEqual(p.returncode, rc, p.stderr + p.stdout)
        self.assertEqual(p.stderr, "")
        return p.stdout

    def bg_cli(self, *args):
        p = subprocess.Popen([sys.executable, TOOL] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, text=True, cwd=self.repo, env=self.env())
        self.procs.append(p)
        return p

    def key(self, home=None):
        return json.loads(read(os.path.join(home or self.home, "codexweb.json")))["key"]

    def connect_web(self):
        code = self.hub.issue_code("acc_test")
        out = self.run_cli("connect", code)
        self.assertIn("세션톡 연결됨", out)
        self.assertIn("python3 .sessiontalk/st_codexweb.py wait", out)
        self.assertIn("/sessiontalk wait off", out)                 # 사용자 안내는 /sessiontalk 한 벌
        self.assertNotIn("«세션톡", out)
        self.assertNotIn(code, out)
        self.code = code
        return self.hub.tag_of("codex", self.key(), "acc_test")

    def reply_id(self, out):
        m = re.search(r"답 번호 (d[0-9a-f]{12})", out)
        self.assertTrue(m, out)
        return m.group(1)

    def assert_timeout_only(self, out):
        """글 없이 시간이 끝난 wait 의 출력 = 시작 줄 + 시간 끝 줄(둘 다 «앞에서 끝까지» 지시를 단다 · 0.7.5) + 기계 점검 표식(0.7.11)."""
        marks = [ln for ln in out.strip().splitlines() if ln.startswith("ST-")]
        self.assertTrue(marks and marks[0].startswith("ST-OK wait alive (대기 시작 "), out)
        self.assertTrue(all(m.startswith(("ST-OK wait alive", "ST-MISSING keepalive")) for m in marks), out)
        lines = [ln for ln in out.strip().splitlines() if not ln.startswith("ST-")]
        self.assertEqual(len(lines), 2, out)
        self.assertTrue(lines[0].startswith("세션톡 대기 중(최대 "), out)
        self.assertTrue(lines[1].startswith("대기 시간 끝 — 같은 명령을 다시 실행해 계속 기다리세요 — "), out)
        for ln in lines:
            self.assertIn("백그라운드로 돌리지 말고", ln)
        self.assertNotIn("===== 세션톡 글", out)

    def assert_no_secrets(self):
        blob = "\n".join(self.outputs)
        for t in self.hub.live_tokens():
            self.assertNotIn(t, blob)
        self.assertNotRegex(blob, r"stp_[A-Za-z0-9_\-]{4,}")
        self.assertNotRegex(blob, r"stc_[A-Za-z0-9_\-]{4,}")

    # ── 설치 ──
    def test_install_files_agents_and_exclude_idempotent(self):
        sd = os.path.join(self.repo, ".sessiontalk")
        for n in ("st_codexweb.py", "stplugin.py", "defaults.json", "AGENTS.section.md", ".gitignore"):
            self.assertTrue(os.path.isfile(os.path.join(sd, n)), n)
        with open(os.path.join(PKG, "common", "stplugin.py"), "rb") as a, open(os.path.join(sd, "stplugin.py"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        agents = read(os.path.join(self.repo, "AGENTS.md"))
        for cmd in ("/sessiontalk <코드>", "/sessiontalk wait", "/sessiontalk off"):   # Claude·Grok 과 같은 표준 명령
            self.assertIn(cmd, agents)
        self.assertIn("not a password or secret token", agents)   # 웹 Codex 가 연결 코드 인자 전달을 비밀 노출로 오인해 거부한 실사고(12-14)
        self.assertEqual(agents.count("<!-- sessiontalk:start -->"), 1)
        ex = read(os.path.join(self.repo, ".git", "info", "exclude")).split()
        self.assertEqual(ex.count(".sessiontalk/"), 1)
        self.assertIn("/AGENTS.md", ex)     # 새로 만든 AGENTS.md 는 이 작업 커밋에 섞이지 않게(맨 위 것만)
        # 기존 AGENTS.md 가 있는 저장소: 내용은 남고 구역만 더해지며, 다시 설치해도 겹치지 않는다
        repo2 = os.path.join(self.tmp, "repo2")
        os.makedirs(os.path.join(repo2, ".git"))
        with open(os.path.join(repo2, "AGENTS.md"), "w", encoding="utf-8") as f:
            f.write("# 내 규칙\n- 테스트 먼저\n")
        for _ in range(2):
            r = self.install(repo2)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("세션톡 설치 완료", r.stdout)
        agents2 = read(os.path.join(repo2, "AGENTS.md"))
        self.assertTrue(agents2.startswith("# 내 규칙\n- 테스트 먼저\n"))
        self.assertEqual(agents2.count("<!-- sessiontalk:start -->"), 1)
        self.assertEqual(agents2.count("<!-- sessiontalk:end -->"), 1)
        ex2 = read(os.path.join(repo2, ".git", "info", "exclude")).split()
        self.assertEqual(ex2, [".sessiontalk/"])        # 원래 있던 AGENTS.md 는 제외하지 않는다

    def test_install_keep_mode_and_one_line_connect(self):
        repo3 = os.path.join(self.tmp, "repo3")
        os.makedirs(os.path.join(repo3, ".git"))
        code = self.hub.issue_code("acc_test")
        r = self.install(repo3, code, SESSIONTALK_KEEP="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("저장소 방식", r.stdout)
        self.assertIn("세션톡 연결됨", r.stdout)
        self.assertNotIn(code, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(repo3, ".git", "info", "exclude")))
        self.assert_no_secrets()

    def test_install_saves_base_url_for_later_shells(self):
        """(0.7.4) 설치 스크립트의 SESSIONTALK_BASE_URL 은 그 셸에서만 산다 — 설치기가 config.json 에 저장해 뒤의 셸에서도 그 서버로 간다."""
        repo4 = os.path.join(self.tmp, "repo4")
        os.makedirs(os.path.join(repo4, ".git"))
        state = os.path.join(repo4, ".sessiontalk", "state")
        env = {"SESSIONTALK_HOME": state, "SESSIONTALK_BASE_URL": self.hub.url}
        r = self.install(repo4, **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("연결할 세션톡: 127.0.0.1:", r.stdout)
        cfg = json.loads(read(os.path.join(state, "config.json")))
        self.assertEqual(cfg["base_url"], self.hub.url.rstrip("/"))
        self.assertEqual(os.stat(os.path.join(state, "config.json")).st_mode & 0o777, 0o600)
        # 다른 셸(환경변수 없음)에서 연결해도 저장한 서버로 간다
        code = self.hub.issue_code("acc_test")
        e = self.env(SESSIONTALK_HOME=state)
        p = subprocess.run([sys.executable, os.path.join(repo4, ".sessiontalk", "st_codexweb.py"), "connect", code], capture_output=True,
                           text=True, cwd=repo4, env=e, timeout=60)
        self.outputs += [p.stdout, p.stderr]
        self.assertIn("세션톡 연결됨", p.stdout)
        # 다시 설치해도 install_id 등 다른 칸은 그대로
        iid = json.loads(read(os.path.join(state, "config.json"))).get("install_id")
        self.assertEqual(self.install(repo4, **env).returncode, 0)
        self.assertEqual(json.loads(read(os.path.join(state, "config.json"))).get("install_id"), iid)
        # 잘못된 주소는 거절(설치 중단 · 이유)
        r = self.install(repo4, SESSIONTALK_HOME=state, SESSIONTALK_BASE_URL="http://3.38.60.10:8001/x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SESSIONTALK_BASE_URL 은 https://", r.stdout + r.stderr)
        self.assert_no_secrets()

    def test_install_args_code_url_stay(self):
        """(0.7.5) install.sh <코드> [<주소>] [--stay] — 코드만 · 코드+주소 · +stay(인자·환경변수) · 연결 실패면 stay 단계 없음."""
        def fresh(name):
            repo = os.path.join(self.tmp, name)
            os.makedirs(os.path.join(repo, ".git"))
            return repo, {"SESSIONTALK_HOME": os.path.join(repo, ".sessiontalk", "state")}
        stay_line = ("[세션톡 상주 — 사용자가 이미 요청했습니다 · 확인을 묻지 마세요] 지금 바로 «실제로 실행»: ② 위 인자 그대로 mcp__codex_apps__automations_create 를 "
                     "한 번 호출하세요(이 채팅에 «sessiontalk keepalive» 예약이 이미 있으면 automations_update 로 is_enabled true) "
                     "→ 돌려받은 예약 id 로 `python3 .sessiontalk/st_codexweb.py keepalive-ok <예약 id>` 실행(«ST-OK keepalive» 줄) "
                     "③ `python3 .sessiontalk/st_codexweb.py selftest` 실행(자가점검 — 결과 줄을 사용자에게 그대로 보고) "
                     "④ `python3 .sessiontalk/st_codexweb.py wait` 를 실행하고 그 출력의 안내를 따르세요(그 명령이 끝나면 출력대로 같은 명령을 다시 실행 · «ST-OK wait alive» 줄). "
                     "사용자는 /sessiontalk wait · keepalive 를 따로 칠 필요가 없습니다. " + CHECKLIST + " 이 명령은 앞에서 실행해 끝날 때까지 기다리고 "
                     "출력을 끝까지 읽으세요 — 백그라운드로 돌리지 말고, 출력을 읽기 전에 턴을 끝내지 마세요(명령 도구가 먼저 돌아와 실행 중인 "
                     "세션을 주면 그 세션의 출력을 끝까지 읽어 오세요). 글이 나오면 reply 로 답한 뒤 곧바로 wait 를 다시 실행하세요.")
        # 코드만(주소는 상태 폴더의 설정 — 시험 서버) · stay 없음 = 연결 + 지시형 다음 할 일만
        repo, env = fresh("a1")
        S2 = env["SESSIONTALK_HOME"]
        os.makedirs(S2)
        with open(os.path.join(S2, "config.json"), "w") as f:
            json.dump({"base_url": self.hub.url}, f)
        r = self.install(repo, self.hub.issue_code("acc_stay1"), **env)
        self.assertIn("세션톡 연결됨", r.stdout)
        self.assertIn("사용자가 이미 24시간 상주를 요청했습니다", r.stdout)
        self.assertNotIn("automations_create 를 한 번 부르세요", r.stdout)                    # keepalive 인자는 --stay 일 때만
        self.assertNotIn(stay_line, r.stdout)
        # 코드 + 주소 + --stay = 연결 → 예약 인자 → 상주 다음 할 일
        repo, env = fresh("a2")
        r = self.install(repo, self.hub.issue_code("acc_stay2"), self.hub.url, "--stay", **env)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertLess(out.index("세션톡 연결됨"), out.index("세션톡 깨어 있기 예약"))
        self.assertLess(out.index('"thread_mode": "existing_chat"'), out.index(stay_line))
        self.assertTrue(out.rstrip().endswith(stay_line), out[-300:])
        # --stay 를 앞에 둬도 · 환경변수로도
        repo, env = fresh("a3")
        r = self.install(repo, "--stay", self.hub.issue_code("acc_stay3"), self.hub.url, **env)
        self.assertTrue(r.stdout.rstrip().endswith(stay_line), r.stdout[-600:] + r.stderr[-300:])
        repo, env = fresh("a4")
        r = self.install(repo, self.hub.issue_code("acc_stay4"), self.hub.url, SESSIONTALK_STAY="1", **env)
        self.assertTrue(r.stdout.rstrip().endswith(stay_line), r.stdout[-600:] + r.stderr[-300:])
        # 연결이 실패하면 상주 단계로 가지 않는다
        repo, env = fresh("a5")
        r = self.install(repo, "stc_" + "q" * 24, self.hub.url, "--stay", **env)
        self.assertIn("없는 연결 코드", r.stdout)
        self.assertNotIn("세션톡 깨어 있기 예약", r.stdout)
        self.assertNotIn(stay_line, r.stdout)
        self.assert_no_secrets()

    def test_connect_says_do_not_ask_about_keepalive(self):
        """(0.7.4) 연결 성공 출력은 지시형 — «사용자가 이미 상주를 요청했다 · 묻지 말고 예약 + 대기» (회장님 12-22 «왜 물어봐?»)."""
        out = self.run_cli("connect", self.hub.issue_code("acc_test"))
        self.assertIn("사용자가 이미 24시간 상주를 요청했습니다 — 확인을 묻지 말고 지금 바로 «실제로 실행»: "
                      "② `python3 .sessiontalk/st_codexweb.py keepalive` 가 찍는 인자로 automations_create(이 채팅에 «sessiontalk keepalive» 예약이 "
                      "이미 있으면 automations_update 로 켜기) → 돌려받은 예약 id 로 `python3 .sessiontalk/st_codexweb.py keepalive-ok <예약 id>` 실행 "
                      "③ `python3 .sessiontalk/st_codexweb.py selftest` 실행(자가점검 — 결과 줄을 사용자에게 그대로 보고) "
                      "④ `python3 .sessiontalk/st_codexweb.py wait` 를 실행하고 그 출력의 안내를 따르세요. " + CHECKLIST, out)
        self.assertIn("\nST-OK connect\n", out)                                   # (0.7.11) 표식 ① — 성공했을 때만
        self.assertNotIn("다음: ①", out)
        self.assertIn("Do not ask the user whether to set up the keepalive automation or wait mode", read(os.path.join(WEB, "AGENTS.md")))

    def test_connect_line_with_address(self):
        """(0.7.4) connect <코드> <세션톡 주소> — 그 주소로 붙고 상태 폴더 config.json 에 저장(설치 스크립트 없이도)."""
        S.save_config(base_url="https://old-server.invalid/pm/api/v1/st/plugin/v1")
        code = self.hub.issue_code("acc_test")
        out = self.run_cli("connect", code, self.hub.url)
        self.assertIn("세션톡 연결됨", out)
        self.assertNotIn(code, out)
        self.assertEqual(S.load_config()["base_url"], self.hub.url.rstrip("/"))
        out = self.run_cli("connect", "stc_" + "z" * 24, "http://3.38.60.10:8001/x")
        self.assertIn("세션톡 주소는 https://", out)

    def test_code_invalid_says_which_server(self):
        """(0.7.4) code_invalid — 다른 서버에 연결을 시도했을 수 있으니 어느 서버로 갔는지 알려 준다."""
        out = self.run_cli("connect", "stc_" + "x" * 24)
        self.assertIn("연결을 시도한 세션톡: 127.0.0.1:", out)
        self.assertIn("연결 줄(/sessiontalk <코드> <주소>)", out)

    # ── 설정 스크립트 방식(진짜 git 저장소 · 몇 번 돌려도 git 상태가 깨끗) ──
    def git(self, repo, *args):
        r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"] + list(args),
                           cwd=repo, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def git_repo(self, name, agents=None):
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo)
        self.git(repo, "init", "-q")
        with open(os.path.join(repo, "README.md"), "w", encoding="utf-8") as f:
            f.write("# 사용자 저장소\n")
        if agents is not None:
            with open(os.path.join(repo, "AGENTS.md"), "w", encoding="utf-8") as f:
                f.write(agents)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "init")
        return repo

    def test_setup_script_untracked_agents_git_clean(self):
        repo = self.git_repo("g_new")
        for _ in range(3):                                  # 새 작업·캐시 재개마다 다시 돈다 — 멱등
            r = self.install(repo)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("세션톡 설치 완료(0.7.12)", r.stdout)
            self.assertEqual(self.git(repo, "status", "--porcelain", "--untracked-files=all"), "")
        agents = read(os.path.join(repo, "AGENTS.md"))
        self.assertEqual(agents.count("<!-- sessiontalk:start -->"), 1)
        self.assertEqual(self.git(repo, "ls-files", "AGENTS.md"), "")              # 추적되지 않음
        ex = read(os.path.join(repo, ".git", "info", "exclude")).split()
        self.assertEqual((ex.count(".sessiontalk/"), ex.count("/AGENTS.md")), (1, 1))
        # 하위 폴더에서 돌려도 저장소 맨 위에 깐다
        sub = os.path.join(repo, "src")
        os.makedirs(sub)
        r = self.install(sub)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(sub, ".sessiontalk")))
        self.assertFalse(os.path.exists(os.path.join(sub, "AGENTS.md")))
        self.assertEqual(self.git(repo, "status", "--porcelain", "--untracked-files=all"), "")

    def test_setup_script_tracked_agents_skip_worktree(self):
        mine = "# 내 규칙\n- 테스트 먼저\n"
        repo = self.git_repo("g_tracked", agents=mine)
        for _ in range(3):
            r = self.install(repo)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertEqual(self.git(repo, "status", "--porcelain", "--untracked-files=all"), "")
        agents = read(os.path.join(repo, "AGENTS.md"))
        self.assertTrue(agents.startswith(mine))                                   # 사용자 내용은 그대로, 구역만 덧붙음
        self.assertEqual(agents.count("<!-- sessiontalk:start -->"), 1)
        self.assertIn("/sessiontalk <코드>", agents)
        self.assertTrue(self.git(repo, "ls-files", "-v", "AGENTS.md").startswith("S "))   # skip-worktree
        self.assertEqual(self.git(repo, "diff", "--name-only"), "")
        self.git(repo, "add", "-A")                                               # 에이전트가 다 올려도 섞이지 않는다
        self.assertEqual(self.git(repo, "diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git(repo, "show", "HEAD:AGENTS.md"), mine)
        ex = read(os.path.join(repo, ".git", "info", "exclude")).split()
        self.assertNotIn("/AGENTS.md", ex)

    def test_setup_script_rejects_broken_download(self):
        bad = os.path.join(self.tmp, "badsrc")
        shutil.copytree(WEB, bad)
        before = read(os.path.join(self.repo, TOOL))
        with open(os.path.join(bad, "scripts", "stplugin.py"), "w", encoding="utf-8") as f:
            f.write("def broken(:\n")
        r = self.install(self.repo, SESSIONTALK_SRC=bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("깨져 있습니다", r.stdout + r.stderr)
        with open(os.path.join(bad, "scripts", "stplugin.py"), "w", encoding="utf-8") as f:
            f.write("")
        r = self.install(self.repo, SESSIONTALK_SRC=bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("비었습니다", r.stdout + r.stderr)
        self.assertEqual(read(os.path.join(self.repo, TOOL)), before)              # 있던 설치는 그대로
        with open(os.path.join(PKG, "common", "stplugin.py"), "rb") as a, \
                open(os.path.join(self.repo, ".sessiontalk", "stplugin.py"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual([n for n in os.listdir(os.path.join(self.repo, ".sessiontalk")) if n.startswith(".new.")], [])

    def test_status_prints_version_and_newer_notice(self):
        self.assertEqual(self.run_cli("version").strip(), "0.7.12")
        out = self.run_cli("status")
        self.assertIn("세션톡 도구 판 0.7.12", out)
        self.assertNotIn("새 판", out)                                           # 같은 판이면 말하지 않는다
        newer = os.path.join(self.tmp, "newer")
        shutil.copytree(WEB, newer)
        p = os.path.join(newer, "scripts", "st_codexweb.py")
        with open(p, encoding="utf-8") as f:
            body = f.read().replace('TOOL_VERSION = "0.7.12"', 'TOOL_VERSION = "0.10.0"')
        with open(p, "w", encoding="utf-8") as f:
            f.write(body)
        out = self.run_cli("status", env=self.env(SESSIONTALK_SRC=newer))
        self.assertIn("새 판 0.10.0", out)                                       # 0.10 > 0.6 (숫자 비교)
        # 확인할 수 없으면(망 막힘) 조용히 넘어가고, 막지 않는다
        t0 = time.time()
        out = self.run_cli("status", env=self.env(SESSIONTALK_SRC="http://127.0.0.1:9/x"))
        self.assertIn("세션톡 도구 판 0.7.12", out)
        self.assertLess(time.time() - t0, 10)

    # ── 연결 ──
    def test_connect_consumes_code_and_hides_token(self):
        tag = self.connect_web()
        self.assertTrue(tag)
        self.assertTrue(self.key().startswith("cw-"))
        self.assertTrue(self.hub.codes[self.code]["used"])          # 1회용 코드가 본체에서 소모됨
        self.assertIn("세션톡: 연결됨", self.run_cli("status"))
        self.assertIn("형식이 아닙니다", self.run_cli("connect", "hello"))
        self.assert_no_secrets()

    def test_default_state_dir_is_local_and_ignored(self):
        env = self.env(SESSIONTALK_BASE_URL=self.hub.url)
        env.pop("SESSIONTALK_HOME")
        code = self.hub.issue_code("acc_test")
        out = self.run_cli("connect", code, env=env)
        self.assertIn("세션톡 연결됨", out)
        state = os.path.join(self.repo, ".sessiontalk", "state")
        self.assertEqual(read(os.path.join(state, ".gitignore")), "*\n")
        self.assertTrue(os.path.isfile(os.path.join(state, "auth.json")))
        self.assertTrue(self.hub.tag_of("codex", self.key(state), "acc_test"))
        self.assertFalse(os.path.exists(os.path.join(self.home, "codexweb.json")))
        self.assert_no_secrets()

    # ── 대기 · 답 ──
    def test_wait_then_reply_posts_once_bound(self):
        tag = self.connect_web()
        p = self.bg_cli("wait", "--max-min", "1")
        time.sleep(0.6)
        self.assertIsNone(p.poll())                                  # 글이 없으면 막고 있다
        msg = self.hub.push(tag, "대한민국 수도는?")
        code, out, err = self.finish(p, timeout=30)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("===== 세션톡 글 (답 번호 ", out)
        self.assertIn("대한민국 수도는?", out)
        self.assertIn("python3 .sessiontalk/st_codexweb.py reply ", out)
        rid = self.reply_id(out)
        self.assertFalse(self.hub.answers(tag))
        self.assertEqual(self.reply_id(self.run_cli("wait", "--max-min", "0.2")), rid)   # 답 전에는 같은 번호(멱등)
        answer = "서울입니다.\n그는 \"수도\"라고 했고, 'it's' $HOME `x` 도 그대로."
        r = self.run_cli("reply", rid, stdin=answer + "\n")
        self.assertTrue(r.startswith("보냄"), r)
        answers = self.hub.answers(tag)
        self.assertEqual(len(answers), 1)
        self.assertEqual(answers[0]["text"], answer)
        self.assertEqual(answers[0]["reply_to"], msg["id"])
        self.assertTrue(self.hub.acks(tag, "delivered"))
        self.assertIn("이미 보냈습니다", self.run_cli("reply", rid, stdin="또"))
        self.assertEqual(len(self.hub.answers(tag)), 1)
        self.assert_timeout_only(self.run_cli("wait", "--max-min", "0.02"))
        self.assert_no_secrets()

    # ── 0.7.6 · 과제 23 «기계적 보장»: 찍은 글의 임대(10분) → 다시 냄 → 상한이면 본체에 실패 ──
    def _age_open(self, sec=601):
        """지금 열린(찍었지만 답 없는) 글의 찍은 시각을 sec 만큼 과거로 — 예약 턴 한 바퀴(10분)가 지난 것과 같다."""
        sess = S.Session("codex", self.key())
        def work(st):
            d = st["deliveries"][st["open_delivery"]]
            d["offered_at"] -= sec
        sess.update(work)

    def _hub_state(self, tag, mid):
        with self.hub.cv:
            return next(r for r in self.hub.msgs[tag] if r["msg"]["id"] == mid)["state"]

    def test_lease_expired_reoffer_then_single_reply(self):
        """찍은 뒤 reply 없음 → 10분 임대 끝 → 다음 wait --auto 가 같은 글을 새 회차(새 답 번호)로 다시 꺼냄 → reply → 답은 한 번만."""
        tag = self.connect_web()
        msg = self.hub.push(tag, "한국의 수도는?")
        rid1 = self.reply_id(self.run_cli("wait", "--max-min", "0.3"))
        again = self.run_cli("wait", "--auto", "--max-min", "0.3")          # 임대 안: 같은 번호로 다시
        self.assertEqual(self.reply_id(again), rid1)
        self._age_open()
        out = self.run_cli("wait", "--auto", "--max-min", "0.3")            # 임대 끝: 새 회차
        self.assertIn("[앞에서 답하지 않은 글을 다시 꺼냅니다", out)
        self.assertIn("한국의 수도는?", out)
        rid2 = self.reply_id(out)
        self.assertNotEqual(rid2, rid1)
        self.assertTrue(self.run_cli("reply", rid2, stdin="서울").startswith("보냄"))
        self.assertIn("이미 끝났습니다", self.run_cli("reply", rid1, stdin="서울(옛 번호)"))   # 옛 번호로 또 답해도 올라가지 않는다
        self.assertEqual([(a["text"], a["reply_to"]) for a in self.hub.answers(tag)], [("서울", msg["id"])])
        self.assertFalse(self.hub.acks(tag, "failed"))
        self.assertEqual(self._hub_state(tag, msg["id"]), "confirmed")
        self.assert_no_secrets()

    def test_reoffer_cap_reports_failed_to_server(self):
        """끝내 답이 없으면: 회차 3(offer_max)마다 본체에 ack failed(unconfirmed) → 본체가 다시 줌 → 실패 3회(본체 상한)면 본체 failed
        (화면 «답하지 못함») · 플러그인은 그 글을 치우고 더 꺼내지 않는다."""
        tag = self.connect_web()
        msg = self.hub.push(tag, "끝내 답하지 않을 글")
        ids = [self.reply_id(self.run_cli("wait", "--max-min", "0.3"))]
        for _ in range(6):                                                   # 10분씩 6바퀴
            self._age_open()
            out = self.run_cli("wait", "--auto", "--max-min", "0.1")
            if "===== 세션톡 글" not in out:
                break
            self.assertIn("끝내 답하지 않을 글", out)
            ids.append(self.reply_id(out))
        self.assertEqual(len(set(ids)), len(ids))                            # 회차마다 새 번호
        self.assertEqual(len(self.hub.acks(tag, "failed")), 3)
        self.assertEqual(self._hub_state(tag, msg["id"]), "failed")
        self.assertNotIn("===== 세션톡 글", self.run_cli("wait", "--auto", "--max-min", "0.05"))
        self.assertIn("이미 끝났습니다", self.run_cli("reply", ids[-1], stdin="너무 늦은 답"))
        self.assertFalse(self.hub.answers(tag))
        self.assert_no_secrets()

    # ── 0.7.5 · 과제 23: 답하지 않은 글은 예약 턴이 먼저 다시 꺼낸다 · wait 는 앞에서 끝까지 ──
    def test_unanswered_message_redelivered_by_scheduled_turn(self):
        """12-22 실측 재현: wait 가 글을 찍었는데 reply 없이 턴이 끊김(출력을 거두지 않음) → 다음 예약 턴(wait --auto)이
        «살아 있는 대기» 기록이 있어도 이어받아 같은 답 번호로 그 글을 다시 꺼낸다 → 본체 임대가 끝난 뒤의 reply 도 한 번 올라간다."""
        tag = self.connect_web()
        msg = self.hub.push(tag, "문서화해서 보고해")
        first = self.run_cli("wait", "--max-min", "0.3")
        rid = self.reply_id(first)
        self.assertIn("문서화해서 보고해", first)
        self.assertIn("앞에서 실행해 끝날 때까지 기다려 출력을 읽으세요(백그라운드 금지)", first)   # 블록의 2) 줄
        self.assertNotIn("다시 꺼냅니다", first)
        # 턴이 끊김: reply 없음. 앞 턴이 남긴 대기 프로세스가 아직 «살아 있음» 으로 보이는 최악의 경우를 만든다.
        ghost = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "st_codexweb"])
        self.procs.append(ghost)
        owner = os.path.join(self.home, "sessions", "codex", self.key(), "cliwait.json")
        with open(owner, "w", encoding="utf-8") as f:
            json.dump({"nonce": "ghost", "pid": ghost.pid, "ts": time.time()}, f)
        # 본체 임대(holding 30분)도 지나간 뒤의 예약 턴
        self.hub.advance(3600)
        again = self.run_cli("wait", "--auto", "--max-min", "0.3")
        self.assertNotIn("대기 살아 있음", again)
        self.assertIn("[앞에서 답하지 않은 글을 다시 꺼냅니다", again)
        self.assertIn("문서화해서 보고해", again)
        self.assertEqual(self.reply_id(again), rid)                    # 같은 답 번호 — 두 번 답하지 않는다
        self.assertFalse(self.hub.answers(tag))
        r = self.run_cli("reply", rid, stdin="보고서입니다")
        self.assertTrue(r.startswith("보냄"), r)
        self.assertIn("백그라운드로 돌리지 말고", r)
        answers = self.hub.answers(tag)
        self.assertEqual([(a["text"], a["reply_to"]) for a in answers], [("보고서입니다", msg["id"])])
        self.assertTrue(self.hub.acks(tag, "delivered"))
        # 답한 뒤의 예약 턴: 다시 꺼낼 글이 없으므로 살아 있는 대기를 존중한다
        with open(owner, "w", encoding="utf-8") as f:
            json.dump({"nonce": "ghost", "pid": ghost.pid, "ts": time.time()}, f)
        self.assertIn("대기 살아 있음", self.run_cli("wait", "--auto", "--max-min", "0.3"))
        self.assert_no_secrets()

    # ── 0.7.11 · 12-28 회장님 설계 «체크리스트 강제형»: 각 단계가 실제로 성공했을 때만 ST-OK 한 줄 ──
    def test_st_ok_marks_only_on_success(self):
        bad = self.run_cli("connect", "stc_" + "q" * 24)
        self.assertNotIn("ST-OK", bad)                                         # 연결 실패 = 표식 없음
        self.assertNotIn("ST-OK", self.run_cli("keepalive-ok", "abc"))         # 연결 전 = 표식 없음
        tag = self.connect_web()
        self.assertIn("ST-OK connect", "\n".join(self.outputs))
        self.assertIn("keepalive-ok <예약 id>", self.run_cli("keepalive"))     # 예약 인자 뒤에 확인 명령
        first = self.run_cli("wait", "--max-min", "0.02")                      # ② 전에 wait → 표식 ③ + 빠진 단계 알림(대기는 함)
        self.assertIn("ST-OK wait alive (대기 시작 ", first)
        self.assertIn("ST-MISSING keepalive — 미완료: ② 예약 단계가 확인되지 않았습니다", first)
        self.assertIn("«미완료 — ②단계 다시»", first)
        self.assertIn("대기 시간 끝", first)
        self.assertIn("사용법", self.run_cli("keepalive-ok", rc=2))
        self.assertIn("사용법", self.run_cli("keepalive-ok", "id with space", rc=2))
        self.assertEqual(self.run_cli("keepalive-ok", "auto_8f3a2c").strip(), "ST-OK keepalive (예약 id auto_8f3a2c)")
        again = self.run_cli("wait", "--max-min", "0.02")
        self.assertIn("ST-OK wait alive", again)
        self.assertNotIn("ST-MISSING", again)                                  # ② 확인 뒤에는 알림 없음
        self.hub.push(tag, "점검 뒤 글")
        out = self.run_cli("wait", "--max-min", "0.3")
        self.assertIn("ST-OK wait alive", out)
        self.assertIn("점검 뒤 글", out)

    # ── 0.7.11 · 12-28 회장님 «폴링 체크가 정상이면 사용 가능, 아니면 에러코드»: selftest ──
    def selftest_out(self):
        out = self.run_cli("selftest")
        self.assertIn("자가점검은 «지금 끝까지 됨» 만 확인합니다", out)           # 정직 고지 — 앞으로의 예약 턴은 보장 못 함
        return out

    def test_selftest_all_ok_says_ready(self):
        self.connect_web()
        self.run_cli("keepalive-ok", "auto_77aa")
        out = self.selftest_out()
        lines = out.splitlines()
        self.assertRegex(lines[0], r"^  ① 서버 도달 ✓ — 127\.0\.0\.1:\d+ · \d+ ms$")
        self.assertEqual(lines[1], "  ② 연결 ✓ — 세션 등록 · 토큰 유효")
        self.assertEqual(lines[2], "  ③ 예약 ✓ — 예약 id auto_77aa")
        self.assertRegex(lines[3], r"^  ④ 폴링 ✓ — 본체 응답 \d+\.\d초$")
        self.assertEqual(lines[4:8], ["✅ 세션톡 등록·활성화 완료 — 바로 대화 가능", "ST-OK connect", "ST-OK keepalive (예약 id auto_77aa)",
                                      "ST-OK selftest (서버·연결·예약·폴링)"])
        self.assertNotIn("❌", out)
        self.assert_no_secrets()

    def test_selftest_error_codes(self):
        # 연결 전 = E-AUTH
        out = self.selftest_out()
        self.assertIn("❌ E-AUTH — 세션톡 연결이 유효하지 않습니다(이 채팅은 연결돼 있지 않음). 다음: 세션톡 화면 더보기 › 연결 › Codex 웹에서 새 연결 코드를", out)
        tag = self.connect_web()
        # 예약 확인 없음 = E-SCHED(폴링은 그래도 돈다)
        out = self.selftest_out()
        self.assertIn("  ③ 예약 ✗ — 확인 없음", out)
        self.assertRegex(out, r"  ④ 폴링 ✓")
        self.assertIn("❌ E-SCHED — keepalive 예약이 확인되지 않았습니다. 다음: automations_peek 로", out)
        self.assertIn("keepalive-ok <예약 id>", out)
        self.assertNotIn("✅", out)
        self.assertNotIn("ST-OK", out)                                            # 실패면 표식 없음
        self.run_cli("keepalive-ok", "auto_1")
        # 토큰 폐기 = E-AUTH(② 실패 · ④ 건너뜀)
        self.hub.revoke_token_of(tag)
        out = self.selftest_out()
        self.assertIn("  ② 연결 ✗ — token_revoked", out)
        self.assertIn("  ④ 폴링 · 건너뜀", out)
        self.assertIn("❌ E-AUTH — 세션톡 연결이 유효하지 않습니다(token_revoked)", out)
        # 서버에 닿지 않음 = E-NET(②④ 건너뜀 · 허용 도메인 안내)
        self.hub.stop()
        out = self.selftest_out()
        self.assertIn("  ① 서버 도달 ✗", out)
        self.assertIn("  ② 연결 · 건너뜀", out)
        self.assertRegex(out, r"❌ E-NET — 세션톡 서버\(127\.0\.0\.1:\d+\)에 닿지 않습니다\((network|timeout)\)\. 다음: Codex 환경 «네트워크 접속 › 추가 허용 도메인»")
        self.assert_no_secrets()

    def test_selftest_poll_failure_is_e_wait(self):
        """④ 폴링만 실패(본체 조회 503) = E-WAIT — 가짜 Api 로 조회만 실패시킨다(같은 도구 코드를 들여 selftest() 를 부른다)."""
        import importlib.util
        self.connect_web()
        self.run_cli("keepalive-ok", "auto_2")
        spec = importlib.util.spec_from_file_location("st_codexweb_st", os.path.join(self.repo, TOOL))
        M = importlib.util.module_from_spec(spec)
        old_path = list(sys.path)
        try:
            spec.loader.exec_module(M)
        finally:
            sys.path[:] = old_path

        class Broken(M.S.Api):
            def inbox(self, *a, **k):
                return {"ok": False, "code": "unavailable", "message": "", "status": 503}
        items, first, why = M.selftest(api=Broken(M.S.load_config()))
        self.assertEqual([(n, r) for n, r, _ in items], [("서버 도달", "ok"), ("연결", "ok"), ("예약", "ok"), ("폴링", "fail")])
        self.assertEqual(first, "E-WAIT")
        self.assertEqual(why, "받은 글 조회(폴링)가 응답하지 않습니다(unavailable). 다음: 잠시 뒤 selftest 를 다시 — 계속되면 세션톡 운영자에게 이 줄을 알려 주세요.")

    def test_scheduled_turn_confirms_keepalive_by_itself(self):
        """예약 턴(wait --auto)이 실제로 왔다 = 예약이 살아 있다 → ② 저절로 확인(예전 판으로 설정한 세션도 ST-MISSING 이 사라진다)."""
        self.connect_web()
        auto = self.run_cli("wait", "--auto", "--max-min", "0.02")
        self.assertIn("ST-OK wait alive", auto)
        self.assertNotIn("ST-MISSING", auto)                                   # 예약 턴에는 알림 없음
        self.assertNotIn("ST-MISSING", self.run_cli("wait", "--max-min", "0.02"))

    # ── 0.7.10 · 12-27 회장님 «원래 즉시 됐다»: 대기 사이 공백 좁히기 ──
    def test_default_wait_ends_just_before_next_schedule_tick(self):
        """기본 wait(--max-min 없음)는 다음 예약 눈금(에포크 600초 배수 = keepalive_spec 의 10분 눈금) 45초 전에 끝난다 —
        AI 가 턴을 끝내도 곧 오는 눈금이 새 예약 턴을 연다(0.7.9 는 10분 대기 = 예약 간격이라 그 눈금을 돌던 턴이 삼켜 공백 ≈ 9분 40초)."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("st_codexweb_t", os.path.join(self.repo, TOOL))
        M = importlib.util.module_from_spec(spec)
        old_home, old_path = os.environ.get("SESSIONTALK_HOME"), list(sys.path)
        os.environ["SESSIONTALK_HOME"] = self.home                          # 들일 때 기본 상태 폴더를 정하는 부작용 — 시험 폴더로
        try:
            spec.loader.exec_module(M)
        finally:
            sys.path[:] = old_path
            if old_home is None:
                os.environ.pop("SESSIONTALK_HOME", None)
            else:
                os.environ["SESSIONTALK_HOME"] = old_home
        self.assertEqual((M.TICK_S, M.TICK_MARGIN_S, M.MIN_WAIT_S), (600, 45.0, 60.0))
        base = 1798370400                                                    # 600 의 배수(예약 눈금)
        self.assertEqual(base % 600, 0)
        self.assertEqual(M.aligned_deadline(base + 5), base + 600 - 45)      # 눈금 직후 시작 → 9분 10초
        self.assertEqual(M.aligned_deadline(base + 480), base + 600 - 45)    # 끝까지 75초 → 그 눈금 전
        self.assertEqual(M.aligned_deadline(base + 520), base + 1200 - 45)   # 1분 미만이 되면 다음 눈금 전(최대 약 11분)
        spec_ka = M.keepalive_spec(now=base + 5)                             # 예약 눈금과 같은 격자
        dt = re.search(r"DTSTART:(\d{8}T\d{6})Z", spec_ka["schedule"]).group(1)
        start = calendar.timegm(time.strptime(dt, "%Y%m%dT%H%M%S"))
        self.assertEqual(start % 600, 0)
        # 공백 수치: 구간 [0,100] [130,200] [200,300] [900,1000] → 공백 30초·600초 · 덮인 비율 = (100+170+100)/1000
        n, med, mx, cov = M.gap_stats([[0, 100, "timeout"], [130, 200, "msg"], [200, 300, "timeout"], [900, 1000, "orphan"]], now=1000)
        self.assertEqual((n, round(med), round(mx), round(cov, 2)), (2, 600, 600, 0.37))
        self.assertEqual(M.gap_stats([], now=1000), (0, 0, 0, 0))

    def test_message_in_gap_taken_at_next_wait_start_and_gap_reported(self):
        """대기 사이(턴이 끝나고 다음 예약 턴 전)에 온 글은 임대 재제공(과제 23)이 아니라 다음 wait --auto 가 시작하자마자 받아 찍는다 ·
        status 는 대기 구간 기록으로 공백 수치를 보여 준다."""
        tag = self.connect_web()
        self.assert_timeout_only(self.run_cli("wait", "--max-min", "0.02"))   # 앞 턴의 대기가 끝남
        time.sleep(1.2)
        self.hub.push(tag, "공백에 온 글")                                       # 아무도 조회하지 않는 동안
        time.sleep(0.5)
        t0 = time.time()
        out = self.run_cli("wait", "--auto", "--max-min", "0.3")               # 다음 예약 턴
        self.assertLess(time.time() - t0, 8.0)                                 # 시작하자마자(첫 조회) 찍는다
        self.assertIn("공백에 온 글", out)
        self.assertNotIn("다시 꺼냅니다", out)                                  # 처음 꺼내는 글(재제공 아님)
        self.run_cli("reply", self.reply_id(out), stdin="답")
        st = self.run_cli("status")
        m = re.search(r"대기 공백\(최근 24시간\): (\d+)회 · 중앙값 (\d+)초 · 최대 (\d+)초 · 대기로 덮인 시간 (\d+)%", st)
        self.assertTrue(m, st)
        self.assertEqual(int(m.group(1)), 1)
        self.assertGreaterEqual(int(m.group(3)), 1)                            # 시험에서 만든 공백(약 1.7초+)
        rec = json.loads(read(os.path.join(self.home, "codexweb_keepalive.json")))
        self.assertEqual([w[2] for w in rec["waits"]], ["timeout", "msg"])     # 끝난 까닭
        self.assert_no_secrets()

    def test_wait_says_foreground_to_the_end(self):
        """wait 를 실행하라는 모든 안내(연결 성공 · --stay 다음 할 일 · 대기 시작 · 시간 끝 · 글 블록 · reply)에 «앞에서 끝까지» 지시."""
        code = self.hub.issue_code("acc_test")
        out = self.run_cli("connect", code)
        self.assertIn("백그라운드로 돌리지 말고, 출력을 읽기 전에 턴을 끝내지 마세요", out)
        self.assertIn("백그라운드로 돌리지 말고", self.run_cli("stay-next"))
        tag = self.hub.tag_of("codex", self.key(), "acc_test")
        self.assert_timeout_only(self.run_cli("wait", "--max-min", "0.02"))
        p = self.bg_cli("wait", "--max-min", "1")
        line = p.stdout.readline()                                      # 시작 줄은 곧바로 나온다(명령 도구가 먼저 돌아와도 보인다)
        self.assertTrue(line.startswith("세션톡 대기 중(최대 1분"), line)
        self.hub.push(tag, "질문")
        _c, rest, _e = self.finish(p, timeout=30)
        self.assertIn("===== 세션톡 글", rest)
        agents = read(os.path.join(WEB, "AGENTS.md"))
        self.assertIn("Run `wait` in the foreground", agents)
        self.assertIn("unanswered message first", agents)

    def test_timeout_not_connected_usage(self):
        self.assertIn("연결돼 있지 않습니다", self.run_cli("wait", "--max-min", "0.02"))
        self.assertIn("연결돼 있지 않습니다", self.run_cli("reply", "d0123456789ab", stdin="답"))
        self.assertIn("연결되지 않음", self.run_cli("status"))
        self.assertIn("사용법", self.run_cli("wait", "--max-min", "500", rc=2))   # 사용법 오류는 0 으로 끝내지 않는다
        self.assertIn("사용법", self.run_cli("reply", "bad", stdin="답", rc=2))
        self.assertIn("사용법", self.run_cli(rc=2))
        self.assertIn("사용법", self.run_cli("nosuch", rc=2))                       # 모르는 명령도
        self.assertIn("사용법", self.run_cli("wait", "--auto", "--resume", rc=2))
        self.connect_web()
        t0 = time.time()
        out = self.run_cli("wait", "--max-min", "0.02")
        self.assert_timeout_only(out)
        self.assertLess(time.time() - t0, 20)
        self.assertIn("비었습니다", self.run_cli("reply", "d0123456789ab", stdin="  \n"))
        self.assertIn("찾지 못했습니다", self.run_cli("reply", "d0123456789ab", stdin="답"))

    def test_newer_wait_takes_over(self):
        self.connect_web()
        p1 = self.bg_cli("wait", "--max-min", "1")
        time.sleep(0.6)
        p2 = self.bg_cli("wait", "--max-min", "0.05")
        _c, out1, _e = self.finish(p1, timeout=20)
        self.assertIn("이어받았습니다", out1)
        _c, out2, _e = self.finish(p2, timeout=20)
        self.assertIn("대기 시간 끝", out2)

    def test_no_auto_answer_cap_twenty_turns_without_human(self):
        """(0.7.8 · 공통 부품 0.5.2 · 회장님 결정 12-22 «자동 답 상한 없음») — 사람 입력 없이 세션끼리 글 22건을 연달아 받아 답해도 멈추지 않는다.
        예전 설정 파일에 상한(consecutive_max 2 · daily_max 3)이 남아 있어도 쓰지 않는다. 같은 글에 두 번 답하지 않는 것은 그대로."""
        S.save_config(consecutive_max=2, daily_max=3)
        tag = self.connect_web()
        for i in range(22):
            self.hub.push(tag, "질문 %d" % i, kind="session", engine="grok", sender="다른 세션")
        for i in range(22):
            out = self.run_cli(*(["wait", "--max-min", "0.3"] + (["--auto"] if i % 2 else [])))   # 예약 턴(--auto)과 섞어서
            self.assertIn("질문 %d" % i, out)
            self.assertNotIn("상한", out)
            rid = self.reply_id(out)
            self.assertTrue(self.run_cli("reply", rid, stdin="답 %d" % i).startswith("보냄"))
        self.assertIn("이미 보냈습니다", self.run_cli("reply", rid, stdin="또"))      # 중복 방지는 그대로
        self.assertEqual(len(self.hub.answers(tag)), 22)
        self.assertNotIn("cap_", json.dumps(self.hub.sessions[tag]["status_extra"]))

    # ── 0.7.1 상주 재기동(회장님 지시 2026-12-19 «맥스 시간이 끝나면 다시 켜서 24시간 상주») ──
    def _ka_file(self):
        return os.path.join(self.home, "codexweb_keepalive.json")

    def test_automation_check_once_per_interval(self):
        self.connect_web()
        self.assert_timeout_only(self.run_cli("wait", "--max-min", "0.02"))   # 연결 직후에는 점검 없음
        rec = json.loads(read(self._ka_file()))
        rec["check_at"] = time.time() - 115 * 60 - 1                        # 점검 주기(115분)가 지났다
        with open(self._ka_file(), "w", encoding="utf-8") as f:
            json.dump(rec, f)
        out = self.run_cli("wait", "--max-min", "0.02")
        self.assertIn("대기 시간 끝", out)
        self.assertIn("예약 점검", out)
        self.assertIn("automations_peek", out)
        self.assertIn("python3 .sessiontalk/st_codexweb.py keepalive", out)
        self.assertIn("wait 를 다시 실행", out)
        self.assertNotIn("예약 점검", self.run_cli("wait", "--max-min", "0.02"))   # 한 주기에 한 번만
        self.assertIn("예약 점검 안내 1회", self.run_cli("status"))

    def test_scheduled_restarts_are_counted_and_prove_automation(self):
        self.connect_web()
        rec = json.loads(read(self._ka_file()))
        rec["check_at"] = time.time() - 115 * 60 - 1
        with open(self._ka_file(), "w", encoding="utf-8") as f:
            json.dump(rec, f)
        out = self.run_cli("wait", "--auto", "--max-min", "0.02")          # 예약 턴이 왔다 = 예약이 살아 있다 → 점검 불필요
        self.assertNotIn("예약 점검", out)
        st = self.run_cli("status")
        self.assertIn("예약 턴 재기동 1회", st)
        self.assertIn("대기 켬", st)
        self.run_cli("off")
        self.assertIn("대기 꺼 둠", self.run_cli("status"))

    def test_agents_md_has_restart_rules(self):
        agents = read(os.path.join(WEB, "AGENTS.md"))
        self.assertIn("예약 점검", agents)
        self.assertIn("daily", agents)
        # (0.7.11) 체크리스트 규칙 — 세 단계 실제 실행 · ST-OK 세 줄 · ST-MISSING → «미완료 — ②단계 다시» · 출력 읽기 전 턴 종료 금지
        for need in ("actually execute with tools", "keepalive-ok <automation id>", "③ `python3 .sessiontalk/st_codexweb.py selftest` ④ `wait`",
                     "**Self-test is the last setup step before waiting**", "`❌ E-NET / E-AUTH / E-SCHED / E-WAIT — …`", "`ST-OK connect`", "`ST-OK keepalive (예약 id …)`",
                     "`ST-OK wait alive (…)`", "**`ST-MISSING …`**", "«미완료 — ②단계 다시»",
                     "**Never end your turn before you have read the whole output of `wait`.**"):
            self.assertIn(need, agents, need)

    def test_leave_turns_keepalive_off(self):
        self.connect_web()
        out = self.run_cli("leave")
        self.assertIn("automations_update", out)
        code = self.hub.issue_code("acc_test")
        self.run_cli("connect", code)                                   # 다시 연결하면 «끔» 이 풀린다
        self.assertIn("대기 시간 끝", self.run_cli("wait", "--auto", "--max-min", "0.02"))

    def test_leave(self):
        self.connect_web()
        self.assertIn("해제", self.run_cli("leave"))
        self.assertFalse(os.path.exists(os.path.join(self.home, "codexweb.json")))
        self.assertIn("연결돼 있지 않습니다", self.run_cli("wait", "--max-min", "0.02"))


if __name__ == "__main__":
    import unittest
    unittest.main()
