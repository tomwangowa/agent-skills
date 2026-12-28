"""team-task: what may leave the machine (copy, diff, fingerprint, secret scan)."""
import hashlib
import shutil
import unittest
from pathlib import Path

from team_task_support import FAKE_SECRET, GITLEAKS, RepoCase


class SnapshotTests(RepoCase):
    def setUp(self):
        super().setUp()
        import tt_repo
        self.tt = tt_repo
        self.base = self.git('rev-parse', 'HEAD').strip()

    def copy(self, exclude=()):
        dest = self.temp / 'copy'
        skipped = self.tt.make_copy(self.repo, dest, list(exclude))
        names = {str(p.relative_to(dest)) for p in dest.rglob('*') if p.is_file()}
        return names, {s['path']: s['reason'] for s in skipped}

    def diff(self, exclude=()):
        return self.tt.make_diff(self.repo, self.base, list(exclude)).decode('utf-8')

    def test_untracked_file_in_copy_and_diff(self):
        self.write('new.py', 'added = 1\n')
        self.assertIn('new.py', self.copy()[0])
        self.assertIn('+added = 1', self.diff())

    def test_ignored_file_in_neither(self):
        self.write('ignored.txt', 'private-note')
        self.assertNotIn('ignored.txt', self.copy()[0])
        self.assertNotIn('private-note', self.diff())

    def test_file_untracked_and_ignored_after_base_shows_only_as_deleted(self):
        self.write('was.txt', 'old\n')
        self.git('add', '-A'); self.git('commit', '-qm', 'add')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.git('rm', '-q', '--cached', 'was.txt')
        self.write('.gitignore', 'ignored.txt\nwas.txt\n')
        self.write('was.txt', 'private-note\n')
        self.assertNotIn('private-note', self.diff())

    def test_excluded_path_in_neither_copy_nor_diff(self):
        self.write('data/users.csv', 'alice\n')
        self.write('data-other.txt', 'kept\n')
        names, _ = self.copy(['data/'])
        self.assertNotIn('data/users.csv', names)
        self.assertIn('data-other.txt', names)
        diff = self.diff(['data/'])
        self.assertNotIn('alice', diff)
        self.assertNotIn('users.csv', diff)
        self.assertIn('kept', diff)

    def test_tracked_dotenv_is_never_copied_or_diffed(self):
        for name in ('.env', 'sub/.env.local', '.env.example'):
            self.write(name, f'V={name}\n')
        self.git('add', '-A'); self.git('commit', '-qm', 'env')
        names, _ = self.copy()
        self.assertNotIn('.env', names)
        self.assertNotIn('sub/.env.local', names)
        self.assertIn('.env.example', names)
        diff = self.diff()
        self.assertNotIn('V=.env\n', diff)
        self.assertNotIn('.env.local', diff)
        self.assertIn('V=.env.example', diff)

    def test_exclusion_works_for_every_spelling_of_the_path(self):
        self.write('data/users.csv', 'alice\n')
        for entry in ('./data', 'data//users.csv', 'data/./users.csv', 'DATA'):
            with self.subTest(entry=entry):
                self.assertNotIn('data/users.csv', self.copy([entry])[0])
                self.assertNotIn('alice', self.diff([entry]))
                for path in sorted((self.temp / 'copy').rglob('*'), reverse=True):
                    path.unlink() if path.is_file() else path.rmdir()

    def test_env_like_names_are_withheld(self):
        for name in ('prod.env', '.envrc', '.env.d/keys.txt', 'sub/.env/keys.txt'):
            self.write(name, 'V=1\n')
        self.assertEqual(self.copy()[0], {'app.py', '.gitignore'})

    def test_every_dotenv_variant_is_withheld(self):
        for name in ('.env-production', '.env_prod', '.env~', 'prod.env.bak', 'a/.envrc.local', '.env.example.bak'):
            self.assertTrue(self.tt.is_withheld(name, []), name)
        for name in ('.env.example', '.env.sample', 'a/.env.template', 'environment.py', 'vite-env.d.ts'):
            self.assertFalse(self.tt.is_withheld(name, []), name)

    def test_withheld_content_is_refused_when_a_folder_and_a_file_swap(self):
        cases = {
            'folder with .env becomes a file': ('conf/.env', 'conf', []),
            'excluded folder becomes a file': ('store/users/a.csv', 'store', ['store/users']),
        }
        for label, (secret, clash, exclude) in cases.items():
            with self.subTest(label):
                self.write(secret, 'PRIVATE-ROW\n')
                self.git('add', '-A'); self.git('commit', '-qm', label)
                self.base = self.git('rev-parse', 'HEAD').strip()
                shutil.rmtree(self.repo / clash)
                self.write(clash, 'now a file\n')
                with self.assertRaises(self.tt.TeamTaskError):
                    self.diff(exclude)
                (self.repo / clash).unlink()
                self.git('checkout', '-q', '--', '.')

    def test_env_file_that_becomes_a_folder_stays_withheld(self):
        self.write('.env', 'PRIVATE-ROW\n')
        self.git('add', '-A'); self.git('commit', '-qm', 'env')
        self.base = self.git('rev-parse', 'HEAD').strip()
        (self.repo / '.env').unlink()
        self.write('.env/part.txt', 'PRIVATE-PART\n')
        self.assertNotIn('PRIVATE', self.diff())

    def test_sparse_checkout_does_not_send_files_missing_on_disk(self):
        self.write('far/away.txt', 'NOT-ON-DISK\n')
        self.git('add', '-A'); self.git('commit', '-qm', 'far')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.git('update-index', '--skip-worktree', 'far/away.txt')
        (self.repo / 'far/away.txt').unlink()
        self.assertNotIn('NOT-ON-DISK', self.diff())

    def test_unreviewable_changes_are_listed(self):
        self.write('pic.bin', b'\xff\xfe')
        self.write('.env', 'A=1\n')
        self.write('fine.txt', 'x\n')
        nested = self.repo / 'nested'
        nested.mkdir()
        self.git('init', '-q', cwd=nested)
        self.write('nested/a.txt', 'x\n')
        self.git('add', '-A', cwd=nested); self.git('commit', '-qm', 'n', cwd=nested)
        _, missing = self.tt.review_diff(self.repo, self.base, [])
        self.assertEqual(missing, ['.env', 'nested/', 'pic.bin'])

    def test_text_marked_as_binary_is_still_shown(self):
        self.write('.gitattributes', '*.dat -diff\n')
        self.write('a.dat', 'visible-line\n')
        self.assertIn('+visible-line', self.diff())

    def test_moved_withheld_content_is_found(self):
        self.write('data/users.csv', 'alice\n'); self.write('data/__init__.py', '')
        self.write('__init__.py', '')
        known = self.tt.withheld_hashes(self.repo, ['data'])
        self.tt.refuse_moved(self.repo, ['data'], known)
        self.write('members.csv', 'alice\n')
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.tt.refuse_moved(self.repo, ['data'], known)
        self.assertIn('members.csv', str(caught.exception))

    def test_new_empty_file_is_not_mistaken_for_withheld_content(self):
        self.write('data/__init__.py', '\n')
        known = self.tt.withheld_hashes(self.repo, ['data'])
        self.write('pkg/__init__.py', '\n')
        self.tt.refuse_moved(self.repo, ['data'], known)

    def test_symlink_is_skipped_not_followed(self):
        outside = self.write('outside.txt', 'outside-canary', root=self.temp)
        (self.repo / 'link').symlink_to(outside)
        names, skipped = self.copy()
        self.assertNotIn('link', names)
        self.assertEqual(skipped['link'], 'symlink')
        self.assertNotIn('outside-canary', self.diff())

    def test_deleted_tracked_file_and_odd_names(self):
        (self.repo / 'app.py').unlink()
        for name in ('with space.txt', '中文檔.txt', 'new\nline.txt', "quote'\".txt"):
            self.write(name, 'odd-content\n')
        names, _ = self.copy()
        self.assertNotIn('app.py', names)
        self.assertLessEqual({'with space.txt', '中文檔.txt', 'new\nline.txt', "quote'\".txt"}, names)
        diff = self.diff()
        self.assertIn('-print("hi")', diff)
        self.assertEqual(diff.count('+odd-content'), 4)

    def test_binary_and_large_files_are_skipped_and_listed(self):
        self.write('pic.bin', b'\xff\xfe\x00\x01')
        self.write('big.txt', 'big-line\n' * 200_000)
        names, skipped = self.copy()
        self.assertFalse({'pic.bin', 'big.txt'} & names)
        self.assertEqual(skipped, {'pic.bin': 'not UTF-8 text', 'big.txt': 'over 1 MiB'})
        self.assertNotIn('big-line', self.diff())

    def test_old_content_that_was_never_sendable_stays_out_of_the_diff(self):
        self.write('pic.bin', b'\xff\xfeOLD-BINARY')
        self.write('gone.txt', 'OLD-LARGE\n' * 200_000)
        self.write('shrunk.txt', 'OLD-SHRUNK\n' * 200_000)
        self.write('small.txt', 'OLD-SMALL\n')
        self.git('add', '-A'); self.git('commit', '-qm', 'big')
        self.base = self.git('rev-parse', 'HEAD').strip()
        for name in ('pic.bin', 'gone.txt', 'small.txt'):
            (self.repo / name).unlink()
        self.write('shrunk.txt', 'now small\n')
        diff, unsent = self.tt.review_diff(self.repo, self.base, [])
        self.assertEqual(unsent, ['gone.txt', 'pic.bin', 'shrunk.txt'])
        self.assertIn(b'-OLD-SMALL', diff)
        for words in (b'OLD-BINARY', b'OLD-LARGE', b'OLD-SHRUNK'):
            self.assertNotIn(words, diff)

    def test_old_content_stays_out_when_git_was_told_to_ignore_the_change(self):
        for flag in ('--assume-unchanged', '--skip-worktree'):
            for action in ('delete', 'to text'):
                name = f'{flag[2:]}-{action[:2]}.bin'
                with self.subTest(flag=flag, action=action):
                    self.write(name, b'\xff\xfeOLD-BINARY')
                    self.git('add', '-A'); self.git('commit', '-qm', name)
                    self.base = self.git('rev-parse', 'HEAD').strip()
                    self.git('update-index', flag, name)
                    (self.repo / name).unlink() if action == 'delete' else self.write(name, 'text now\n')
                    diff, unsent = self.tt.review_diff(self.repo, self.base, [])
                    self.assertNotIn(b'OLD-BINARY', diff)
                    # Git cannot tell a deleted skip-worktree file from one left out by a sparse checkout.
                    if (flag, action) != ('--skip-worktree', 'delete'):
                        self.assertIn(name, unsent)

    def test_unchanged_files_are_not_reported_whatever_the_diff_settings(self):
        self.git('config', 'diff.autoRefreshIndex', 'false')
        self.write('app.py', 'changed = 1\n')
        diff, unsent = self.tt.review_diff(self.repo, self.base, [])
        self.assertIn(b'changed = 1', diff)
        self.assertEqual(unsent, [])

    def test_old_content_stays_out_when_the_file_is_only_untracked(self):
        self.write('big.txt', 'OLD-LARGE\n' * 200_000)
        self.git('add', '-A'); self.git('commit', '-qm', 'big')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.git('rm', '-q', '--cached', 'big.txt')
        self.write('.gitignore', 'ignored.txt\nbig.txt\n')
        diff, unsent = self.tt.review_diff(self.repo, self.base, [])
        self.assertNotIn(b'OLD-LARGE', diff)
        self.assertEqual(unsent, ['big.txt'])

    def test_large_old_content_is_refused_when_a_file_replaces_its_folder(self):
        self.write('store/big.txt', 'OLD-LARGE\n' * 200_000)
        self.git('add', '-A'); self.git('commit', '-qm', 'big')
        self.base = self.git('rev-parse', 'HEAD').strip()
        shutil.rmtree(self.repo / 'store')
        self.write('store', 'a file\n')
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.diff()
        self.assertIn('store/big.txt', str(caught.exception))

    def test_folder_that_becomes_a_link_is_not_followed(self):
        self.write('lib/a.py', 'old = 1\n')
        self.git('add', '-A'); self.git('commit', '-qm', 'lib')
        self.base = self.git('rev-parse', 'HEAD').strip()
        shutil.rmtree(self.repo / 'lib')
        self.write('outside/a.py', 'OUTSIDE = 1\n', root=self.temp)
        (self.repo / 'lib').symlink_to(self.temp / 'outside')
        diff = self.diff()
        self.assertIn('-old = 1', diff)
        self.assertNotIn('OUTSIDE', diff)
        self.assertNotIn('lib/a.py', self.copy()[0])

    def test_diff_leaves_index_and_objects_untouched(self):
        self.write('new.py', 'added = 1\n')
        self.write('app.py', 'print("staged")\n')
        self.git('add', 'app.py')
        def snapshot():
            objects = sorted(str(p) for p in (self.repo / '.git/objects').rglob('*'))
            return hashlib.sha256((self.repo / '.git/index').read_bytes()).hexdigest(), objects
        before = snapshot()
        self.diff()
        self.assertEqual(snapshot(), before)

    def test_diff_includes_commits_after_base(self):
        self.write('later.py', 'later = 1\n')
        self.git('add', '-A'); self.git('commit', '-qm', 'later')
        self.assertIn('+later = 1', self.diff())

    def test_changed_paths_reports_add_edit_delete(self):
        before = self.tt.fingerprint(self.repo)
        self.assertEqual(self.tt.changed_paths(before, self.tt.fingerprint(self.repo)), [])
        self.write('app.py', 'changed'); self.write('new.py', 'x'); (self.repo / '.gitignore').unlink()
        self.assertEqual(self.tt.changed_paths(before, self.tt.fingerprint(self.repo)),
                         ['.gitignore', 'app.py', 'new.py'])

    def test_fingerprint_sees_mode_and_nested_repo_changes(self):
        nested = self.repo / 'nested'
        nested.mkdir()
        self.git('init', '-q', cwd=nested)
        self.write('nested/a.txt', 'x\n')
        self.git('add', '-A', cwd=nested); self.git('commit', '-qm', 'n', cwd=nested)
        before = self.tt.fingerprint(self.repo)
        (self.repo / 'app.py').chmod(0o755)
        self.write('nested/a.txt', 'y\n')
        self.assertEqual(self.tt.changed_paths(before, self.tt.fingerprint(self.repo)), ['app.py', 'nested/'])


class ScanTests(RepoCase):
    def setUp(self):
        super().setUp()
        import tt_repo
        self.tt = tt_repo

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_scan_blocks_on_finding_without_printing_it(self):
        clean = self.write('send/a.txt', 'hello\n', root=self.temp).parent
        self.tt.scan([clean])
        self.write('send/b.txt', f'token = "{FAKE_SECRET}"\n', root=self.temp)
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.tt.scan([clean])
        self.assertEqual(caught.exception.code, 3)
        self.assertNotIn(FAKE_SECRET, str(caught.exception))
        self.assertIn('b.txt', str(caught.exception))

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_scan_covers_files_that_scanners_skip_by_name(self):
        for name in ('package-lock.json', 'node_modules/x.js', 'go.sum', 'vendor/github.com/a.go', 'dist/x.js'):
            with self.subTest(name):
                folder = self.temp / 'send' / name.replace('/', '_')
                self.write(name, f'token = "{FAKE_SECRET}"\n', root=folder)
                with self.assertRaises(self.tt.TeamTaskError) as caught:
                    self.tt.scan([folder])
                self.assertIn(name, str(caught.exception))

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_scan_covers_text_that_looks_like_another_file_type(self):
        for number, head in enumerate((b'{\\rtf1', b'%PDF-1.4', b'%!PS-Adobe', b'MZ', b'PK\x03\x04',
                                       b'a' * 256 + b'ustar', b'a' * 257 + b'ustar',
                                       b'a' * 32257 + b'CD001', b'a' * 32769 + b'CD001')):
            folder = self.temp / f'typed-{number}'
            self.write('notes.txt', head + f'\nTOKEN = "{FAKE_SECRET}"\n'.encode(), root=folder)
            with self.subTest(head=head[-8:]), self.assertRaises(self.tt.TeamTaskError) as caught:
                self.tt.scan([folder])
            self.assertEqual(caught.exception.code, 3)

    def test_scan_covers_file_names(self):
        self.write(f'send/{FAKE_SECRET}.txt', 'x\n', root=self.temp)
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.tt.scan([self.temp / 'send'])
        self.assertNotIn(FAKE_SECRET, str(caught.exception))

    def test_scan_blocks_when_the_scanner_cannot_run(self):
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.tt.scan([Path(self.temp / 'missing')])
        self.assertEqual(caught.exception.code, 3)

    def test_the_simple_fallback_scanner_is_not_enough(self):
        self.write('send/a.txt', 'hello\n', root=self.temp)
        (self.bin / 'gitleaks').unlink(missing_ok=True)
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.tt.scan([self.temp / 'send'])
        self.assertEqual(caught.exception.code, 3)


if __name__ == '__main__':
    unittest.main()
