#!/usr/bin/env python3
"""Decide whether an unattended run may start, and later whether it is done, from the brief in .goal/brief.md.

Without options it prints one line per check and exits 0 only after READY. It then locks every file of the project
except those the brief lets the run change, and prints the /goal line. --finish checks the lock, runs the completion
check, checks the lock again, and exits 0 only after DONE.

It runs the commands named in the brief, so read them first. It can tell that evidence exists, not that it is true,
and it cannot tell which operations the brief forgot. Files that git ignores are not locked, except those in .goal.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

BLANK = "（待填"
NONE = "無"
SHARED_BRANCHES = ("main", "master", "production", "develop")
TEXTS = ("目標", "使用者已決定的事", "已知的事實", "不可以做")
FIELDS = {
    "完成檢查": ("完成檢查", "工具正常", "壞版本", "壞版本的失敗訊息", "可以通過的證據"),
    "授權": ("可以修改的檔案", "其中不可修改的檔案", "付費呼叫上限", "付費呼叫的用途", "commit", "push、PR、merge", "審查"),
    "執行規則": ("回合上限",),
    "找漏項": ("找漏項的模型", "找漏項的結果"),
}
NEEDED = ("完成檢查", "工具正常", "壞版本", "壞版本的失敗訊息", "可以修改的檔案")
# Section: (columns, whether the section may say there are none).
TABLES = {
    "使用者會做的操作": (("操作", "預期結果", "真實環境的證據", "完成檢查的項目"), False),
    "依賴的外部行為": (("依賴什麼", "真實環境的證據"), True),
    "留給人的檢查": (("項目", "AI 為什麼做不到"), True),
}
EVIDENCE = "真實環境的證據"
LOCK = ".goal/frozen.sha256"
START = ".goal/start.txt"
# Files that usually judge the work. Inside a folder that the run may change, the brief must say which side each is on.
JUDGE = re.compile(r"(^|[^a-z])(tests?|specs?|e2e|checks?|verify|judges?|fixtures?|snapshots?|conftest)([^a-z]|$)", re.I)
# Files that can start or load another one. Following documents and data too would take minutes in a large project.
SCRIPTS = ("", ".sh", ".bash", ".zsh", ".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx", ".rb", ".pl", ".php", ".toml", ".cfg", ".ini")
# What the run and this script write in .goal. Everything else there is locked.
OPEN = (LOCK, START, ".goal/decisions.tsv", ".goal/tmp")


class Report:
    def __init__(self, bad):
        self.bad, self.failed = bad, 0

    def check(self, name, problem=""):
        """One line: PASS, or what to do about it."""
        self.failed += bool(problem)
        print(f"{self.bad:<8}{name}: {problem}" if problem else f"PASS    {name}", flush=True)

    def remind(self, text):
        print(f"REMIND  {text}", flush=True)


def without_comments(text):
    """The brief with its comments blanked, line numbers kept. A comment starts and ends a line; anything else is content."""
    return re.sub(r"^<!--.*?-->[ \t]*$", lambda match: "\n" * match[0].count("\n"), text, flags=re.S | re.M)


def sections(text):
    """The text under each `## ` heading, and the headings that occur twice."""
    parts = re.split(r"^## +(.+?)[ \t]*$", text, flags=re.M)
    names = parts[1::2]
    return {name: body.strip() for name, body in zip(names, parts[2::2])}, sorted({name for name in names if names.count(name) > 1})


def plain(value):
    """A value without the backticks around the whole of it."""
    return value[1:-1].strip() if re.fullmatch(r"`[^`]*`", value) else value


def listed(value):
    """The paths in `a`、`b`."""
    return [] if value == NONE else [os.path.normpath(plain(part.strip())) for part in re.split("[、，,]", value) if part.strip()]


def fields(body):
    """`- name：value` lines."""
    return [(name.strip(), plain(value)) for name, value in re.findall(r"^- ([^：:\n]+)[：:][ \t]*(.*?)[ \t]*$", body, flags=re.M)]


def table(body, columns):
    """The rows of the only table in `body`, and what keeps it from being read."""
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    rows = [[plain(cell.strip()).replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line)[1:-1]] for line in lines]
    if len(lines) < 3 or tuple(rows[0]) != columns:
        return [], f"needs a table with the columns {' | '.join(columns)} and at least one row"
    if not all(re.fullmatch(r":?-+:?", cell) for cell in rows[1]) or len(rows[1]) != len(columns):
        return [], "the line under the header must be |---| for each column"
    for line, row in zip(lines[2:], rows[2:]):
        if not (line.startswith("|") and line.endswith("|")) or len(row) != len(columns):
            return [], f"not a row of {len(columns)} cells: {line[:80]}"
    return [dict(zip(columns, row)) for row in rows[2:]], ""


def is_blank(value):
    return not value or BLANK in value


def evidence_problem(root, value):
    if is_blank(value) or value == NONE:
        return "no evidence from the real environment"
    for name in listed(value):
        path = root / name
        if not path.is_file():
            return f"{name} is not a file"
        if not path.read_bytes().strip():
            return f"{name} is empty"
    return ""


def run(name, command, root, timeout):
    """Exit code (None after a timeout) and everything printed. Leaves nothing running that the command started,
    and the output in .goal/tmp, so that a failure can be read afterwards."""
    print(f"RUN     {command}", flush=True)
    # A file, not a pipe: a child that outlives the command could hold a pipe open for ever.
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(command, shell=True, cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code = process.wait(timeout)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            process.wait()
        output.seek(0)
        text = output.read().decode("utf-8", "replace")
    kept = root / ".goal/tmp" / f"output-{name}.txt"
    kept.parent.mkdir(exist_ok=True)
    kept.write_text(text, encoding="utf-8")
    return code, text


def ending(code, output):
    last = next((line for line in reversed(output.splitlines()) if line.strip()), "no output")
    return f"{'timed out' if code is None else f'exit code {code}'}, last line: {last.strip()[:160]}"


def results_of(output):
    """Each check's name and whether every line about it says PASS."""
    results = {}
    for state, name in re.findall(r"^(PASS|FAIL) +(.+?)(?:  .*)?$", output, flags=re.M):
        results[name] = results.get(name, True) and state == "PASS"
    return results


def depth(path, names):
    """How exactly one of `names` covers the path: the length of the longest that is the path or a folder above it, -1 for none."""
    return max((0 if name == "." else len(name) for name in names if is_under(path, [name])), default=-1)


def is_under(path, names):
    return any(path == name or name == "." or path.startswith(name + "/") for name in names)


def git(root, *arguments):
    return subprocess.run(["git", *arguments], cwd=root, capture_output=True).stdout.decode("utf-8", "surrogateescape")


def project_files(folder):
    """The files git knows or would offer to add, those of submodules included, that are there."""
    for name in filter(None, git(folder, "ls-files", "-coz", "--exclude-standard").split("\0")):
        path = folder / name
        if path.is_dir() and not path.is_symlink():
            yield from (f"{name.rstrip('/')}/{inner}" for inner in (project_files(path) if (path / ".git").exists() else ()))
        elif os.path.lexists(path):
            yield name


def locked_files(root, values):
    """Path and hash of every file the run may not change, and the paths it may."""
    may, except_for = listed(values.get("可以修改的檔案", "")), listed(values.get("其中不可修改的檔案", ""))
    paths = {name for name in project_files(root) if not is_under(name, [".goal"])}
    paths |= {path.relative_to(root).as_posix() for path in (root / ".goal").rglob("*") if path.is_symlink() or not path.is_dir()}
    paths = {name for name in paths if not is_under(name, OPEN) and "__pycache__" not in name.split("/")}
    # The more exact entry counts, so that one new test can be opened in a locked folder.
    free = {name for name in paths if depth(name, may) > depth(name, except_for)}
    locked = {name: sha256(root / name) for name in sorted(paths - free)}
    if values.get("commit", "").startswith("不可以"):
        locked["(the last commit)"] = git(root, "rev-parse", "HEAD").strip()
    return locked, free


def sha256(path):
    """The hash of a file's content; of a link to a folder or to nothing, where it points."""
    data = path.read_bytes() if path.is_file() else os.readlink(path).encode() if path.is_symlink() else b""
    return hashlib.sha256(data).hexdigest()


def mentions(text, name):
    """Whether `text` names the file, or runs or imports it as a Python module, in whatever folder it says it is."""
    path = Path(name)
    if path.stem not in text:
        return False
    stem, module = re.escape(path.stem), ""
    if path.suffix == ".py":
        module = rf"|(?:-m|import|from)\s+(?:[\w.]+\.)?{stem}\b|(?<![\w.]){re.escape('.'.join(path.with_suffix('').parts))}\b"
    elif path.suffix in SCRIPTS[5:13]:
        module = rf"|/{stem}['\"`]"
    return bool(re.search(rf"(?<![\w.-]){re.escape(path.name)}(?![\w-]){module}", text))


def checking_text(root, commands, locked):
    """The commands and every locked script they reach by name, joined."""
    texts, left = list(commands), {name for name in locked if Path(name).suffix in SCRIPTS and (root / name).is_file() and (root / name).stat().st_size < 1_000_000}
    for text in texts:
        reached = {name for name in left if mentions(text, name)}
        left -= reached
        texts += [(root / name).read_text("utf-8", "replace") for name in sorted(reached)]
    return "\n".join(texts)


def changes(before, after):
    names = [name for name in sorted({**before, **after}) if before.get(name) != after.get(name)]
    return f"changed, added or removed: {', '.join(names[:8])}{' and more' if len(names) > 8 else ''}" if names else ""


def check_brief(report, root, parts):
    """Everything that can be told without running a command. Returns the fields and tables that were read."""
    values, tables = {}, {}
    for name in TEXTS:
        report.check(name, "fill it in" if is_blank(parts.get(name)) else "")
    for section, names in FIELDS.items():
        found = fields(parts.get(section, ""))
        read = dict(found)
        twice = [name for name in names if [key for key, _ in found].count(name) > 1]
        missing = [name for name in names if is_blank(read.get(name)) or (name in NEEDED and read[name] == NONE)]
        report.check(f"{section}: every field", "; ".join(filter(None, [f"fill in {', '.join(missing)}" if missing else "", f"written twice: {', '.join(twice)}" if twice else ""])))
        values.update({name: read[name] for name in names if name not in missing})

    for name in ("付費呼叫上限", "回合上限"):
        if name in values:
            report.check(f"{name} is a number", "" if re.match(r"\d", values[name]) else f"starts with no number: {values[name]}")

    for section, (columns, may_be_none) in TABLES.items():
        body = parts.get(section, "")
        if body == NONE and may_be_none:
            report.check(f"{section}: none")
            continue
        rows, problem = table(body, columns)
        if problem:
            report.check(section, problem + (f", or only {NONE}" if may_be_none else ""))
            continue
        tables[section] = rows
        for number, row in enumerate(rows, 1):
            empty = [column for column in columns if column != EVIDENCE and is_blank(row[column])]
            problems = [f"fill in {', '.join(empty)}"] if empty else []
            if EVIDENCE in columns:
                problems.append(evidence_problem(root, row[EVIDENCE]))
            report.check(f"{section} {number}: {row[columns[0]]}", "; ".join(filter(None, problems)))
    return values, tables


def check_lock(report, root, values):
    """Whether the files the run may change are told apart from the ones that judge it."""
    locked, free = locked_files(root, values)
    may, except_for = listed(values.get("可以修改的檔案", "")), listed(values.get("其中不可修改的檔案", ""))
    outside = [name for name in may + except_for if name.startswith(("/", "~", "..")) or is_under(name, [".goal"])
               or (re.search(r"[*?`（）{}\s]", name) and not os.path.lexists(root / name))]
    report.check("the files the run may change are plain paths in the project, not in .goal", f"not allowed: {', '.join(outside)}" if outside else "")
    unused = [name for name in except_for if not any(is_under(path, [name]) for path in locked)]
    report.check("其中不可修改的檔案 exist", f"no file there: {', '.join(unused)}" if unused else "")
    for name in may:
        if not (root / name).exists():
            report.remind(f"{name} does not exist yet, but the run may create it. Is the name right?")
    links = [name for name in locked if (root / name).is_symlink() and (root / name).is_dir() and root not in (root / name).resolve().parents]
    report.check("no locked link to a folder outside the project", f"its files would not be locked, copy them instead: {', '.join(links)}" if links else "")

    script = values.get("完成檢查", "").split(" ")[0]
    report.check("the completion check is a locked file", "" if script in locked else f"{script or 'it'} must be the path of a file that the run may not change, such as .goal/check-done.sh")
    command = values.get("工具正常", "")
    if command:
        report.check("the verification tool is a locked file", "" if any(mentions(command, name) for name in locked) else "the command must name its script, and the run may not change that script. Put `npm test` or `make` in a script under .goal/tools")
    # A checking script inside a folder that the run may change would let it pass by editing that script.
    text = checking_text(root, [command, values.get("完成檢查", "")], locked)
    folders = {parent.as_posix() for name in free for parent in Path(name).parents} - {"."}
    unclear = {name for name in free if name not in may and (mentions(text, name) or JUDGE.search(name) and not any(is_under(name, [entry]) and JUDGE.search(entry) for entry in may))}
    for name in may:
        if (root / name).is_dir() and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-]|[/.][\w.])", text):
            report.remind(f"the checks use the folder {name}, which the run may change: it could empty the tests in there")
    unclear |= {name for name in folders if "/" in name and name not in may and is_under(name, may) and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-]|[/.][\w.])", text)}
    report.check("no file that judges the work is open by accident",
                 f"put each under 可以修改的檔案 by its own path (part of the work) or under 其中不可修改的檔案 (part of the check): {', '.join(sorted(unclear)[:40])}{' and more' if len(unclear) > 40 else ''}" if unclear else "")
    return locked


def check_commands(report, root, values, operations, timeout):
    """The verification tool passes on what works, fails on what is broken, and the work is not done yet."""
    message = values.get("壞版本的失敗訊息")
    if "工具正常" in values:
        code, output = run("工具正常", values["工具正常"], root, timeout)
        problem = "" if code == 0 else f"must pass on what works today; {ending(code, output)}"
        if not problem and message and message in output:
            problem = f"it prints the failure message too, so that message proves nothing: {message}"
        report.check("the verification tool passes on what works", problem)
    if "壞版本" in values and message:
        code, output = run("壞版本", values["壞版本"], root, timeout)
        problem = "it passed, so the tool does not see the fault" if code == 0 else ""
        if not problem and (code is None or message not in output):
            problem = f"it failed for another reason than {message!r}; {ending(code, output)}"
        report.check("the verification tool catches the broken version", problem)
    if "完成檢查" in values:
        code, output = run("完成檢查", values["完成檢查"], root, timeout)
        results = results_of(output)
        problem = "it passes before the work has started, so it does not check the work" if code == 0 else ""
        if not problem and (code is None or all(results.values())):
            problem = f"it must end by itself and print a FAIL line; {ending(code, output)}"
        report.check("the completion check fails before the work", problem)
        for row in operations or []:
            item = row["完成檢查的項目"]
            if not is_blank(item):
                report.check(f"the completion check covers: {row['操作']}", "" if item in results else f"it printed no PASS or FAIL line named {item!r}, only {', '.join(map(repr, results)) or 'none at all'}")


def incomplete(output, operations):
    """Why the output of the completion check does not say that everything passed."""
    results = results_of(output)
    failed = [name for name, passed in results.items() if not passed]
    missing = [row["完成檢查的項目"] for row in operations or [] if row["完成檢查的項目"] not in results]
    if failed or missing:
        return "; ".join(filter(None, [f"FAIL: {', '.join(failed)}" if failed else "", f"no PASS line for {', '.join(missing)}" if missing else ""]))
    return "" if re.search(r"^ALL PASS\s*$", output, flags=re.M) else "no line that says ALL PASS"


def check_passed_once(report, root, value, operations):
    """The saved output of the completion check on a throwaway version of the work."""
    if value == NONE:
        report.remind("nobody has seen the completion check pass, so the run may be asked for something impossible")
        return
    problem = evidence_problem(root, value) or ("name one file" if len(listed(value)) != 1 else "")
    if not problem:
        problem = incomplete((root / listed(value)[0]).read_text("utf-8", "replace"), operations)
    report.check("the completion check can pass", f"{value}: {problem}" if problem else "")


def prepare(root, no_run, timeout):
    report, brief = Report("BLOCK"), root / ".goal/brief.md"
    if not brief.is_file():
        print(f"BLOCK   {brief} does not exist: copy {Path(__file__).resolve().parents[1] / 'assets/brief.md'} there and fill it in\nNOT READY")
        return 1
    for name in (LOCK, START):
        if (root / name).exists():
            (root / name).unlink()

    text = without_comments(brief.read_text(encoding="utf-8"))
    parts, twice = sections(text)
    report.check("every heading occurs once", f"twice: {', '.join(twice)}" if twice else "")
    values, tables = check_brief(report, root, parts)
    operations = tables.get("使用者會做的操作")
    left = [str(number) for number, line in enumerate(text.splitlines(), 1) if BLANK in line]
    report.check("nothing is left to fill in", f"line {', '.join(left)}" if left else "")
    top = git(root, "rev-parse", "--show-toplevel").strip()
    report.check("at the top of the git project", "" if top and Path(top).resolve() == root else f"move .goal to {top or 'a git project'} and start there, or files outside this folder would not be locked")
    branch = git(root, "branch", "--show-current").strip()
    report.check("on a branch of its own", "" if branch and branch not in SHARED_BRANCHES else f"start from a new branch, not {branch or 'a detached or missing one'}")
    if "可以通過的證據" in values:
        check_passed_once(report, root, values["可以通過的證據"], operations)
    locked = check_lock(report, root, values)

    if no_run:
        report.check("the commands were run", "left out by --no-run")
    else:
        check_commands(report, root, values, operations, timeout)
        moved = changes(locked, locked_files(root, values)[0])
        report.check("the checks leave the locked files alone", f"{moved}. Write to .goal/tmp instead" if moved else "")

    for row in tables.get("留給人的檢查") or []:
        report.remind(f"left to a person: {row['項目']}. Could the agent really not check it?")
    if NONE in (values.get("找漏項的模型"), values.get("找漏項的結果")):
        report.remind("nobody else looked for operations that the list forgot, and this script cannot tell")
    elif "找漏項的結果" in values and evidence_problem(root, values["找漏項的結果"]):
        report.remind(f"找漏項的結果 is not a readable file: {values['找漏項的結果']}")
    # Not in FIELDS, which blocks: a brief from before this section existed has to stay usable.
    outside = dict(fields(parts.get("外部檢查", ""))).get("外部檢查的結果") or NONE
    if outside == NONE:
        report.remind("no other AI looked for wrong products that the completion check accepts")
    elif problem := evidence_problem(root, outside):
        report.remind(f"外部檢查的結果: {problem}")

    if report.failed:
        print(f"NOT READY: {report.failed} to fix. What the commands printed is in .goal/tmp/output-*.txt")
        return 1
    lock = root / LOCK
    lock.write_text("".join(f"{digest}  {json.dumps(name)}\n" for name, digest in locked.items()), "utf-8")
    turns = re.match(r"\d+", values["回合上限"])[0]
    finish = f"python3 {shlex.quote(str(Path(__file__).resolve()))} --root {shlex.quote(str(root))} --timeout {timeout:g} --finish {sha256(lock)}"
    goal = (f"/goal 依 .goal/brief.md 完成任務。達成條件：最後一次改動之後，在對話中執行 {finish}，完整輸出的最後一行是 DONE、結束碼為 0。"
            f"滿 {turns} 回合仍未達成就停下，並寫明原因。")
    (root / START).write_text(goal + "\n", encoding="utf-8")
    print(f"READY. {len(locked)} files are locked. The run may change only: {values['可以修改的檔案']}. Paid calls allowed in all: {values['付費呼叫上限']}.")
    print(f"Open Claude Code in {root} and paste this line, also in {START}:\n\n{goal}")
    return 0


def finish(root, expected, timeout):
    report, lock = Report("FAIL"), root / LOCK
    is_same = lock.is_file() and sha256(lock) == expected
    report.check("the lock is the one the run started with", "" if is_same else f"{LOCK} is missing or was changed")
    if is_same:
        before = {json.loads(name): digest for digest, name in (line.split("  ", 1) for line in lock.read_text("utf-8").splitlines())}
        # The brief is locked too. When it was changed, that shows here before its content is used.
        problem = "" if before.get(".goal/brief.md") == sha256(root / ".goal/brief.md") else "changed: .goal/brief.md"
        parts, _ = sections(without_comments((root / ".goal/brief.md").read_text(encoding="utf-8")))
        values = {name: value for section in FIELDS for name, value in fields(parts.get(section, ""))}
        report.check("only what the brief allows was changed", problem or changes(before, locked_files(root, values)[0]))
        if not report.failed:
            code, output = run("完成檢查", values["完成檢查"], root, timeout)
            print(output.rstrip("\n"))
            operations = table(parts.get("使用者會做的操作", ""), TABLES["使用者會做的操作"][0])[0]
            report.check("the completion check passes", incomplete(output, operations) or ("" if code == 0 else ending(code, output)))
            report.check("the check changed no locked file", changes(before, locked_files(root, values)[0]))
    print("NOT DONE" if report.failed else "DONE")
    return bool(report.failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="the project (default: the current folder)")
    parser.add_argument("--no-run", action="store_true", help="check only what is written; never ends in READY")
    parser.add_argument("--finish", metavar="SHA256", help="decide whether the run is done; the /goal line holds the value")
    parser.add_argument("--timeout", type=float, default=600, help="seconds for each command (default: 600)")
    args = parser.parse_args()
    # So that a stopped preflight also stops the command it runs.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    root = args.root.resolve()
    return finish(root, args.finish, args.timeout) if args.finish else prepare(root, args.no_run, args.timeout)


if __name__ == "__main__":
    sys.exit(main())
