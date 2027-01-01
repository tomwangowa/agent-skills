#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pexpect==4.9.0", "pyte==0.8.2"]
# ///
"""Drives attention-mod in real Claude Code sessions and says what held. Exits 0 only when every check passed.

    verify.py doctor
    verify.py run [edit enter repeat share copy pages dock] [--plugin DIR] [--evidence DIR]
    verify.py real-haiku      one paid model call: ask the person first
"""
import argparse
import concurrent.futures
import json
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile
import traceback

from fake_api import note_of, system_of
from world import PLUGIN, World


class Report:
    def __init__(self, name, folder):
        self.name, self.folder, self.lines, self.failed, self.shots = name, folder, [], 0, 0

    def check(self, what, held, detail=""):
        self.failed += not held
        self.lines.append(f"{'PASS' if held else 'FAIL'}  {self.name}: {what}{'' if held or not detail else f'  [{detail}]'}")
        return held

    def shot(self, term, what):
        self.shots += 1
        (self.folder / f"{self.shots}-{what}.txt").write_text(term.text() + "\n\nstore: " + json.dumps(term.world.notes(), ensure_ascii=False) + "\n")


def values(world):
    return list(world.notes().values())


def stored(term, *texts):
    """Whether the store comes to hold exactly these texts."""
    return term.until(lambda _: sorted(values(term.world)) == sorted(texts), 5) is not None


def edit(world, report):
    term = world.start()
    term.open_notes()
    term.focus_note()
    term.keys("one")
    report.check("a note left alone is saved", stored(term, "one"), values(world))
    term.keys("\r", 0.5)
    report.check("Enter leaves the note in the field", "筆記: one" in term.text())
    term.keys(" two")
    report.check("typing on after Enter adds to the note", stored(term, "one two"), values(world))
    report.shot(term, "after-enter")
    term.keys("\rthree")
    report.check("typing in the same moment as Enter adds to the note", stored(term, "one twothree"), values(world))
    term.keys("\r\r", 1.5)
    report.check("a double Enter keeps the note", stored(term, "one twothree") and "筆記: one twothree" in term.text(), values(world))
    term.keys("\\", 0.2)
    term.keys("\r", 0.2)
    term.keys("z")
    report.check("a backslash and Enter start a new line", stored(term, "one twothree\nz"), values(world))
    for _ in "one twothree\nz":
        term.keys("\x7f", 0.03)
    report.check("an emptied note is removed from the store", stored(term), values(world))
    report.shot(term, "emptied")
    term.keys("again\r", 1)
    term.keys("\x15")
    report.check("a note cleared in one stroke after such a burst is removed too", stored(term), values(world))


def enter(world, report):
    """Enter at any moment between two drawings. A field left empty about one time in thirty got past a few tries by hand."""
    term, pick, wanted, presses = world.start(), random.Random(7), "", 0
    term.open_notes()
    term.focus_note()
    for batch in range(5):
        for _ in range(28):
            letter = pick.choice("abcdefghijklmnopqrstuvwxyz")
            wanted += letter
            presses += 1
            term.keys(letter, pick.uniform(0, 0.12))
            term.keys("\r", pick.uniform(0, 0.25))
        if not stored(term, wanted):
            break
    report.check(f"{presses} presses of Enter between letters lose none", stored(term, wanted), f"typed {wanted}, stored {values(world)}")
    report.shot(term, "many-enters")


def repeat(world, report):
    """Enter held down, pressed twice, or followed at once by keys that look like the start of the note."""
    term, pick, wanted = world.start(), random.Random(11), "one two"
    term.open_notes()
    term.focus_note()
    term.keys(wanted)
    stored(term, wanted)
    ms = lambda low, high: pick.uniform(low, high) / 1000

    def held():
        for _ in range(12):
            term.keys("\r", 0.033)
        return ""

    def twice():
        term.keys("\r", ms(2, 120))
        term.keys("\r", 0.1)
        return ""

    def then_letters():
        term.keys("\r", ms(2, 30))
        term.keys("o", ms(100, 200))
        term.keys("n", 0.1)
        return "on"

    def then_erase():
        term.keys("\r", ms(2, 30))
        term.keys("x", ms(100, 200))
        term.keys("\x7f", 0.1)
        return ""

    def then_word():
        term.keys("\r", ms(4, 12))
        term.keys("one", 0.1)
        return "one"

    def one_burst():
        term.keys("a\r\rb", 0.1)
        return "ab"

    for name, action, times in (("Enter held down", held, 6), ("Enter twice", twice, 16), ("Enter, then two letters", then_letters, 12),
                                ("Enter, then a letter taken back", then_erase, 12), ("Enter, then a word at once", then_word, 12), ("keys and Enter in one burst", one_burst, 6)):
        wrong = []
        for _ in range(times):
            before, wanted = wanted, wanted + action()
            if not stored(term, wanted):
                got = values(world)
                wrong.append(f"{before!r} -> {got}, wanted {wanted!r}")
                wanted = got[0] if got else ""
                if len(wrong) == 2:
                    break
        report.check(f"{name}, {times} times: the note is right every time", not wrong, f"stopped after {len(wrong)} wrong: {wrong}")
    report.shot(term, "repeats")


def share(world, report):
    a, b = world.start(), world.start(world.worktree)
    a.open_notes()
    b.open_notes()
    a.focus_note()
    a.keys("base", 0)
    report.check("the other worktree is saved to and read within 3 s of the last key", b.until(lambda s: "筆記: base" in s, 3) is not None)
    b.focus_note()
    a.focus_note()
    a.keys(" AAA", 0.02)
    b.keys(" BBB", 0.02)
    a.until(lambda s: "保留我的" in s or "保留我的" in b.text(), 6)
    asked, other = (a, b) if "保留我的" in a.text() else (b, a)
    report.shot(asked, "conflict")
    report.check("a conflict shows both texts and both buttons", all(x in asked.text() for x in ("base AAA", "base BBB", "保留我的", "採用另一份")))
    report.check("only one of the two is asked", "保留我的" not in other.text())
    report.check("both texts are stored while it is open", stored(asked, "base AAA", "base BBB"), values(world))
    folder = world.project if asked is a else world.worktree
    mine, theirs = ("base AAA", "base BBB") if asked is a else ("base BBB", "base AAA")
    asked.keys("\r", 0.3)
    asked.keys("!")
    mine += "!"
    report.check("typing on after Enter during a conflict changes only one's own text", stored(asked, mine, theirs), values(world))
    report.check("/exit ends the session", asked.leave())
    report.check("both texts are still stored after /exit", sorted(values(world)) == sorted([mine, theirs]), values(world))
    again = world.start(folder)
    again.open_notes()
    report.check("the next session asks again", again.until(lambda s: "保留我的" in s and mine in s and theirs in s, 5) is not None)
    report.shot(again, "asked-again")
    again.click("保留我的")
    report.check("keeping mine leaves only that text", stored(again, mine), values(world))
    report.check("the other session shows the text that was kept", other.until(lambda s: f"筆記: {mine}" in s, 4) is not None)
    report.shot(other, "settled")


def copy(world, report):
    term = world.start()
    term.open_notes()
    term.focus_note()
    term.keys("[x] paid 2*3*4", 0.3)
    term.keys("\x1b[13;2u", 0.1)
    term.keys("[ ] call Ann")
    note = "[x] paid 2*3*4\n[ ] call Ann"
    report.check("shift+Enter starts a new line", stored(term, note), values(world))
    report.check("nothing is sent before the button is pressed", not world.api.layouts())
    good = world.api.layout
    for what, layout, message, wanted in (
        ("a full layout is copied", good, "已複製 Markdown", "# Note\n- [x] paid 2*3*4\n- [ ] call Ann"),
        ("a layout with backslashes that do not show is copied", lambda r: good(r).replace("*", "\\*"), "已複製 Markdown", "# Note\n- [x] paid 2\\*3\\*4\n- [ ] call Ann"),
        ("a reply that drops a line copies the note itself", lambda r: "# Note\n- [x] paid 2*3*4", "已複製原文", note),
        ("a reply that checks a box copies the note itself", lambda r: good(r).replace("[ ]", "[x]"), "已複製原文", note),
    ):
        world.api.layout = layout
        world.clipboard.unlink(missing_ok=True)
        term.click("複製為 Markdown", 2)
        said = term.until(lambda s: message in s and world.clipboard.exists(), 8) is not None
        copied = world.clipboard.read_text() if world.clipboard.exists() else None
        report.check(what, said and copied == wanted, repr(copied))
        report.shot(term, "copied")
    sent = world.api.layouts()
    report.check("each press sends the note once, to haiku", len(sent) == 4 and all("haiku" in r["model"] and note_of(r) == note for r in sent), len(sent))
    # The plugin takes Enter from the note's field, so it must still reach a button.
    term.focus_note()
    term.keys("\t", 0.3)
    term.keys("\r")
    report.check("Tab and Enter press the button too", term.until(lambda _: len(world.api.layouts()) == 5, 5) is not None, len(world.api.layouts()))


def pages(world, report):
    version = json.loads((world.plugin / ".claude-plugin" / "plugin.json").read_text())["version"]
    term, narrow = world.start(rows=60), world.start(cols=52)
    term.open_notes()
    report.check("the title shows the version of plugin.json", f"v{version}" in term.text())
    before = term.color("Quick Notes")
    for key, name in (("1", "即時"), ("2", "更多"), ("3", "Theme")):
        term.click("Quick Notes" if key == "1" else "你到底在忙什麼")
        term.keys(key, 0.2)
        report.check(f"{key} opens {name}", term.until(lambda s: f"● {name}" in s, 4) is not None)
        report.shot(term, f"page-{key}")
    term.click("[ 套用到", 3)
    report.check("applying a theme comes back to the Theme page", term.until(lambda s: "● Theme" in s, 10) is not None)
    term.wait(1)
    term.click("你到底在忙什麼")
    term.keys("4")
    report.check("4 opens Notes", term.until(lambda s: "● Notes" in s and "Quick Notes" in s, 6) is not None)
    after = term.color("Quick Notes")
    report.check("the Notes title takes the colour of the applied theme", before != after, f"{before} -> {after}")
    report.shot(term, "themed-notes")
    narrow.open_notes()
    report.check("all four tabs fit in 52 columns", any(all(t in line for t in ("即時", "更多", "Theme", "● Notes")) for line in narrow.text().split("\n")))
    report.shot(narrow, "narrow")


def dock(world, report):
    term = world.start(cols=170)
    term.open_notes()
    place = term.find("Quick Notes")
    report.check("in a wide full-screen terminal the notes are beside the chat", place is not None and place[0] > 60, place)
    term.focus_note()
    term.keys("dock", 0.2)
    term.keys("\r", 0.5)
    term.keys(" note")
    report.check("a note can be written there", stored(term, "dock note"), values(world))
    report.shot(term, "dock")


CHECKS = {"repeat": repeat, "enter": enter, "edit": edit, "share": share, "copy": copy, "pages": pages, "dock": dock}


def run_one(name, plugin, evidence):
    folder = evidence / name
    folder.mkdir()
    report, world = Report(name, folder), None
    # Settings, store and project go; only the evidence stays.
    with tempfile.TemporaryDirectory(prefix="attention-mod-", ignore_cleanup_errors=True) as scratch:
        try:
            world = World(pathlib.Path(scratch) / "w", plugin, fullscreen=name == "dock")
            CHECKS[name](world, report)
        except Exception as error:
            report.check("ran to its end", False, str(error) or type(error).__name__)
            (folder / "error.txt").write_text(traceback.format_exc())
        finally:
            if world:
                report.lines += [f"NOTE  {name}: {remark}" for remark in world.remarks]
                for i, term in enumerate(world.terms):
                    (folder / f"last-screen-{i}.txt").write_text(term.text())
                world.close()
    return report


def doctor(plugin):
    problems = [f"{tool} is not installed" for tool in ("claude", "git", "uv") if not shutil.which(tool)]
    version = "" if problems else subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text())["version"]
    drawn = re.search(r"VERSION = '([^']+)'", (plugin / "hooks" / "meta.js").read_text()).group(1)
    if manifest != drawn:
        problems.append(f"plugin.json says {manifest}, hooks/meta.js says {drawn}")
    print(f"Claude Code: {version}\nplugin: {plugin} {manifest}")
    print("\n".join(problems) or "ready")
    return not problems


def ask_haiku(request):
    """One reply of the real model to the plugin's own request. `claude -p` adds a note about the machine, which the plugin does not send."""
    effort = request.get("output_config", {}).get("effort", "high")
    done = subprocess.run(
        ["claude", "-p", "--model", "haiku", "--effort", effort, "--safe-mode", "--tools", "", "--no-session-persistence", "--output-format", "json", "--system-prompt", system_of(request)],
        input=note_of(request), capture_output=True, text=True, timeout=120, cwd=tempfile.gettempdir())
    return done.stdout


def real_haiku(evidence, note=None):
    """The copy button once, with the reply of the real model: `claude -p` under the person's own login answers for the fake API."""
    note = note or ["出門前", "[x] 付款 3,200 給 Ann", "[ ] 回覆 PR #115", "報告_草稿_最終.md 要改 2*3*4 那段", "1. 先跑測試", "2. 再 commit", "明天 09:30 開會，帶 https://example.com/a_b?c=1"]
    calls, replies = [], []

    def answer(request):
        calls.append(request)
        if len(calls) > 1:
            raise RuntimeError("only one paid call per run")
        raw = ask_haiku(request)
        (folder / "claude-p.json").write_text(raw)
        reply = json.loads(raw)
        replies.append(reply["result"])
        world.api.layout_tokens = reply["usage"]["output_tokens"]
        return replies[-1]

    folder = evidence / "real-haiku"
    folder.mkdir()
    report = Report("real-haiku", folder)
    with tempfile.TemporaryDirectory(prefix="attention-mod-", ignore_cleanup_errors=True) as scratch:
        world = World(pathlib.Path(scratch) / "w")
        try:
            world.api.layout = answer
            term = world.start()
            term.open_notes()
            term.focus_note()
            for i, line in enumerate(note):
                term.keys(("\x1b[13;2u" if i else "") + line, 0.1)
            if report.check("the note is saved as typed", stored(term, "\n".join(note)), values(world)):
                term.click("複製為 Markdown", 2)
                took = term.until(lambda s: world.clipboard.exists() and "已複製" in s, 130)
                report.shot(term, "copied")
                copied = world.clipboard.read_text() if world.clipboard.exists() else ""
                (folder / "clipboard.md").write_text(copied)
                report.check("haiku's layout passed the content check", "已複製 Markdown" in term.text(), copied)
                report.lines.append(f"      {took} s, start of `claude -p` included; model calls: {len(calls)}; {world.api.layout_tokens} output tokens of {calls[0]['max_tokens'] if calls else '?'} allowed\n\nhaiku's reply:\n{''.join(replies)}\n")
        finally:
            world.close()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["doctor", "run", "real-haiku"])
    parser.add_argument("checks", nargs="*", metavar="check", help=f"any of: {' '.join(CHECKS)} (all when left out)")
    parser.add_argument("--plugin", type=pathlib.Path, default=PLUGIN, help="another copy of the plugin, such as an older version")
    parser.add_argument("--evidence", type=pathlib.Path, help="where the screens are kept (a new folder in the temp directory when left out)")
    parser.add_argument("--note", type=pathlib.Path, help="a file with another sample note for real-haiku; its text is sent out")
    args = parser.parse_args()
    unknown = set(args.checks) - set(CHECKS)
    if unknown:
        parser.error(f"unknown check: {' '.join(sorted(unknown))}")
    if args.note and args.command != "real-haiku":
        parser.error("--note is for real-haiku only")
    note = args.note and args.note.read_text().strip("\n").split("\n")
    if note and any(ord(c) < 32 or ord(c) == 127 for line in note for c in line):
        parser.error("the note is typed as keys, so it may not hold tabs or other control characters")
    if not doctor(args.plugin.resolve()):
        return 1
    if args.command == "doctor":
        return 0
    evidence = pathlib.Path(tempfile.mkdtemp(prefix="attention-mod-evidence-", dir=args.evidence))
    if args.command == "real-haiku":
        reports = [real_haiku(evidence, note)]
    else:
        names = args.checks or list(CHECKS)
        # Each check has a world of its own, so they can run side by side. More than four at once made git too slow.
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            reports = list(pool.map(lambda name: run_one(name, args.plugin, evidence), names))
    for report in reports:
        print("\n".join(report.lines))
    failed = sum(report.failed for report in reports)
    print(f"evidence: {evidence}")
    print(f"NOT DONE: {failed} failed" if failed else "ALL PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
