"""Shared fixtures for the team-task tests: throwaway repos, fake agents, an in-process CLI."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'team-task/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def find_gitleaks():
    path = shutil.which('gitleaks') or os.environ.get('GITLEAKS_BIN')
    return path if path and os.path.isfile(path) and os.access(path, os.X_OK) else None


GITLEAKS = find_gitleaks()  # looked up before any test narrows PATH
GIT = shutil.which('git')
# Assembled at run time so that this file never contains a token-shaped literal.
FAKE_SECRET = 'ghp_' + 'aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zA3bC6'

BRIEF = {
    'title': 'Demo task', 'goal': 'Add a feature', 'acceptance': ['It works'],
    'off_limits': [], 'test_command': 'true', 'exclude': [], 'omp_files': ['app.py'],
    'codex_model': 'gpt-6.2-sol', 'codex_effort': 'medium', 'omp_model': 'demo/demo-model',
}


class RepoCase(unittest.TestCase):
    """A committed repo on branch `work`, a PATH without real agents, and cwd inside the repo."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.repo = self.temp / 'repo'
        self.repo.mkdir()
        self.bin = self.temp / 'bin'
        self.bin.mkdir()
        (self.bin / 'git').symlink_to(GIT)
        if GITLEAKS:
            (self.bin / 'gitleaks').symlink_to(GITLEAKS)
        # Present but idle. Tests that call an agent or the scanner bring their own.
        for name in ('codex', 'omp', *(() if GITLEAKS else ('gitleaks',))):
            (self.bin / name).write_text('#!/bin/sh\nexit 0\n')
            (self.bin / name).chmod(0o755)
        self.home = self.temp / 'home'
        self.home.mkdir()
        # A handed-over folder outlives the command, so keep it inside what this test removes.
        (self.temp / 'scratch').mkdir()
        scratch = mock.patch.object(tempfile, 'tempdir', str(self.temp / 'scratch'))
        scratch.start()
        self.addCleanup(scratch.stop)
        self.codex_home = self.temp / 'codex-home'
        self.codex_home.mkdir()
        env = {'PATH': f'{self.bin}:/usr/bin:/bin', 'HOME': str(self.home),
               'TEAM_TASK_CODEX_HOME': str(self.codex_home), 'GIT_CONFIG_NOSYSTEM': '1',
               'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.com',
               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.com'}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git('init', '-q', '-b', 'main')
        self.write('app.py', 'print("hi")\n')
        self.write('.gitignore', 'ignored.txt\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'base')
        self.git('checkout', '-qb', 'work')
        self.enter(self.repo)

    def enter(self, path):
        os.chdir(path)
        self.addCleanup(os.chdir, ROOT)  # the previous folder may be gone by then

    def git(self, *args, cwd=None):
        done = subprocess.run(['git', *args], cwd=cwd or self.repo, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def write(self, name, text, root=None):
        path = (root or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text) if isinstance(text, bytes) else path.write_text(text, encoding='utf-8')
        return path

    def cli(self, *args):
        """Run the CLI in-process; return (exit code, stdout, stderr)."""
        import team_task
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = team_task.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args):
        code, out, err = self.cli(*args)
        self.assertEqual(code, 0, f'{args}: {out}{err}')
        return out

    def refused(self, code, *args):
        got, out, err = self.cli(*args)
        self.assertEqual(got, code, f'{args}: {out}{err}')
        self.assertNotIn('Traceback', err)
        return out + err

    def uninstall(self, *names):
        for name in names:
            (self.bin / name).unlink()

    def brief(self, **changes):
        return self.write('brief.json', json.dumps({**BRIEF, **changes}), root=self.temp)

    def start(self, **changes):
        self.ok('start', '--brief', self.brief(**changes))
        return self.record()

    def record(self, root=None):
        found = sorted(((root or self.repo) / '.team-task').glob('*/state.json'))
        self.assertTrue(found, 'no record was created')
        return found[-1].parent

    def state(self):
        return json.loads((self.record() / 'state.json').read_text(encoding='utf-8'))
