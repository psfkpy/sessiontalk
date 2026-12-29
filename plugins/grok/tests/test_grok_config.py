"""(0.2.6 · PM 실측 12-23) Claude Code 세션톡 플러그인과 함께 깔린 컴퓨터 — Grok 설정의 기존 [plugins] 표에 disabled = ["sessiontalk"] 를 넣는다.
★표를 하나 더 만들면 오히려 이 플러그인이 꺼졌다(PM 실측) → 같은 표 안에 · 다른 값은 그대로 · 모양을 확신할 수 없으면 그대로 둔다."""
import json
import os
import sys
import tempfile
import tomllib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import st_hook as H  # noqa: E402


class GrokConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.claude = os.path.join(self.tmp.name, "claude")
        self.grok = os.path.join(self.tmp.name, "grok")
        os.makedirs(os.path.join(self.claude, "plugins"))
        self.env = {"CLAUDE_CONFIG_DIR": self.claude, "GROK_HOME": self.grok, "SESSIONTALK_HOME": os.path.join(self.tmp.name, "st")}
        self.old = os.environ.get("SESSIONTALK_HOME")
        os.environ["SESSIONTALK_HOME"] = self.env["SESSIONTALK_HOME"]
        self.addCleanup(self._restore)

    def _restore(self):
        if self.old is None:
            os.environ.pop("SESSIONTALK_HOME", None)
        else:
            os.environ["SESSIONTALK_HOME"] = self.old

    def claude_installed(self):
        with open(os.path.join(self.claude, "plugins", "installed_plugins.json"), "w", encoding="utf-8") as f:
            json.dump({"plugins": {"sessiontalk@sessiontalk": [{"version": "0.6.16"}]}}, f)

    def config(self, text=None):
        p = os.path.join(self.grok, "config.toml")
        if text is not None:
            os.makedirs(self.grok, exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
        with open(p, encoding="utf-8") as f:
            return f.read()

    def test_adds_into_existing_plugins_table_like_pm_measurement(self):
        self.claude_installed()
        before = '# 내 설정\nmodel = "grok-4"\n\n[plugins]\nenabled = ["sessiontalk-grok"]\n\n[permission]\nmode = "ask"\n'
        self.config(before)
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "added")
        after = self.config()
        doc = tomllib.loads(after)
        self.assertEqual(doc["plugins"], {"enabled": ["sessiontalk-grok"], "disabled": ["sessiontalk"]})
        self.assertEqual((doc["model"], doc["permission"]), ("grok-4", {"mode": "ask"}))
        self.assertEqual(after.count("[plugins]"), 1)                                   # 표를 하나 더 만들지 않는다
        self.assertIn("# 내 설정", after)                                               # 주석 그대로
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "already")              # 두 번째부터는 그대로
        self.assertEqual(self.config(), after)
        backup = json.load(open(os.path.join(self.env["SESSIONTALK_HOME"], "grok_config_backup.json"), encoding="utf-8"))
        self.assertEqual(backup["text"], before)

    def test_appends_to_existing_disabled_list(self):
        self.claude_installed()
        self.config('[plugins]\ndisabled = ["other"]\nenabled = ["sessiontalk-grok"]\n')
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "added")
        self.assertEqual(tomllib.loads(self.config())["plugins"]["disabled"], ["other", "sessiontalk"])

    def test_creates_table_when_missing_and_file_when_absent(self):
        self.claude_installed()
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "added")                # 파일 없음 → 만든다
        self.assertEqual(tomllib.loads(self.config()), {"plugins": {"disabled": ["sessiontalk"]}})
        os.remove(os.path.join(self.grok, "config.toml"))
        self.config('model = "grok-4"\n')
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "added")
        self.assertEqual(tomllib.loads(self.config()), {"model": "grok-4", "plugins": {"disabled": ["sessiontalk"]}})

    def test_leaves_config_alone_without_claude_plugin_or_when_unsure(self):
        self.config('[plugins]\nenabled = ["sessiontalk-grok"]\n')
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "skip")                 # Claude 세션톡이 없으면 건드리지 않는다
        self.assertEqual(self.config(), '[plugins]\nenabled = ["sessiontalk-grok"]\n')
        self.claude_installed()
        multi = '[plugins]\ndisabled = [\n  "other",\n]\n'
        self.config(multi)
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "unsafe")               # 여러 줄 배열 — 고치지 않는다
        self.assertEqual(self.config(), multi)
        broken = '[plugins\nenabled = 1\n'
        self.config(broken)
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "unsafe")
        self.assertEqual(self.config(), broken)


if __name__ == "__main__":
    unittest.main()
