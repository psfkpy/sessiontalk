"""Detached package tests; no Codex process or network."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
# Shared CI hosts can delay Python startup; this bounds hangs, not hook latency.
SUBPROCESS_TIMEOUT_S = 30


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sessiontalk-codex-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.pkg = self.base / "detached plugin with spaces"
        shutil.copytree(ROOT, self.pkg, ignore=shutil.ignore_patterns("__pycache__"))
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), PLUGIN_ROOT=str(self.pkg),
                        SESSIONTALK_HOME=str(self.home / ".sessiontalk"))
        self.script = self.pkg / "scripts/sessiontalk.py"

    def invoke(self, *args):
        # stdin 을 닫아 준다 — 훅은 stdin 을 끝까지 읽는데, 러너의 stdin 이 열려 있으면 30초 시간 초과로 깨진다(이 세션 실측 5회 · 환경에 따라 통과/실패가 갈리던 원인)
        return subprocess.run([sys.executable, "-I", "-B", str(self.script), *args],
                              cwd=self.base, env=self.env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=SUBPROCESS_TIMEOUT_S)

    def test_detached_status_is_not_connected(self):
        p = self.invoke("status")
        self.assertEqual(p.returncode, 0)
        result = json.loads(p.stdout)
        self.assertEqual(result["phase"], "prototype")
        for key in ("release_ready", "queue_enabled", "idle_receive"):
            self.assertIs(result[key], False)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_manifest_targets_exist_inside_package(self):
        doc = json.loads((self.pkg / "plugin.json").read_text())
        target = (self.pkg / doc["extensions"]["com.openai"]["hooks"]).resolve()
        self.assertTrue(target.is_relative_to(self.pkg))
        self.assertTrue(target.is_file())
        skill = self.pkg / "skills/sessiontalk/SKILL.md"
        self.assertIn("name: sessiontalk", skill.read_text())
        self.assertEqual((skill.parent / "../../scripts/sessiontalk.py").resolve(), self.script)

    def test_declared_hooks_accept_inactive_json_in_detached_folder(self):
        hooks = json.loads((self.pkg / "hooks/hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "SessionEnd", "UserPromptSubmit", "PreModelRequest", "Stop", "Interrupt"})
        for event, groups in hooks.items():
            with self.subTest(event=event):
                command = groups[0]["hooks"][0]["command"]
                ev = {"session_id":"test-session", "hook_event_name":event, "turn_id":"t1", "prompt":"hello"}
                p = subprocess.run(["/bin/sh", "-c", command], cwd=self.base, env=self.env,
                                   input=json.dumps(ev), text=True, capture_output=True,
                                   timeout=SUBPROCESS_TIMEOUT_S)
                self.assertEqual((p.returncode, json.loads(p.stdout), p.stderr), (0, {}, ""))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_unsupported_commands_do_not_echo_credentials_or_write(self):
        secret = "stp_TEST_SECRET_DO_NOT_PRINT"
        for args in ((secret,), ("claim", "stc_TEST_CODE"), ("queue",), ("on",), ("off",), ("leave",)):
            with self.subTest(command=args[0]):
                p = self.invoke(*args)
                self.assertEqual(p.returncode, 2)
                self.assertFalse(json.loads(p.stdout)["ok"])
                self.assertNotIn(secret, p.stdout + p.stderr)
                self.assertNotIn("stc_TEST_CODE", p.stdout + p.stderr)
                self.assertEqual(p.stderr, "")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_existing_auth_and_pending_data_remain_untouched(self):
        folder = self.home / ".sessiontalk"
        folder.mkdir(mode=0o700)
        auth = folder / "auth.json"
        auth.write_bytes(b'{"token":"stp_TEST_SECRET"}')
        auth.chmod(0o600)
        before = (auth.read_bytes(), auth.stat().st_mtime_ns, auth.stat().st_mode)
        for event in ("SessionStart", "UserPromptSubmit", "Stop", "Interrupt"):
            p = self.invoke("hook", event)
            self.assertEqual((p.returncode, json.loads(p.stdout)), (0, {}))
        self.assertEqual(before, (auth.read_bytes(), auth.stat().st_mtime_ns, auth.stat().st_mode))
        self.assertEqual(list(folder.iterdir()), [auth])


if __name__ == "__main__":
    unittest.main()
