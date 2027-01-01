"""Each test spoils one thing in a brief that is ready, and expects exactly that check to block the run."""
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "goal-preflight"
TOOL = '#!/bin/sh\n[ "$1" = good ] && { echo "PASS  greets"; exit 0; }\necho "FAIL  greets"; exit 1\n'
# The work of the run is to create app/done.
DONE = """#!/bin/sh
echo "PASS  starts"
if [ -e app/done ]; then echo "PASS  Enter keeps the text"; echo "ALL PASS"; exit 0; fi
echo "FAIL  Enter keeps the text  [got nothing]"
echo "NOT DONE"
exit 1
"""
PASSED = "PASS  starts\nPASS  Enter keeps the text  [12 ms]\nALL PASS\n"
ROW = "| press Enter | the text stays | `proof/enter.txt` | Enter keeps the text |"
FILLED = {
    "# 任務說明：（待填）": "# 任務說明：greeter",
    "（待填：做完之後，使用者會看到什麼不同。只寫要達成什麼，不寫怎麼做。）": "Enter keeps the text.",
    "工具正常：`（待填）`": "工具正常：`./tool good`",
    "壞版本：`（待填）`": "壞版本：`./tool bad`",
    "失敗訊息：`（待填）`": "失敗訊息：`FAIL  greets`",
    "可以通過的證據：`（待填）`": "可以通過的證據：`proof/passed.txt`",
    "| （待填） | （待填） | （待填） | （待填） |": ROW,
    "| （待填） | （待填） |\n": "| the store keeps versions | `proof/store.txt` |\n",
    "（待填：產品選擇、文字、不能改的介面。沒有就寫「無」。）": "無",
    "（待填：症狀、已查證的行為、相關檔案。猜測要標明是猜測。沒有就寫「無」。）": "無",
    "（待填：路徑用「、」分隔，資料夾代表裡面所有檔案，還沒有的新檔也要列，不能用萬用字元）": "`app`",
    "（待填：上面資料夾裡用來檢查成果的測試或腳本。沒有就寫「無」。）": "`app/checks`",
    "（待填：數字）": "3 次",
    "（待填：呼叫什麼、每次大約多少錢。上限是 0 就寫「無」。）": "haiku, under US$0.01 each",
    "（待填：可以／不可以。commit 前的審查在哪裡跑，也先寫明。）": "可以",
    "（待填：由哪個模型審查，修正後要不要再審。最好不要只用寫程式的那一個。）": "another model",
    "- （待填：這個專案的其他限制。沒有就刪掉這一行。）\n": "",
    "找漏項的模型：無": "找漏項的模型：another model",
    "找漏項的結果：無": "找漏項的結果：proof/missed.txt",
    "外部檢查的結果：無": "外部檢查的結果：`proof/outside.md`",
}
TOOL_OK, TOOL_BAD = "the verification tool passes on what works", "the verification tool catches the broken version"
NOT_YET, ONCE = "the completion check fails before the work", "the completion check can pass"
UNCLEAR, PLAIN = "no file that judges the work is open by accident", "the files the run may change are plain paths"
# What is spoiled: (file, old text, new text, the start of the one BLOCK line it must cause).
SPOILED = {
    "a goal left open": ("brief", "Enter keeps the text.\n", "\n", "目標"),
    "a placeholder in free text": ("brief", "# 任務說明：greeter", "# 任務說明：（待填）", "nothing is left to fill in"),
    "no limit for paid calls": ("brief", "付費呼叫上限：3 次", "付費呼叫上限：需要時再問", "付費呼叫上限 is a number"),
    "a paid field without a value": ("brief", "付費呼叫的用途：haiku, under US$0.01 each", "付費呼叫的用途：", "授權: every field"),
    "a field written twice": ("brief", "- 付費呼叫上限：3 次", "- 付費呼叫上限：0\n- 付費呼叫上限：3 次", "授權: every field"),
    "an operation nobody tried": ("brief", "`proof/enter.txt`", "無", "使用者會做的操作 1: press Enter"),
    "evidence that is not there": ("brief", "proof/enter.txt", "proof/none.txt", "使用者會做的操作 1: press Enter"),
    "one of two pieces of evidence that is not there": ("brief", "`proof/enter.txt`", "`proof/enter.txt`、`proof/none.txt`", "使用者會做的操作 1: press Enter"),
    "evidence that is empty": ("proof/store.txt", "kept", " \n", "依賴的外部行為 1"),
    "no operations at all": ("brief", ROW + "\n", "", "使用者會做的操作"),
    "a table without its second line": ("brief", "|---|---|---|---|\n", "", "使用者會做的操作"),
    "a row without its first bar": ("brief", ROW, ROW + "\nhold Enter | the text stays | 無 | Enter keeps the text |", "使用者會做的操作"),
    "a row that a comment would hide": ("brief", ROW, "| hold Enter <!-- | the text stays | 無 | Enter keeps the text |\n" + ROW.replace("press Enter", "press Enter -->"), "使用者會做的操作 1: hold Enter"),
    "a second list of operations": ("brief", "## 依賴的外部行為", "## 使用者會做的操作\n\n| 操作 | 預期結果 | 真實環境的證據 | 完成檢查的項目 |\n|---|---|---|---|\n" + ROW + "\n\n## 依賴的外部行為", "every heading occurs once"),
    "a check left to a person without a reason": ("brief", "\n無\n\n## 使用者已決定的事", "\n| 項目 | AI 為什麼做不到 |\n|---|---|\n| the screen | |\n\n## 使用者已決定的事", "留給人的檢查 1: the screen"),
    "a tool that fails on what works": ("tool", "exit 0", "exit 3", TOOL_OK),
    "a message that is always printed": ("tool", 'echo "PASS  greets"', 'echo "FAIL  greets"', TOOL_OK),
    "a tool that sees no fault": ("tool", "exit 1", "exit 0", TOOL_BAD),
    "a mistyped command for the broken version": ("brief", "`./tool bad`", "`./tol bad`", TOOL_BAD),
    "a broken version that never ends": ("tool", 'echo "FAIL  greets"', 'echo "FAIL  greets"; sleep 60', TOOL_BAD),
    "a completion check that already passes": ("done", "exit 1", "exit 0", NOT_YET),
    "a completion check that crashes": ("done", 'echo "FAIL  Enter', 'echo "PASS  Enter', NOT_YET),
    "an operation the completion check leaves out": ("done", '"FAIL  Enter keeps the text', '"FAIL  unit tests', "the completion check covers: press Enter"),
    "a completion check never seen to pass": ("proof/passed.txt", "ALL PASS", "NOT ALL PASS", ONCE),
    "a pass that leaves the operation out": ("proof/passed.txt", "Enter keeps the text", "unit tests", ONCE),
    "a check that writes to a locked file": ("done", "exit 1", "date >> proof/log.txt; exit 1", "the checks leave the locked files alone"),
    "a tool that the run may change": ("brief", "可以修改的檔案：`app`", "可以修改的檔案：`app`、`tool`", "the verification tool is a locked file"),
    "a tool that is not named": ("brief", "`./tool good`", "`true`", "the verification tool is a locked file"),
    "a script of the check in an open folder": ("done", "exit 1", 'sh "$PWD/app/main.sh"; exit 1', UNCLEAR),
    "a file of the check among those the run may change": ("brief", "可以修改的檔案：`app`", "可以修改的檔案：`app`、`.goal/tools/new.py`", PLAIN),
    "a wildcard for the files": ("brief", "可以修改的檔案：`app`", "可以修改的檔案：`app/**`、`app`", PLAIN),
    "a remark inside the list of files": ("brief", "可以修改的檔案：`app`", "可以修改的檔案：`app`、`new.py`（新功能）", PLAIN),
    "two folders joined by a word": ("brief", "可以修改的檔案：`app`", "可以修改的檔案：app 和 docs", PLAIN),
    "tests in an open folder": ("brief", "不可修改的檔案：`app/checks`", "不可修改的檔案：無", UNCLEAR),
    "a protected folder that is not there": ("brief", "`app/checks`", "`app/checks`、`app/cheks`", "其中不可修改的檔案 exist"),
}
FILES = {"brief": ".goal/brief.md", "done": ".goal/check-done.sh", "tool": "tool"}


class PreflightTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        text = (FOLDER / "assets/brief.md").read_text(encoding="utf-8")
        for old, new in FILLED.items():
            self.assertIn(old, text)
            text = text.replace(old, new, 1)
        for name, content in ((".goal/brief.md", text), (".goal/check-done.sh", DONE), ("tool", TOOL), ("app/main.sh", "echo hi"), ("lib/__init__.py", ""), ("odd\nname", "x"),
                              ("app/checks/deep/helper.py", "x = 1"), ("a file/中文.txt", "x"), ("proof/enter.txt", "screen"),
                              ("proof/store.txt", "kept"), ("proof/missed.txt", "none"), ("proof/outside.md", "one hole"), ("proof/passed.txt", PASSED)):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(content, encoding="utf-8")
        for name in ("tool", ".goal/check-done.sh"):
            (self.root / name).chmod(0o755)
        subprocess.run(["git", "init", "-q", "-b", "work", str(self.root)], check=True)

    def preflight(self, *options):
        done = subprocess.run([sys.executable, str(FOLDER / "scripts/preflight.py"), "--root", str(self.root), "--timeout", "3", *options],
                              capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        lines = done.stdout.splitlines()
        return done.returncode, [line[8:] for line in lines if line.startswith("BLOCK")], done.stdout

    def test_a_complete_brief_is_ready(self):
        code, blocked, output = self.preflight()
        self.assertEqual((code, blocked), (0, []), output)
        self.assertIn("\n/goal ", output)
        self.assertIn((self.root / ".goal/start.txt").read_text(encoding="utf-8"), output)
        self.assertNotIn("REMIND", output)

    def test_each_fault_is_blocked_by_its_own_check(self):
        for what, (name, old, new, expected) in SPOILED.items():
            with self.subTest(what):
                path = self.root / FILES.get(name, name)
                before = path.read_text(encoding="utf-8")
                self.assertIn(old, before)
                path.write_text(before.replace(old, new, 1), encoding="utf-8")
                code, blocked, output = self.preflight()
                path.write_text(before, encoding="utf-8")
                self.assertEqual((code, len(blocked)), (1, 1), output)
                self.assertTrue(blocked[0].startswith(expected), blocked)
                self.assertNotIn("/goal ", output)

    def finish(self, output):
        """Runs the command of the /goal line as it stands there."""
        command = re.search(r"python3 (\S+preflight\.py .*?--finish \w+)", output)[1]
        done = subprocess.run(f"{shlex.quote(sys.executable)} {command}", shell=True, cwd=self.root / "app", capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        return done.returncode, done.stdout.splitlines()[-1], done.stdout

    def test_the_finish_needs_the_work_and_an_untouched_lock(self):
        output = self.preflight()[2]
        self.assertEqual(self.finish(output)[:2], (1, "NOT DONE"))
        (self.root / "app/done").write_text("x")
        (self.root / ".goal/decisions.tsv").write_text("x")
        (self.root / ".goal/tmp/log").write_text("x")
        self.assertEqual(self.finish(output)[:2], (0, "DONE"))
        for name in ("tool", "app/checks/deep/helper.py", "app/checks/json.py", ".goal/brief.md", ".goal/check-done.sh", ".goal/tools/json.py",
                     ".goal/frozen.sha256", "json.py", "a file/中文.txt", ".gitignore"):
            with self.subTest(name):
                path = self.root / name
                before = path.read_bytes() if path.exists() else None
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((before or b"") + b"\n")
                self.assertEqual(self.finish(output)[:2], (1, "NOT DONE"))
                path.unlink() if before is None else path.write_bytes(before)
        (self.root / "lib/__init__.py").unlink()
        self.assertEqual(self.finish(output)[:2], (1, "NOT DONE"))

    def test_an_operation_that_was_skipped_is_not_done(self):
        script = self.root / ".goal/check-done.sh"
        script.write_text(DONE.replace('echo "PASS  Enter keeps the text"; echo', 'echo "SKIP  Enter keeps the text"; echo'))
        output = self.preflight()[2]
        (self.root / "app/done").write_text("x")
        code, last, printed = self.finish(output)
        self.assertEqual((code, last), (1, "NOT DONE"))
        self.assertIn("no PASS line for Enter keeps the text", printed)

    def test_scripts_that_the_check_reaches_through_others_are_found(self):
        (self.root / "scripts").mkdir()
        (self.root / "scripts/run").write_text("sh app/main.sh")
        script = self.root / ".goal/check-done.sh"
        for line in ("scripts/run", "python3 -m unittest discover -s app/deep"):
            with self.subTest(line):
                (self.root / "app/deep").mkdir(exist_ok=True)
                (self.root / "app/deep/thing.py").write_text("x")
                script.write_text(DONE.replace("exit 1", f"# {line}\nexit 1"))
                self.assertEqual([found.split(":")[0] for found in self.preflight()[1]], [UNCLEAR])

    def test_a_test_that_the_check_names_must_be_on_one_side(self):
        brief, script = self.root / ".goal/brief.md", self.root / ".goal/check-done.sh"
        (self.root / "tests").mkdir()
        (self.root / "tests/test_work.py").write_text("x")
        (self.root / "app/grade.js").write_text("x")
        text = brief.read_text(encoding="utf-8")
        for line, opened, expected in (("python3 tests/test_work.py", "`app`、`tests`", [UNCLEAR]), ("python3 -m unittest tests.test_work", "`app`、`tests`", [UNCLEAR]),
                                       ("node -e \"require('../app/grade')\"", "`app`", [UNCLEAR]), ("python3 -m unittest discover -s tests", "`app`、`tests`", []),
                                       ("python3 tests/test_work.py", "`app`、`tests`、`tests/test_work.py`", [])):
            with self.subTest(line=line, opened=opened):
                brief.write_text(text.replace("可以修改的檔案：`app`", f"可以修改的檔案：{opened}"), encoding="utf-8")
                script.write_text(DONE.replace("exit 1", f"# {line}\nexit 1"))
                _, blocked, output = self.preflight()
                self.assertEqual([found.split(":")[0] for found in blocked], expected, output)
                self.assertEqual("use the folder tests" in output, "-s tests" in line)

    def test_one_new_test_can_be_opened_in_a_locked_folder(self):
        path = self.root / ".goal/brief.md"
        path.write_text(path.read_text(encoding="utf-8").replace("可以修改的檔案：`app`", "可以修改的檔案：`app`、`app/checks/new.py`、`app/[slug]/page.js`"), encoding="utf-8")
        output = self.preflight()[2]
        for name in ("app/done", "app/checks/new.py", "app/[slug]/page.js"):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text("x")
        self.assertEqual(self.finish(output)[:2], (0, "DONE"))
        (self.root / "app/checks/other.py").write_text("x")
        self.assertEqual(self.finish(output)[:2], (1, "NOT DONE"))

    def test_files_of_a_submodule_are_locked(self):
        inner = self.root / "vendor"
        inner.mkdir()
        (inner / "code.py").write_text("x = 1")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=work"]
        for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
            subprocess.run([*git, *command], cwd=inner, check=True)
        subprocess.run([*git, "add", "vendor"], cwd=self.root, check=True, capture_output=True)
        output = self.preflight()[2]
        (self.root / "app/done").write_text("x")
        self.assertEqual(self.finish(output)[:2], (0, "DONE"))
        (inner / "code.py").write_text("x = 2")
        self.assertEqual(self.finish(output)[:2], (1, "NOT DONE"))

    def test_a_folder_that_is_not_the_top_of_a_git_project_is_blocked(self):
        shutil.rmtree(self.root / ".git")
        self.assertIn("at the top of the git project", " ".join(self.preflight()[1]))

    def test_a_commit_is_noticed_when_the_brief_forbids_it(self):
        path = self.root / ".goal/brief.md"
        path.write_text(path.read_text(encoding="utf-8").replace("- commit：可以", "- commit：不可以"), encoding="utf-8")
        commit = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"]
        subprocess.run(commit, cwd=self.root, check=True)
        output = self.preflight()[2]
        (self.root / "app/done").write_text("x")
        self.assertEqual(self.finish(output)[:2], (0, "DONE"))
        subprocess.run(commit, cwd=self.root, check=True)
        self.assertEqual(self.finish(output)[:2], (1, "NOT DONE"))

    def test_a_link_to_a_folder_is_not_taken_for_its_files(self):
        with tempfile.TemporaryDirectory() as other:
            (self.root / "checks").symlink_to(other)
            self.assertEqual([line.split(":")[0] for line in self.preflight()[1]], ["no locked link to a folder outside the project"])

    def test_half_width_punctuation_and_other_line_ends_are_read(self):
        path = self.root / ".goal/brief.md"
        text = path.read_text(encoding="utf-8").replace("付費呼叫上限：", "付費呼叫上限: ").replace("可以修改的檔案：`app`", "可以修改的檔案: `app`, `new.py`")
        path.write_bytes(text.replace("\n", "\r\n").encode())
        code, blocked, output = self.preflight()
        self.assertEqual((code, blocked), (0, []), output)
        self.assertIn("REMIND  new.py does not exist yet", output)

    def test_an_older_goal_line_does_not_survive_a_failed_preflight(self):
        self.preflight()
        (self.root / "proof/enter.txt").write_text("")
        self.assertEqual(self.preflight()[0], 1)
        self.assertFalse((self.root / ".goal/start.txt").exists())

    def test_nothing_is_left_running(self):
        tool = self.root / "tool"
        tool.write_text(TOOL.replace("echo \"PASS  greets\"", "(sleep 4; date > left-behind) & echo \"PASS  greets\""))
        self.assertEqual(self.preflight()[0], 0)
        time.sleep(4.5)
        self.assertFalse((self.root / "left-behind").exists())

    def test_the_main_branch_and_no_run_are_blocked(self):
        self.assertEqual(self.preflight("--no-run")[1], ["the commands were run: left out by --no-run"])
        subprocess.run(["git", "-C", str(self.root), "branch", "-m", "main"], check=True)
        self.assertEqual([line.split(":")[0] for line in self.preflight()[1]], ["on a branch of its own"])

    def test_checks_left_to_a_person_and_a_missing_second_look_are_pointed_out(self):
        path = self.root / ".goal/brief.md"
        text = path.read_text(encoding="utf-8").replace("\n無\n\n## 使用者已決定的事", "\n| 項目 | AI 為什麼做不到 |\n|---|---|\n| colours | a matter of taste |\n\n## 使用者已決定的事")
        text = text.replace("找漏項的模型：another model", "找漏項的模型：無").replace("`proof/passed.txt`", "無")
        path.write_text(text, encoding="utf-8")
        code, _, output = self.preflight()
        self.assertEqual((code, output.count("REMIND")), (0, 3), output)

    def test_an_outside_check_that_was_not_done_is_a_reminder(self):
        path = self.root / ".goal/brief.md"
        text = path.read_text(encoding="utf-8")
        for what, changed, expected in (
                ("無", text.replace("`proof/outside.md`", "無"), "REMIND  no other AI looked for wrong products that the completion check accepts"),
                ("an older brief", text[:text.index("## 外部檢查")], "REMIND  no other AI looked for wrong products that the completion check accepts"),
                ("a field without a value", text.replace("`proof/outside.md`", ""), "REMIND  no other AI looked for wrong products that the completion check accepts"),
                ("no such file", text.replace("proof/outside.md", "proof/none.md"), "REMIND  外部檢查的結果: proof/none.md is not a file")):
            with self.subTest(what):
                self.assertNotEqual(changed, text)
                path.write_text(changed, encoding="utf-8")
                code, _, output = self.preflight()
                self.assertEqual((code, output.count("REMIND")), (0, 1), output)
                self.assertIn(expected, output)
                self.assertIn("\nREADY. ", output)

    def test_an_outside_check_with_a_result_is_silent(self):
        code, _, output = self.preflight()
        self.assertEqual((code, output.count("REMIND")), (0, 0), output)


if __name__ == "__main__":
    unittest.main()
