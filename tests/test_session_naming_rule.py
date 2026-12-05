"""The session-naming rule lives in three places; keep their shared contract in step."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "session-preferences" / "references" / "session-naming.md"
INDEX = ROOT / "session-preferences" / "references" / "INDEX.md"
GLOBALS = [ROOT / "global" / "CLAUDE.md", ROOT / "global" / "AGENTS.md"]
TYPES = ["除錯", "功能", "審查", "研究", "交接", "簡報", "回覆"]


def section(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text.split("## Session naming", 1)[1].split("\n## ", 1)[0]


class SessionNamingRuleTest(unittest.TestCase):
    def test_module_is_always_loaded(self):
        self.assertIn("| session-naming | session-naming.md |", INDEX.read_text(encoding="utf-8"))

    def test_every_copy_lists_the_same_fixed_types_in_order(self):
        copies = {MODULE: MODULE.read_text(encoding="utf-8")}
        copies.update({path: section(path) for path in GLOBALS})
        for path, text in copies.items():
            with self.subTest(path=path.name):
                lead = "exactly one of " if path == MODULE else "類型只能是 "
                listed = text.split(lead, 1)[1].split(". Never" if path == MODULE else " 之一", 1)[0]
                self.assertEqual(re.findall(r"`([^`]+)`", listed), TYPES)

    def test_every_copy_keeps_the_shared_guards(self):
        module = " ".join(MODULE.read_text(encoding="utf-8").split())
        for needle in ["<project> <type> <topic>", "handoff's task", "main repository's name",
                       "at most once per wrap-up", "Never edit session transcript files",
                       "do not stop or wait", "main work is the handoff itself",
                       "mid-session is not a wrap-up", "run `/rename`", "`/rename <name>`"]:
            self.assertIn(needle, module)
        rename = {"CLAUDE.md": "`/rename <名稱>`", "AGENTS.md": "執行 `/rename` 後輸入"}
        for path in GLOBALS:
            text = section(path)
            with self.subTest(path=path.name):
                for needle in ["`專案 類型 具體主題`", "handoff 的任務", "主 repo 名稱",
                               "每次收尾最多提一次", "不要改 session 檔", "不要停下來等使用者回覆",
                               "交接本身時才用 `交接`", "activity log 不算收尾", rename[path.name]]:
                    self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
