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

    def test_detects_project_level_claude_cache_and_notice_only_when_added(self):
        """(0.2.10 · 회장님 실사례) worknote2 폴더에서 Grok 을 켜자 그 폴더 .claude 캐시의 Claude 세션톡 훅이 읽혔다 — ~/.claude 에 없어도 cwd/.claude 로 판별 ·
        안내는 설정에 «방금 적었을 때» 한 번만."""
        self.assertEqual(H.disable_claude_sessiontalk(self.env), "skip")                 # CLAUDE_CONFIG_DIR(홈 쪽)에는 없음
        proj = os.path.join(self.tmp.name, "work", "proj")
        os.makedirs(os.path.join(proj, ".claude", "plugins", "cache", "sessiontalk", "sessiontalk", "0.6.16"))
        self.assertEqual(H.disable_claude_sessiontalk(self.env, cwd=proj), "added")      # 켠 폴더의 .claude 로 판별
        self.assertIn('disabled = ["sessiontalk"]', open(H.grok_config_path(self.env), encoding="utf-8").read())
        self.assertEqual(H.disable_claude_sessiontalk(self.env, cwd=proj), "already")
        self.assertTrue(H.conflict_notice("added").startswith("세션톡: Claude Code 세션톡 플러그인이 함께 읽혀"))
        self.assertIn("한 번 더 다시 켜면 사라집니다", H.conflict_notice("added"))
        for r in ("already", "skip", "unsafe", "error", "off"):
            self.assertIsNone(H.conflict_notice(r), r)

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
