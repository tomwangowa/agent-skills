"""One disposable place to drive the plugin in: its own Claude Code settings, store, git project and API.

Nothing here reads or writes ~/.claude, and the clipboard command is replaced, so the person's own is left alone.
"""
import json
import os
import pathlib
import subprocess
import time

import pexpect
import pyte

from fake_api import FakeApi

PLUGIN = pathlib.Path(__file__).resolve().parents[4]
START_WAIT = 40


class World:
    def __init__(self, folder, plugin=PLUGIN, fullscreen=False):
        self.folder = pathlib.Path(folder).resolve()
        self.plugin = pathlib.Path(plugin).resolve()
        self.config = self.folder / "config"
        self.project = self.folder / "project"
        self.worktree = self.folder / "worktree"
        self.clipboard = self.folder / "clipboard.txt"
        self.terms = []
        self.remarks = []
        self.config.mkdir(parents=True)
        self.project.mkdir()
        self._git("init", "-q", "-b", "main")
        self._git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-m", "start")
        self._git("worktree", "add", "-q", str(self.worktree), "-b", "other")
        trusted = {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}
        (self.config / ".claude.json").write_text(json.dumps({
            "hasCompletedOnboarding": True, "theme": "dark", "numStartups": 5,
            "customApiKeyResponses": {"approved": ["local-fake-key"], "rejected": []},
            "projects": {str(self.project): trusted, str(self.worktree): trusted},
        }))
        if fullscreen:
            (self.config / "settings.json").write_text(json.dumps({"tui": "fullscreen"}))
        tools = self.folder / "bin"
        tools.mkdir()
        (tools / "pbcopy").write_text(f"#!/bin/sh\ncat > '{self.clipboard}.new' && mv '{self.clipboard}.new' '{self.clipboard}'\n")
        (tools / "pbcopy").chmod(0o755)
        self.api = FakeApi()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "TMUX"))}
        self.env.update(
            CLAUDE_CONFIG_DIR=str(self.config), ANTHROPIC_BASE_URL=self.api.url, ANTHROPIC_API_KEY="local-fake-key",
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_AUTOUPDATER="1",
            PATH=f"{tools}:{self.env['PATH']}", TERM="xterm-256color", COLORTERM="truecolor",
        )

    def _git(self, *args):
        subprocess.run(["git", "-C", str(self.project), *args], check=True, capture_output=True)

    def start(self, folder=None, cols=100, rows=45):
        term = Term(self, folder or self.project, cols, rows)
        self.terms.append(term)
        return term

    def notes(self):
        """What the plugin has stored: {key: text}."""
        files = list((self.config / "plugins" / "store").glob("attention-mod_*.json"))
        return json.loads(files[0].read_text()) if files else {}

    def close(self):
        for term in self.terms:
            term.process.terminate(force=True)
        self.api.close()


class Term:
    """A real `claude` process in a pseudo-terminal, with the screen it has drawn."""

    def __init__(self, world, folder, cols, rows):
        self.world = world
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.process = pexpect.spawn("claude", ["--plugin-dir", str(world.plugin)], cwd=str(folder), env=world.env, dimensions=(rows, cols))

    def _read(self, seconds):
        end = time.monotonic() + seconds
        while True:
            try:
                self.stream.feed(self.process.read_nonblocking(65536, 0.02))
            except pexpect.TIMEOUT:
                pass
            except pexpect.EOF:
                return
            if time.monotonic() >= end:
                return

    def wait(self, seconds):
        """Lets time pass with every session of this world still being read, so none of them blocks on a full pipe."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for term in self.world.terms:
                term._read(0.02)

    def until(self, condition, limit=8):
        """Seconds until `condition(screen text)` holds, or None after `limit`."""
        start = time.monotonic()
        while time.monotonic() - start < limit:
            self.wait(0.05)
            if condition(self.text()):
                return round(time.monotonic() - start, 2)
        return None

    def text(self):
        return "\n".join(line.rstrip() for line in self.screen.display).strip("\n")

    def keys(self, keys, wait=0.1):
        self.process.send(keys)
        self.wait(wait)

    def find(self, needle):
        """Column and row (from 0) of `needle`. A wide character fills two columns, the second one empty."""
        for y in range(self.screen.lines):
            cells = [self.screen.buffer[y][x].data for x in range(self.screen.columns)]
            at = "".join(cells).find(needle)
            if at < 0:
                continue
            seen = 0
            for x, cell in enumerate(cells):
                if cell and seen >= at:
                    return x, y
                seen += len(cell)
        return None

    def color(self, needle):
        x, y = self.find(needle)
        return self.screen.buffer[y][x].fg

    def click(self, needle, right=1):
        """Clicks `right` columns after the start of `needle`. Two quick clicks would select a word, so this waits first."""
        self.wait(0.6)
        place = self.find(needle)
        if place is None:
            raise AssertionError(f"not on screen: {needle}\n{self.text()}")
        x, y = place[0] + right + 1, place[1] + 1
        self.process.send(f"\x1b[<0;{x};{y}M")
        self.wait(0.05)
        self.process.send(f"\x1b[<0;{x};{y}m")
        self.wait(0.3)

    def open_page(self, page):
        if self.until(lambda s: "❯" in s and "mode on" in s, START_WAIT) is None:
            raise AssertionError(f"Claude Code did not start\n{self.text()}")
        self.keys(f"/attention {page}", 0.5)
        self.keys("\r")
        if self.until(lambda s: "你到底在忙什麼" in s and "●" in s, 15) is None:
            raise AssertionError(f"the panel did not open\n{self.text()}")

    def open_notes(self):
        self.open_page(4)
        self.until(lambda s: "筆記:" in s or "讀取失敗" in s, 10)
        if "讀取失敗" in self.text():
            # On a busy machine git can take longer than the plugin waits. A person would press the button, so this does.
            self.world.remarks.append("the first read failed, as git was too slow, and 重試 was pressed")
            self.click("[ 重試 ]", 3)
        if self.until(lambda s: "筆記:" in s, 10) is None:
            raise AssertionError(f"the note was not read\n{self.text()}")

    def focus_note(self):
        """A click puts the cursor where it lands, so End follows: what is typed next goes behind the text."""
        self.click("筆記:", 8)
        self.keys("\x05")

    def leave(self):
        """Quits as a person does: back to the prompt, then /exit."""
        self.keys("\x1b", 0.4)
        self.click("❯", 3)
        self.keys("/exit", 0.5)
        self.keys("\r")
        end = time.monotonic() + 10
        while self.process.isalive() and time.monotonic() < end:
            self.wait(0.1)
        if self.process.isalive():
            return False
        self.world.terms.remove(self)
        return True
