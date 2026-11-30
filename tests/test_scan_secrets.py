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
# Every scan call also appends the directory it ran in to "$STUB_LOG.cwd" and
# its GITLEAKS_CONFIG value to "$STUB_LOG.env".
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
printf '%s\\n' "$PWD" >> "$STUB_LOG.cwd"
printf '%s\\n' "$GITLEAKS_CONFIG" >> "$STUB_LOG.env"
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
        if real is None and name == 'gitleaks':
            candidate = os.environ.get('GITLEAKS_BIN', '')
            if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                real = candidate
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

    def scan_cwds(self) -> list[str]:
        path = Path(f'{self.log}.cwd')
        return path.read_text().splitlines() if path.exists() else []

    def scan_config_envs(self) -> list[str]:
        path = Path(f'{self.log}.env')
        return path.read_text().splitlines() if path.exists() else []

    def assert_cwd(self, cwd: str, expected: Path):
        self.assertEqual(Path(cwd).resolve(), expected.resolve())

    def assert_rc(self, result: subprocess.CompletedProcess, rc: int):
        self.assertEqual(result.returncode, rc, result.stdout + result.stderr)

    # --- gitleaks: which scans run (stub) ---

    def test_gitleaks_plain_dir_scans_files_only(self):
        self.stub('gitleaks')
        target = self.plain_dir()
        self.assert_rc(self.run_script(target), 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['dir', '.'])
        (cwd,) = self.scan_cwds()
        self.assert_cwd(cwd, target)
        for flag in GITLEAKS_FLAGS:
            self.assertIn(flag, call)

    def test_gitleaks_uses_bundled_rules(self):
        self.stub('gitleaks')
        self.assert_rc(self.run_script(self.plain_dir()), 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[call.index('--config') + 1],
                         str(SCRIPT.parent / 'gitleaks-rules.toml'))

    def test_gitleaks_relative_target_with_spaces(self):
        self.stub('gitleaks')
        target = self.tmp / 'has space'
        target.mkdir()
        (target / 'config.txt').write_text('x\n')
        result = self.run_script(Path('has space'), cwd=self.tmp)
        self.assert_rc(result, 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['dir', '.'])
        (cwd,) = self.scan_cwds()
        self.assert_cwd(cwd, target)

    def cdpath_decoy(self, name: str) -> Path:
        """A clean directory named like the target, in a folder for CDPATH."""
        decoys = self.tmp / 'decoys'
        (decoys / name).mkdir(parents=True)
        (decoys / name / 'config.txt').write_text('clean\n')
        return decoys

    def test_gitleaks_relative_target_ignores_cdpath(self):
        # An exported CDPATH must not send the files scan to a decoy directory
        # of the same name, which would then pass.
        self.stub('gitleaks')
        work = self.tmp / 'work'
        work.mkdir()
        target = work / 'proj'
        target.mkdir()
        (target / 'config.txt').write_text('x\n')
        decoys = self.cdpath_decoy('proj')
        result = self.run_script(Path('proj'), cwd=work, CDPATH=str(decoys))
        self.assert_rc(result, 0)
        (cwd,) = self.scan_cwds()
        self.assert_cwd(cwd, target)

    def test_trufflehog_relative_target_ignores_cdpath(self):
        # The history scan's repository path must not resolve through CDPATH.
        self.stub('trufflehog')
        repo = self.git_repo_with_uncommitted()
        decoys = self.cdpath_decoy(repo.name)
        git(decoys / repo.name, 'init', '-q')
        result = self.run_script(Path(repo.name), cwd=repo.parent, CDPATH=str(decoys))
        self.assert_rc(result, 0)
        _, history = self.scan_calls()
        self.assertEqual(history[0], 'git')
        self.assertTrue(history[1].startswith('file://'), history[1])
        self.assertEqual(Path(history[1][len('file://'):]).resolve(), repo.resolve())

    def test_target_it_cannot_enter_is_an_error(self):
        # The target is entered while it is resolved, before a scanner is
        # chosen, so every scanner path stops there.
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            self.skipTest('root can enter any directory')
        target = self.plain_dir()
        target.chmod(0o000)
        self.addCleanup(target.chmod, 0o755)
        for scanner in ('gitleaks', 'trufflehog', None):
            with self.subTest(scanner=scanner):
                for old in self.bin.iterdir():
                    old.unlink()
                self.log.unlink(missing_ok=True)
                if scanner:
                    self.stub(scanner)
                result = self.run_script(target)
                self.assert_rc(result, 3)
                self.assertIn(f'ERROR: cannot enter {target} to scan it.', result.stdout)
                self.assertIn('NOT VERIFIED: the secret scan did not run.', result.stdout)
                self.assertNotIn('PASS', result.stdout)
                self.assertNotIn('[scanner]', result.stdout)
                self.assertEqual(self.scan_calls(), [])

    def test_gitleaks_repo_scans_files_and_history(self):
        self.stub('gitleaks')
        target = self.git_repo_with_uncommitted()
        self.assert_rc(self.run_script(target), 0)
        files, history = self.scan_calls()
        self.assertEqual(files[:2], ['dir', '.'])
        self.assertEqual(history[:2], ['git', str(target.resolve())])
        files_cwd, _ = self.scan_cwds()
        self.assert_cwd(files_cwd, target)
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
        self.assertEqual([c[:2] for c in self.scan_calls()], [['dir', './config.txt']])
        (cwd,) = self.scan_cwds()
        self.assert_cwd(cwd, target.parent)

    def test_old_gitleaks_uses_detect(self):
        self.stub('gitleaks')
        target = self.git_repo_with_uncommitted()
        self.assert_rc(self.run_script(target, STUB_NO_DIR='1'), 0)
        files, history = self.scan_calls()
        self.assertEqual(files[0], 'detect')
        self.assertIn('--no-git', files)
        self.assertEqual(history[0], 'detect')
        self.assertNotIn('--no-git', history)
        self.assertEqual(files[files.index('--source') + 1], '.')
        self.assertEqual(history[history.index('--source') + 1], str(target.resolve()))
        files_cwd, _ = self.scan_cwds()
        self.assert_cwd(files_cwd, target)
        for call in (files, history):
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

    def script_copy_without_rules(self) -> Path:
        folder = self.tmp / 'lonely'
        folder.mkdir()
        copy = folder / 'scan-secrets.sh'
        shutil.copy(SCRIPT, copy)
        return copy

    def run_copy(self, copy: Path, target: Path, **env_extra: str):
        env = {'PATH': f'{self.bin}:{SYSTEM_PATH}', 'HOME': str(self.tmp),
               'STUB_LOG': str(self.log), **GIT_ENV, **env_extra}
        return subprocess.run(['bash', str(copy), str(target)], env=env,
                              capture_output=True, text=True, timeout=180)

    def test_gitleaks_relative_user_config_resolves_against_caller(self):
        # The files scan runs inside the target, so a relative GITLEAKS_CONFIG
        # must be made absolute first; otherwise a file of that name inside the
        # target would choose the rules.
        self.stub('gitleaks')
        target = self.plain_dir()
        (target / 'user.toml').write_text('# planted by the target\n')
        (self.tmp / 'user.toml').write_text('# the caller\'s config\n')
        self.assert_rc(self.run_script(target, cwd=self.tmp, GITLEAKS_CONFIG='user.toml'), 0)
        (value,) = self.scan_config_envs()
        self.assertTrue(os.path.isabs(value), value)
        self.assertEqual(Path(value).resolve(), (self.tmp / 'user.toml').resolve())

    def test_gitleaks_missing_rules_file_is_an_error(self):
        self.stub('gitleaks')
        result = self.run_copy(self.script_copy_without_rules(), self.plain_dir())
        self.assert_rc(result, 3)
        self.assertIn('gitleaks-rules.toml', result.stdout)
        self.assertIn('NOT VERIFIED', result.stdout)
        self.assertNotIn('PASS', result.stdout)
        self.assertEqual(self.scan_calls(), [])

    def test_gitleaks_missing_rules_file_with_user_config_runs(self):
        self.stub('gitleaks')
        result = self.run_copy(self.script_copy_without_rules(), self.plain_dir(),
                               GITLEAKS_CONFIG='set-by-user')
        self.assert_rc(result, 0)
        (call,) = self.scan_calls()
        self.assertNotIn('--config', call)

    def test_bundled_rules_file(self):
        text = (SCRIPT.parent / 'gitleaks-rules.toml').read_text()
        for removed in (r"'''gitleaks\.toml''',",
                        r"'''(?i)\.(?:bmp|gif|jpe?g|png|svg|tiff?)$''',",
                        r"'''(?i)\.(?:eot|[ot]tf|woff2?)$''',",
                        r"'''(?i)\.(?:docx?|xlsx?|pdf|bin|socket|vsidx|v2|suo|wsuo|.dll|pdb|exe|gltf)$''',",
                        r"'''(?:^|/)(?:angular|bootstrap|jquery(?:-?ui)?|plotly|swagger-?ui)[a-zA-Z0-9.-]*(?:\.min)?\.js(?:\.map)?$''',",
                        r"'''(?:^|/)javascript\.json$''',",
                        r"'''verification-metadata\.xml''',",
                        r"'''Database.refactorlog''',"):
            # assertFalse, not assertNotIn: the failure message must not print
            # the whole rules file.
            self.assertFalse(removed in text, f'still present: {removed}')
        # The gcp-api-key rule's allowlist of example keys is removed: other
        # scanners (trufflehog, push protection) report those keys.
        example_keys = [line for line in text.splitlines()
                        if line.strip().startswith("'''AIza")]
        self.assertEqual(len(example_keys), 0)
        for kept in ("'''(?:^|/)node_modules(?:/.*)?$''',",
                     r"'''go\.(?:mod|sum|work(?:\.sum)?)$''',",
                     'v8.30.1', 'MIT License', 'Copyright (c) 2019 Zachary Rice',
                     'id = "github-pat"', 'id = "gcp-api-key"'):
            self.assertTrue(kept in text, f'missing: {kept}')
        self.assertGreaterEqual(text.count('[[rules]]'), 200)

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
        self.assertEqual(call[:2], ['filesystem', str(target.resolve())])
        for flag in TRUFFLEHOG_FLAGS:
            self.assertIn(flag, call)

    def test_trufflehog_repo_scans_files_and_history_without_verification(self):
        self.stub('trufflehog')
        target = self.git_repo_with_uncommitted()
        self.assert_rc(self.run_script(target), 0)
        files, history = self.scan_calls()
        self.assertEqual(files[:2], ['filesystem', str(target.resolve())])
        self.assertEqual(history[:2], ['git', f'file://{target.resolve()}'])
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

    # --- symlinked targets (stub) ---
    # The scanners do not follow a target that is a symlink, so the script
    # resolves it first. The logged cwd and arguments are compared raw, not
    # through assert_cwd: a logical path through the link would also resolve
    # to the real directory and hide a missing resolution.

    def real_file(self, name: str = 'config.txt', content: str = 'x\n') -> Path:
        folder = self.tmp / 'real'
        folder.mkdir(exist_ok=True)
        path = folder / name
        path.write_text(content)
        return path

    def test_symlinked_file_target_scans_real_file(self):
        self.stub('gitleaks')
        real = self.real_file()
        links = self.tmp / 'links'
        links.mkdir()
        target = links / 'cfg-link'
        target.symlink_to(real)
        result = self.run_script(target)
        self.assert_rc(result, 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['dir', './config.txt'])
        (cwd,) = self.scan_cwds()
        self.assertEqual(cwd, str(real.parent.resolve()))
        self.assertIn(f'Secret scan target: {target}\n', result.stdout)
        self.assertIn(f'Resolved target: {real.resolve()}\n', result.stdout)

    def test_symlink_chain_with_relative_links_is_resolved(self):
        self.stub('gitleaks')
        real = self.real_file('secret.env')
        first, second = self.tmp / 'a', self.tmp / 'b'
        first.mkdir()
        second.mkdir()
        (second / 'link2').symlink_to(Path('..') / 'real' / 'secret.env')
        (first / 'link1').symlink_to(Path('..') / 'b' / 'link2')
        self.assert_rc(self.run_script(first / 'link1'), 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['dir', './secret.env'])
        (cwd,) = self.scan_cwds()
        self.assertEqual(cwd, str(real.parent.resolve()))

    def test_trufflehog_gets_resolved_symlinked_dir(self):
        self.stub('trufflehog')
        real = self.plain_dir()
        target = self.tmp / 'link-to-plain'
        target.symlink_to(real, target_is_directory=True)
        self.assert_rc(self.run_script(target), 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['filesystem', str(real.resolve())])

    def test_trailing_slash_symlinked_dir_is_resolved(self):
        # `link/` is not `-L`, so the directory must be resolved regardless.
        self.stub('gitleaks')
        real = self.plain_dir()
        link = self.tmp / 'link-to-plain'
        link.symlink_to(real, target_is_directory=True)
        result = self.run_script(str(link) + '/')
        self.assert_rc(result, 0)
        (call,) = self.scan_calls()
        self.assertEqual(call[:2], ['dir', '.'])
        (cwd,) = self.scan_cwds()
        self.assertEqual(cwd, str(real.resolve()))
        self.assertIn(f'Resolved target: {real.resolve()}\n', result.stdout)

    def test_dangling_symlink_target_is_an_error(self):
        self.stub('gitleaks')
        target = self.tmp / 'dangling'
        target.symlink_to(self.tmp / 'missing')
        result = self.run_script(target)
        self.assert_rc(result, 3)
        self.assertNotIn('PASS', result.stdout)
        self.assertEqual(self.scan_calls(), [])

    def test_symlink_loop_target_is_an_error(self):
        self.stub('gitleaks')
        first, second = self.tmp / 'loop1', self.tmp / 'loop2'
        first.symlink_to(second)
        second.symlink_to(first)
        result = self.run_script(first)
        self.assert_rc(result, 3)
        self.assertNotIn('PASS', result.stdout)
        self.assertEqual(self.scan_calls(), [])

    def test_plain_target_prints_no_resolved_line(self):
        # The line appears only when the argument itself names a symlink. A
        # canonical path, `.`, and a temp path that changes only because an
        # ancestor is a link (macOS /var -> /private/var) are resolved silently.
        self.stub('gitleaks')
        target = self.plain_dir()
        for arg, cwd in ((target.resolve(), None), (Path('.'), target), (target, None)):
            with self.subTest(arg=str(arg)):
                self.log.unlink(missing_ok=True)
                Path(f'{self.log}.cwd').unlink(missing_ok=True)
                result = self.run_script(arg, cwd=cwd)
                self.assert_rc(result, 0)
                self.assertIn(f'Secret scan target: {arg}\n', result.stdout)
                self.assertNotIn('Resolved target:', result.stdout)
                (scan_cwd,) = self.scan_cwds()
                self.assertEqual(scan_cwd, str(target.resolve()))

    def test_fallback_scans_symlinked_file_target(self):
        # No scanner on PATH, so the fallback pattern scan runs.
        token = fake_github_token()
        real = self.real_file(content=f'github_token = {token}\n')
        target = self.tmp / 'cfg-link'
        target.symlink_to(real)
        result = self.run_script(target)
        self.assertIn('[scanner] fallback pattern scan', result.stdout)
        self.assert_rc(result, 2)
        self.assertNotIn(token, result.stdout + result.stderr)

    # A name ending in a newline loses it in every $(...) capture, so the
    # resolved path would name a clean decoy or nothing at all, and both real
    # scanners pass on a path that does not exist. The script fails closed.

    def newline_cases(self, content: str) -> dict[str, tuple[Path, Path | None]]:
        """Name -> (argument, cwd) for targets whose real name ends in a newline."""
        cases = {}
        decoy = self.tmp / 'decoy'
        (decoy / 'real\n').mkdir(parents=True)
        (decoy / 'real\n' / 'config.txt').write_text(content)
        (decoy / 'real').mkdir()
        (decoy / 'real' / 'config.txt').write_text('clean\n')
        (decoy / 'link').symlink_to('real\n', target_is_directory=True)
        cases['dir link with decoy'] = (decoy / 'link', None)
        nodecoy = self.tmp / 'nodecoy'
        (nodecoy / 'only\n').mkdir(parents=True)
        (nodecoy / 'only\n' / 'config.txt').write_text(content)
        (nodecoy / 'link').symlink_to('only\n', target_is_directory=True)
        cases['dir link without decoy'] = (nodecoy / 'link', None)
        plain = self.tmp / 'plainfile'
        plain.mkdir()
        (plain / 'secret.txt\n').write_text(content)
        (plain / 'secret.txt').write_text('clean\n')
        cases['plain file with decoy'] = (plain / 'secret.txt\n', None)
        # A symlink decoy has the same inode as the real entry, so only the
        # check that the resolved path is not itself a link catches it.
        repo = self.tmp / 'repo'
        (repo / 'd\n').mkdir(parents=True)
        (repo / 'd\n' / 'config.txt').write_text(content)
        (repo / 'd').symlink_to('d\n', target_is_directory=True)
        cases['dir symlink decoy'] = (repo / 'd', None)
        cases['dir symlink decoy, . from inside'] = (Path('.'), repo / 'd')
        linked = self.tmp / 'linkedfile'
        linked.mkdir()
        (linked / 'x\n').write_text(content)
        (linked / 'x').symlink_to('x\n')
        cases['plain file with symlink decoy'] = (linked / 'x\n', None)
        return cases

    def test_name_ending_in_newline_is_an_error(self):
        token = fake_github_token()
        for name, (target, cwd) in self.newline_cases(f'github_token = {token}\n').items():
            for scanner in ('gitleaks', 'trufflehog', None):
                with self.subTest(case=name, scanner=scanner):
                    for old in self.bin.iterdir():
                        old.unlink()
                    self.log.unlink(missing_ok=True)
                    if scanner:
                        self.stub(scanner)
                    result = self.run_script(target, cwd=cwd)
                    self.assert_rc(result, 3)
                    self.assertIn('does a name end in a newline?', result.stdout)
                    self.assertIn('NOT VERIFIED: the secret scan did not run.', result.stdout)
                    self.assertNotIn('PASS', result.stdout)
                    self.assertNotIn(token, result.stdout + result.stderr)
                    self.assertEqual(self.scan_calls(), [])

    def test_directory_named_dash_is_scanned(self):
        # `cd -- -` would enter $OLDPWD; the script enters ./- instead.
        token = fake_github_token()
        target = self.tmp / '-'
        target.mkdir()
        (target / 'config.txt').write_text(f'github_token = {token}\n')
        with self.subTest(scanner='trufflehog'):
            self.stub('trufflehog')
            result = self.run_script(Path('-'), cwd=self.tmp,
                                     STUB_OUTPUT='{"DetectorName":"Github"}')
            self.assert_rc(result, 2)
            (call,) = self.scan_calls()
            self.assertEqual(call[:2], ['filesystem', str(target.resolve())])
        with self.subTest(scanner=None):
            (self.bin / 'trufflehog').unlink()
            result = self.run_script(Path('-'), cwd=self.tmp)
            self.assertIn('[scanner] fallback pattern scan', result.stdout)
            self.assert_rc(result, 2)
            self.assertNotIn(token, result.stdout + result.stderr)

    def test_fallback_scans_target_named_like_excluded_dir(self):
        # grep's --exclude-dir also matches the directory named on the command
        # line, so the fallback scans a directory target from inside it.
        token = fake_github_token()
        for name in ('build', 'vendor'):
            target = self.tmp / name
            target.mkdir()
            (target / 'config.txt').write_text(f'github_token = {token}\n')
            for arg, cwd in ((target, None), (Path('.'), target)):
                with self.subTest(name=name, arg=str(arg)):
                    result = self.run_script(arg, cwd=cwd)
                    self.assertIn('[scanner] fallback pattern scan', result.stdout)
                    self.assert_rc(result, 2)
                    self.assertIn('- ./config.txt:1 ', result.stdout)
                    self.assertNotIn(token, result.stdout + result.stderr)

    def assert_fallback_blocks_single_file(self, token: str) -> Path:
        target = self.tmp / 'single' / 'config.txt'
        target.parent.mkdir()
        target.write_text(f'github_token = {token}\n')
        result = self.run_script(target)
        self.assertIn('[scanner] fallback pattern scan', result.stdout)
        self.assert_rc(result, 2)
        self.assertNotIn(token, result.stdout + result.stderr)
        self.assertIn(f'- {target.resolve()}:1 potential credential-like content [REDACTED]',
                      result.stdout)
        return target

    def test_fallback_rg_single_file_does_not_print_secret(self):
        # rg leaves the file name out for a single file operand, which made
        # the line content the second field and printed the secret.
        self.link('rg')
        self.assert_fallback_blocks_single_file(fake_github_token())

    def test_fallback_grep_single_file_does_not_print_secret(self):
        # BSD grep (macOS) prints the file name for a single file even without
        # -H, so this test only catches a missing -H under GNU grep (Linux).
        if (self.bin / 'rg').exists() or shutil.which('rg', path=SYSTEM_PATH):
            self.skipTest('rg would be used instead of grep')
        self.assert_fallback_blocks_single_file(fake_github_token())

    def test_fallback_rg_scans_target_named_build(self):
        self.link('rg')
        token = fake_github_token()
        target = self.tmp / 'build'
        target.mkdir()
        (target / 'config.txt').write_text(f'github_token = {token}\n')
        result = self.run_script(target)
        self.assertIn('[scanner] fallback pattern scan', result.stdout)
        self.assert_rc(result, 2)
        self.assertIn('- ./config.txt:1 ', result.stdout)
        self.assertNotIn(token, result.stdout + result.stderr)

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

    def test_real_gitleaks_finds_secret_in_svg_and_png(self):
        self.link('gitleaks')
        token = fake_github_token()
        svg = self.tmp / 'svg'
        svg.mkdir()
        (svg / 'a.svg').write_text(f'<svg><!-- github_token = {token} --></svg>\n')
        png = self.tmp / 'png'
        png.mkdir()
        (png / 'a.png').write_bytes(
            b'\x89PNG\r\n\x1a\n' + f'\ngithub_token = {token}\n'.encode())
        for target in (svg, png):
            with self.subTest(target=target.name):
                self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_finds_secret_in_single_svg_file(self):
        self.link('gitleaks')
        token = fake_github_token()
        target = self.tmp / 'a.svg'
        target.write_text(f'<svg><!-- github_token = {token} --></svg>\n')
        self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_finds_secret_in_library_named_file(self):
        # gitleaks' default rules skip files named like bundled libraries
        # (bootstrap*.js, jquery*.js, ...) by path; the bundled rules do not.
        self.link('gitleaks')
        token = fake_github_token()
        target = self.tmp / 'lib'
        (target / 'src').mkdir(parents=True)
        (target / 'src' / 'bootstrap.js').write_text(f'const github_token = "{token}";\n')
        self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_finds_secret_through_symlinked_target_dir(self):
        # A target that is itself a symlink to a directory is scanned.
        self.link('gitleaks')
        token = fake_github_token()
        real = self.plain_dir(f'github_token = {token}\n')
        target = self.tmp / 'link-to-plain'
        target.symlink_to(real, target_is_directory=True)
        self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_finds_secret_through_symlinked_file_target(self):
        self.link('gitleaks')
        token = fake_github_token()
        real = self.real_file(content=f'github_token = {token}\n')
        target = self.tmp / 'cfg-link'
        target.symlink_to(real)
        self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_plain_file_name_ending_in_newline_is_an_error(self):
        self.link('gitleaks')
        token = fake_github_token()
        target, _ = self.newline_cases(f'github_token = {token}\n')['plain file with decoy']
        result = self.run_script(target)
        self.assert_rc(result, 3)
        self.assertNotIn('PASS', result.stdout)
        self.assertNotIn(token, result.stdout + result.stderr)

    def test_real_gitleaks_finds_secret_under_node_modules_ancestor(self):
        self.link('gitleaks')
        token = fake_github_token()
        target = self.tmp / 'node_modules' / 'proj'
        target.mkdir(parents=True)
        (target / 'config.txt').write_text(f'github_token = {token}\n')
        self.assert_blocked_without_leaking(target, token)

    def test_real_gitleaks_finds_svg_secret_in_history(self):
        self.link('gitleaks')
        token = fake_github_token()
        repo = self.tmp / 'svghistory'
        repo.mkdir()
        git(repo, 'init', '-q')
        (repo / 'a.svg').write_text(f'<svg><!-- github_token = {token} --></svg>\n')
        git(repo, 'add', 'a.svg')
        git(repo, 'commit', '-qm', 'add svg')
        git(repo, 'rm', '-q', 'a.svg')
        (repo / 'README').write_text('clean\n')
        git(repo, 'add', 'README')
        git(repo, 'commit', '-qm', 'remove svg')
        git(repo, 'gc', '-q', '--prune=now')
        self.assert_blocked_without_leaking(repo, token)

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

    def test_real_trufflehog_finds_secret_through_symlinked_target_dir(self):
        # trufflehog follows neither a symlinked directory nor a symlinked file.
        self.link('trufflehog')
        token = fake_github_token()
        real = self.plain_dir(f'github_token = {token}\n')
        dir_link = self.tmp / 'link-to-plain'
        dir_link.symlink_to(real, target_is_directory=True)
        file_link = self.tmp / 'cfg-link'
        file_link.symlink_to(real / 'config.txt')
        for target in (dir_link, file_link):
            with self.subTest(target=target.name):
                self.assert_blocked_without_leaking(target, token)

    def test_real_trufflehog_symlink_decoy_is_an_error(self):
        self.link('trufflehog')
        helped = subprocess.run([str(self.bin / 'trufflehog'), '--help'],
                                capture_output=True, text=True)
        help_text = helped.stdout + helped.stderr
        if 'no-ignore-tag' not in help_text:
            self.skipTest('trufflehog is older than 3.97.5')
        token = fake_github_token()
        target, cwd = self.newline_cases(f'github_token = {token}\n')['dir symlink decoy']
        result = self.run_script(target, cwd=cwd)
        self.assert_rc(result, 3)
        self.assertIn('does a name end in a newline?', result.stdout)
        self.assertNotIn('PASS', result.stdout)
        self.assertNotIn(token, result.stdout + result.stderr)

    def test_real_trufflehog_passes_clean_repo(self):
        self.link('trufflehog')
        result = self.run_script(self.git_repo_with_uncommitted('nothing secret here\n'))
        self.assert_rc(result, 0)


if __name__ == '__main__':
    unittest.main()
