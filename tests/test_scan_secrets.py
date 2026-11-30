"""Tests for secure-ai-development-gate/scripts/scan-secrets.sh.

The script runs before content is shown to an AI. It must scan the target's
current files, including uncommitted ones and directories outside any
repository. When the target is the root of a repository with commits, it must
also scan the git history, because an AI given the repository can read it.
It must not send candidate secrets out for verification, and it must not let
the target switch rules off: its own .gitleaks.toml, gitleaks:allow and
trufflehog:ignore comments, and a .gitleaksignore in the directory the script
runs from are ignored; a .gitleaksignore in the target root makes the result
NEEDS_REVIEW.
"""
from __future__ import annotations

import os
import secrets
import shutil
import string
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'secure-ai-development-gate' / 'scripts' / 'scan-secrets.sh'
SYSTEM_PATH = '/usr/bin:/bin'
GIT_ENV = {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull}
GITLEAKS_FLAGS = ('--redact', '--ignore-gitleaks-allow', '--config', '--gitleaks-ignore-path')
TRUFFLEHOG_FLAGS = ('--no-verification', '--no-ignore-tag')

# A scanner stub. It logs its arguments and answers `--help` with the lines
# the script looks for: gitleaks subcommands, the gitleaks flag
# --ignore-gitleaks-allow and the trufflehog flag --no-ignore-tag.
# STUB_NO_DIR / STUB_NO_IGNORE_ALLOW / STUB_NO_IGNORE_TAG leave them out, as
# older versions do.
# STUB_RC / STUB_OUTPUT apply to every scan; STUB_RC_GIT / STUB_OUTPUT_GIT,
# when set, replace them for the `git` subcommand (the history scan).
STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "$STUB_LOG"
if [ "$1" = "--help" ]; then
  printf 'Available Commands:\\n'
  if [ -z "$STUB_NO_DIR" ]; then
    printf '  dir         scan directories or files\\n'
    printf '  git         scan git repositories\\n'
  fi
  printf '  detect      detect secrets in code\\n'
  if [ -z "$STUB_NO_IGNORE_ALLOW" ]; then
    printf '      --ignore-gitleaks-allow         ignore gitleaks:allow comments\\n'
  fi
  if [ -z "$STUB_NO_IGNORE_TAG" ]; then
    printf "      --[no-]no-ignore-tag  Report results even if the line has a 'trufflehog:ignore' comment.\\n"
  fi
  exit 0
fi
rc="${STUB_RC:-0}"
out="$STUB_OUTPUT"
if [ "$1" = "git" ]; then
  if [ -n "$STUB_RC_GIT" ]; then rc="$STUB_RC_GIT"; fi
  if [ -n "$STUB_OUTPUT_GIT" ]; then out="$STUB_OUTPUT_GIT"; fi
fi
if [ -n "$out" ]; then printf '%s\\n' "$out"; fi
exit "$rc"
"""


def fake_github_token() -> str:
    alphabet = string.ascii_letters + string.digits
    return 'ghp_' + ''.join(secrets.choice(alphabet) for _ in range(36))


def git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                   cwd=cwd, check=True, env={**os.environ, **GIT_ENV},
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class ScanSecretsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        self.log = self.tmp / 'calls.log'

    # --- fixtures ---

    def stub(self, name: str):
        path = self.bin / name
        path.write_text(STUB)
        path.chmod(0o755)

    def link(self, name: str):
        real = shutil.which(name)
        if real is None:
            self.skipTest(f'{name} is not installed')
        (self.bin / name).symlink_to(real)

    def plain_dir(self, content: str = 'x\n') -> Path:
        target = self.tmp / 'plain'
        target.mkdir()
        (target / 'config.txt').write_text(content)
        return target

    def git_repo_with_uncommitted(self, content: str = 'x\n') -> Path:
        repo = self.tmp / 'repo'
        repo.mkdir()
        git(repo, 'init', '-q')
        (repo / 'README').write_text('clean\n')
        git(repo, 'add', 'README')
        git(repo, 'commit', '-qm', 'init')
        (repo / 'config.txt').write_text(content)  # never committed
        return repo

    def git_repo_with_history_only(self, content: str) -> Path:
        """The secret is committed, then deleted; objects are packed.

        Packing matters: loose objects in .git/objects can be read by a file
        scan by accident, which would let a missing history scan go unnoticed.
        """
        repo = self.tmp / 'history'
        repo.mkdir()
        git(repo, 'init', '-q')
        (repo / 'config.txt').write_text(content)
        git(repo, 'add', 'config.txt')
        git(repo, 'commit', '-qm', 'add config')
        git(repo, 'rm', '-q', 'config.txt')
        (repo / 'README').write_text('clean\n')
        git(repo, 'add', 'README')
        git(repo, 'commit', '-qm', 'remove config')
        git(repo, 'gc', '-q', '--prune=now')
        loose = [p for p in (repo / '.git' / 'objects').glob('??/*')]
        self.assertEqual(loose, [], 'fixture must not leave loose objects')
        return repo

    def empty_repo(self) -> Path:
        repo = self.tmp / 'empty'
        repo.mkdir()
        git(repo, 'init', '-q')
        (repo / 'config.txt').write_text('x\n')
        return repo

    def worktree(self) -> Path:
        repo = self.git_repo_with_uncommitted()
        wt = self.tmp / 'wt'
        git(repo, 'worktree', 'add', '-q', str(wt))
        self.assertTrue((wt / '.git').is_file())
        return wt

    # --- running ---

    def run_script(self, target: Path, cwd: Path | None = None,
                   **env_extra: str) -> subprocess.CompletedProcess:
        env = {'PATH': f'{self.bin}:{SYSTEM_PATH}', 'HOME': str(self.tmp),
               'STUB_LOG': str(self.log), **GIT_ENV, **env_extra}
        return subprocess.run(['bash', str(SCRIPT), str(target)], env=env, cwd=cwd,
                              capture_output=True, text=True, timeout=180)

    def scan_calls(self) -> list[list[str]]:
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [line.split() for line in lines if line != '--help']

    def assert_rc(self, result: subprocess.CompletedProcess, rc: int):
        self.assertEqual(result.returncode, rc, result.stdout + result.stderr)

    # --- gitleaks: which scans run (stub) ---

    def test_gitleaks_plain_dir_scans_files_only(self):
        self.stub('gitleaks')
        target = self.plain_dir()
        self.assert_rc(self.run_script(target), 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['dir', str(target)])
        for flag in GITLEAKS_FLAGS:
            self.assertIn(flag, call)

    def test_gitleaks_repo_scans_files_and_history(self):
        self.stub('gitleaks')
        target = self.git_repo_with_uncommitted()
        self.assert_rc(self.run_script(target), 0)
        files, history = self.scan_calls()
        self.assertEqual(files[:2], ['dir', str(target)])
        self.assertEqual(history[:2], ['git', str(target)])
        for call in (files, history):
            for flag in GITLEAKS_FLAGS:
                self.assertIn(flag, call)

    def test_gitleaks_worktree_scans_history(self):
        self.stub('gitleaks')
        target = self.worktree()
        self.assert_rc(self.run_script(target), 0)
        self.assertEqual([c[0] for c in self.scan_calls()], ['dir', 'git'])

    def test_gitleaks_empty_repo_skips_history(self):
        self.stub('gitleaks')
        result = self.run_script(self.empty_repo())
        self.assert_rc(result, 0)
        self.assertEqual([c[0] for c in self.scan_calls()], ['dir'])
        self.assertIn('no commits', result.stdout)

    def test_gitleaks_repo_subdirectory_scans_files_only(self):
        self.stub('gitleaks')
        sub = self.git_repo_with_uncommitted() / 'sub'
        sub.mkdir()
        self.assert_rc(self.run_script(sub), 0)
        self.assertEqual([c[0] for c in self.scan_calls()], ['dir'])

    def test_gitleaks_single_file_scans_files_only(self):
        self.stub('gitleaks')
        target = self.git_repo_with_uncommitted() / 'config.txt'
        self.assert_rc(self.run_script(target), 0)
        self.assertEqual([c[:2] for c in self.scan_calls()], [['dir', str(target)]])

    def test_old_gitleaks_uses_detect(self):
        self.stub('gitleaks')
        target = self.git_repo_with_uncommitted()
        self.assert_rc(self.run_script(target, STUB_NO_DIR='1'), 0)
        files, history = self.scan_calls()
        self.assertEqual(files[0], 'detect')
        self.assertIn('--no-git', files)
        self.assertEqual(history[0], 'detect')
        self.assertNotIn('--no-git', history)
        for call in (files, history):
            self.assertEqual(call[call.index('--source') + 1], str(target))
            for flag in GITLEAKS_FLAGS:
                self.assertIn(flag, call)

    def test_gitleaks_without_ignore_gitleaks_allow_is_an_error(self):
        # gitleaks before 8.18.1 has no --ignore-gitleaks-allow, so a
        # gitleaks:allow comment would hide a line. 8.0.0-8.0.4 also exit 0 on
        # an unknown flag without scanning, so the script must not run them.
        self.stub('gitleaks')
        target = self.plain_dir()
        for no_dir in ('', '1'):
            with self.subTest(no_dir=no_dir):
                self.log.unlink(missing_ok=True)
                result = self.run_script(target, STUB_NO_IGNORE_ALLOW='1', STUB_NO_DIR=no_dir)
                self.assert_rc(result, 3)
                self.assertIn('8.18.1', result.stdout)
                self.assertNotIn('PASS', result.stdout)
                self.assertEqual(self.scan_calls(), [])

    def test_gitleaks_user_config_env_is_respected(self):
        self.stub('gitleaks')
        for var in ('GITLEAKS_CONFIG', 'GITLEAKS_CONFIG_TOML'):
            with self.subTest(var=var):
                self.log.unlink(missing_ok=True)
                target = self.tmp / var
                target.mkdir()
                self.assert_rc(self.run_script(target, **{var: 'set-by-user'}), 0)
                (call,) = self.scan_calls()
                self.assertNotIn('--config', call)

    # --- gitleaks: results (stub) ---

    def test_gitleaks_finding_blocks(self):
        self.stub('gitleaks')
        result = self.run_script(self.plain_dir(), STUB_RC='1')
        self.assert_rc(result, 2)
        self.assertIn('BLOCKED', result.stdout)

    def test_gitleaks_failure_is_an_error(self):
        self.stub('gitleaks')
        self.assert_rc(self.run_script(self.plain_dir(), STUB_RC='126'), 3)

    def test_gitleaks_combined_exit_codes(self):
        cases = [
            # (files rc, history rc, expected script rc)
            ('0', '1', 2),    # history-only finding blocks
            ('0', '126', 3),  # history scan error is an error
            ('1', '126', 2),  # a finding outranks an error
            ('126', '0', 3),
        ]
        self.stub('gitleaks')
        target = self.git_repo_with_uncommitted()
        for files_rc, history_rc, expected in cases:
            with self.subTest(files=files_rc, history=history_rc):
                result = self.run_script(target, STUB_RC=files_rc, STUB_RC_GIT=history_rc)
                self.assert_rc(result, expected)

    def test_unreadable_repository_is_an_error(self):
        self.stub('gitleaks')
        broken_git = self.bin / 'git'
        broken_git.write_text('#!/bin/sh\nexit 128\n')
        broken_git.chmod(0o755)
        target = self.tmp / 'repo'
        target.mkdir()
        (target / '.git').mkdir()
        result = self.run_script(target)
        self.assert_rc(result, 3)
        self.assertEqual([c[0] for c in self.scan_calls()], ['dir'])

    def test_gitleaksignore_in_target_needs_review(self):
        self.stub('gitleaks')
        target = self.plain_dir()
        (target / '.gitleaksignore').write_text('config.txt:github-pat:1\n')
        result = self.run_script(target)
        self.assert_rc(result, 2)
        self.assertIn('NEEDS_REVIEW', result.stdout)
        self.assertIn('.gitleaksignore', result.stdout)

    # --- trufflehog (stub) ---

    def test_trufflehog_plain_dir_scans_files_only(self):
        self.stub('trufflehog')
        target = self.plain_dir()
        self.assert_rc(self.run_script(target), 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['filesystem', str(target)])
        for flag in TRUFFLEHOG_FLAGS:
            self.assertIn(flag, call)

    def test_trufflehog_repo_scans_files_and_history_without_verification(self):
        self.stub('trufflehog')
        target = self.git_repo_with_uncommitted()
        self.assert_rc(self.run_script(target), 0)
        files, history = self.scan_calls()
        self.assertEqual(files[:2], ['filesystem', str(target)])
        self.assertEqual(history[:2], ['git', f'file://{target}'])
        for call in (files, history):
            for flag in TRUFFLEHOG_FLAGS:
                self.assertIn(flag, call)

    def test_trufflehog_empty_repo_skips_history(self):
        self.stub('trufflehog')
        result = self.run_script(self.empty_repo())
        self.assert_rc(result, 0)
        self.assertEqual([c[0] for c in self.scan_calls()], ['filesystem'])

    def test_old_trufflehog_without_no_ignore_tag_is_an_error(self):
        # Without --no-ignore-tag (trufflehog before 3.97.5) a trufflehog:ignore
        # comment hides a line, so the scan cannot clear content.
        self.stub('trufflehog')
        result = self.run_script(self.plain_dir(), STUB_NO_IGNORE_TAG='1')
        self.assert_rc(result, 3)
        self.assertIn('3.97.5', result.stdout)
        self.assertEqual(self.scan_calls(), [])

    def test_trufflehog_finding_blocks(self):
        self.stub('trufflehog')
        result = self.run_script(self.plain_dir(), STUB_OUTPUT='{"DetectorName":"Github"}')
        self.assert_rc(result, 2)
        self.assertIn('BLOCKED', result.stdout)

    def test_trufflehog_history_finding_blocks(self):
        self.stub('trufflehog')
        result = self.run_script(self.git_repo_with_uncommitted(),
                                 STUB_OUTPUT_GIT='{"DetectorName":"Github"}')
        self.assert_rc(result, 2)
        self.assertIn('BLOCKED', result.stdout)

    def test_trufflehog_history_failure_is_an_error(self):
        self.stub('trufflehog')
        self.assert_rc(self.run_script(self.git_repo_with_uncommitted(), STUB_RC_GIT='1'), 3)

    # --- real scanners (skipped when not installed) ---

    def assert_blocked_without_leaking(self, target: Path, token: str):
        result = self.run_script(target)
        self.assert_rc(result, 2)
        self.assertNotIn(token, result.stdout + result.stderr)

    def test_real_gitleaks_finds_uncommitted_and_non_git_secrets(self):
        self.link('gitleaks')
        token = fake_github_token()
        for target in (self.plain_dir(f'github_token = {token}\n'),
                       self.git_repo_with_uncommitted(f'github_token = {token}\n')):
            with self.subTest(target=target.name):
                self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_finds_history_only_secret(self):
        self.link('gitleaks')
        token = fake_github_token()
        self.assert_blocked_without_leaking(
            self.git_repo_with_history_only(f'github_token = {token}\n'), token)

    def test_real_gitleaks_ignores_target_allowlists(self):
        self.link('gitleaks')
        token = fake_github_token()
        config = self.plain_dir(f'github_token = {token}\n')
        (config / '.gitleaks.toml').write_text(
            "[extend]\nuseDefault = true\n[allowlist]\npaths = ['''.*''']\n")
        inline = self.tmp / 'inline'
        inline.mkdir()
        (inline / 'config.txt').write_text(f'github_token = {token} # gitleaks:allow\n')
        for target in (config, inline):
            with self.subTest(target=target.name):
                self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_ignores_gitleaksignore_in_working_directory(self):
        # Running from a repository root on a subdirectory must not let the
        # repository's own .gitleaksignore hide findings in that subdirectory.
        self.link('gitleaks')
        token = fake_github_token()
        target = self.plain_dir(f'github_token = {token}\n')
        (self.tmp / '.gitleaksignore').write_text(
            f'{target}/config.txt:github-pat:1\nplain/config.txt:github-pat:1\n')
        for arg in (target, Path('plain')):
            with self.subTest(target=str(arg)):
                result = self.run_script(arg, cwd=self.tmp)
                self.assert_rc(result, 2)
                self.assertNotIn(token, result.stdout + result.stderr)

    def test_real_gitleaks_passes_clean_repo(self):
        self.link('gitleaks')
        result = self.run_script(self.git_repo_with_uncommitted('nothing secret here\n'))
        self.assert_rc(result, 0)

    def test_real_trufflehog_finds_uncommitted_and_non_git_secrets(self):
        self.link('trufflehog')
        token = fake_github_token()
        for target in (self.plain_dir(f'github_token = {token}\n'),
                       self.git_repo_with_uncommitted(f'github_token = {token}\n')):
            with self.subTest(target=target.name):
                self.assert_blocked_without_leaking(target, token)

    def test_real_trufflehog_finds_history_only_secret(self):
        self.link('trufflehog')
        token = fake_github_token()
        self.assert_blocked_without_leaking(
            self.git_repo_with_history_only(f'github_token = {token}\n'), token)

    def test_real_trufflehog_ignores_ignore_comments(self):
        self.link('trufflehog')
        token = fake_github_token()
        line = f'github_token = {token} # trufflehog:ignore\n'
        for target in (self.plain_dir(line), self.git_repo_with_history_only(line)):
            with self.subTest(target=target.name):
                self.assert_blocked_without_leaking(target, token)

    def test_real_trufflehog_passes_clean_repo(self):
        self.link('trufflehog')
        result = self.run_script(self.git_repo_with_uncommitted('nothing secret here\n'))
        self.assert_rc(result, 0)


if __name__ == '__main__':
    unittest.main()
