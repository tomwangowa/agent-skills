"""goal-preflight, outside check: what would be sent, and what the user agreed to send."""
import contextlib
import fcntl
import io
import json
import os
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from team_task_support import FAKE_SECRET, GITLEAKS, ROOT, RepoCase

SCRIPTS = ROOT / 'goal-preflight/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
MODELS = ('--codex-model', 'codex-demo', '--grok-model', 'grok-demo')

# Both agents in one. It keeps what it received in <name>-calls/<number>, and <name>.json says how it behaves.
FAKE_AGENT = '''
import json, os, shutil, sys, time
from pathlib import Path
from urllib.parse import quote
# By the name of the link that was started, because all tests share the file itself.
temp, name, args = Path(__file__).absolute().parents[1], Path(__file__).name, sys.argv[1:]
if args == ['--version']:
    sys.exit(print(name, '1.0'))
if args in (['login', 'status'], ['models']):
    logged_in = not (temp / f'{name}-logged-out').exists()
    print('You are logged in.' if logged_in else 'You are not authenticated.')
    sys.exit(name == 'codex' and not logged_in)
plan, calls = json.loads((temp / f'{name}.json').read_text()), temp / f'{name}-calls'
value = lambda flag: args[args.index(flag) + 1]
copy, here = Path(value('-C' if name == 'codex' else '--cwd')), calls / str(len(list(calls.glob('*'))) + 1)
shutil.copytree(copy, here / 'copy')
(here / 'argv').write_text(json.dumps(args))
(here / 'stdin').write_text(sys.stdin.read())
if name == 'grok':
    encoded = quote(str(copy), safe='')
    folder = Path(os.environ['GROK_HOME']) / 'sessions' / (encoded if len(encoded) <= 255 else 'copy-ad92bda73d96bdc1')
    (folder / 'id').mkdir(parents=True)
    (folder / 'id/chat_history.jsonl').write_text('what it has read')
    if len(encoded) > 255:
        (folder / '.cwd').write_text(str(copy))
    # What Grok 1.0.122 writes besides the conversation.
    home = Path(os.environ['GROK_HOME'])
    (home / 'logs').mkdir(exist_ok=True)
    for file in ('sessions/session_search.sqlite', 'sessions/session_search.sqlite-wal', 'logs/unified.jsonl'):
        with open(home / file, 'a') as handle:
            handle.write(f'{copy}\\n')
    (Path(os.environ['TMPDIR']) / 'grok-sessions-1/id').mkdir(parents=True, exist_ok=True)
(here / 'pid').write_text(str(os.getpid()))
if 'during' in plan:
    os.system(plan['during'])
time.sleep(plan.get('sleep', 0))
answer = {'holes': plan.get('holes', [])}
if name == 'codex':
    Path(value('-o')).write_text(plan.get('raw', json.dumps(answer)))
else:
    print(plan.get('raw', json.dumps({'is_error': False, 'structured_output': answer, 'modelUsage': {value('-m') + '-build': {}},
                                      'total_cost_usd': 0.07})))
print(plan.get('error', ''), file=sys.stderr)
sys.exit(plan.get('exit', 0))
'''


def setUpModule():
    """macOS examines every new program at its first start, which takes longer than most of these tests."""
    global AGENT_FILE, REAL_GIT
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    AGENT_FILE = Path(folder.name) / 'agent'
    AGENT_FILE.write_text(f'#!{sys.executable}\n{FAKE_AGENT}', encoding='utf-8')
    AGENT_FILE.chmod(0o755)
    # The git of macOS is a wrapper that looks for the real one each time.
    real = Path(subprocess.run(['git', '--exec-path'], capture_output=True, text=True, check=True).stdout.strip()) / 'git'
    REAL_GIT = real if real.exists() else None


def hole(title):
    return {'title': title, **dict.fromkeys(('change', 'user_sees', 'breaks', 'why_passes'), 'x')}


class OutsideCase(RepoCase):
    def setUp(self):
        super().setUp()
        if REAL_GIT:
            (self.bin / 'git').unlink()
            (self.bin / 'git').symlink_to(REAL_GIT)
        import outside_check
        import outside_material
        self.outside, self.material = outside_check, outside_material
        self.write('.goal/.gitignore', '*\n')
        self.write('.goal/brief.md', 'the brief\n')
        self.write('.goal/check-done.sh', 'exit 1\n')
        self.write('.goal/tools/t.py', 'tool = 1\n')

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.outside.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def build(self, *exclude, root=None):
        """The material, and the names of the files that are in the copy."""
        dest = self.temp / 'copy'
        shutil.rmtree(dest, ignore_errors=True)
        material = self.material.build_copy(root or self.repo, dest, list(exclude))
        return material, {p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file()}

    def agree(self, *args):
        self.ok('list', *(args or MODELS))
        self.ok('consent')

    def saved(self, name):
        return json.loads((self.repo / '.goal/outside' / name).read_text(encoding='utf-8'))

    def assertNoConsent(self, root=None):
        with self.assertRaises(self.material.tt_repo.TeamTaskError) as caught:
            self.material.require_consent(root or self.repo, self.build(root=root)[0])
        return str(caught.exception)


class CopyTests(OutsideCase):
    def test_the_copy_holds_the_project_and_the_three_goal_parts(self):
        outside = self.write('elsewhere/secret.txt', 'x\n', root=self.temp)
        for name in ('.env', '.goal/evidence/x', '.goal/tmp/x', '.goal/tools/.env', '.goal/tools/sub/u.py'):
            self.write(name, 'x\n')
        (self.repo / '.goal/tools/link.txt').symlink_to(outside)
        (self.repo / '.goal/tools/linked').symlink_to(outside.parent)
        material, names = self.build()
        goal = ['.goal/brief.md', '.goal/check-done.sh', '.goal/tools/sub/u.py', '.goal/tools/t.py']
        self.assertEqual(material.files, ['.gitignore', 'app.py'])
        self.assertEqual(sorted(material.goal_files), goal)
        self.assertEqual(names, {*material.files, *goal})
        self.assertEqual({s['path']: s['reason'] for s in material.skipped},
                         {'.goal/tools/link.txt': 'symlink', '.goal/tools/linked': 'symlink'})

    def test_goal_files_that_git_tracks_are_not_project_files(self):
        self.write('.goal/evidence/x', 'x\n')
        self.git('add', '-f', '.goal')
        material, names = self.build()
        self.assertEqual(material.files, ['.gitignore', 'app.py'])
        self.assertNotIn('.goal/evidence/x', names)
        self.assertIn('.goal/tools/t.py', material.goal_files)

    def test_an_exclusion_also_holds_for_the_goal_parts(self):
        material, names = self.build('.goal/tools')
        self.assertEqual(material.goal_files, ['.goal/brief.md', '.goal/check-done.sh'])
        self.assertNotIn('.goal/tools/t.py', names)
        self.assertNotIn('real responses', self.ok('list', *MODELS, '--exclude', '.goal/tools'))

    def test_git_data_and_dependencies_in_the_goal_tools_are_not_copied(self):
        for name in ('.git/config', 'x/.GIT/logs/HEAD', 'x/node_modules/a/b.js', '__pycache__/t.txt', '.venv/c.py', 'x/Venv/c.py'):
            self.write(f'.goal/tools/{name}', 'PRIVATE\n')
        self.write('.goal/tools/y/.git', 'gitdir: elsewhere\n')
        self.write('.goal/tools/x/keep.py', 'x\n')
        material, names = self.build()
        self.assertEqual({n for n in names if n.startswith('.goal/tools/')}, {'.goal/tools/t.py', '.goal/tools/x/keep.py'})
        self.assertEqual({s['path']: s['reason'] for s in material.skipped}, {
            '.goal/tools/.git': 'git data', '.goal/tools/x/.GIT': 'git data', '.goal/tools/y/.git': 'git data',
            '.goal/tools/x/node_modules': 'installed or generated', '.goal/tools/__pycache__': 'installed or generated',
            '.goal/tools/.venv': 'installed or generated', '.goal/tools/x/Venv': 'installed or generated'})

    def test_repositories_inside_the_project_are_named_as_skipped(self):
        for name in ('module', 'nested', 'hidden'):
            self.write(f'{name}/a.txt', 'x\n')
            for args in (('init', '-q'), ('add', '-A'), ('commit', '-qm', 'n')):
                self.git(*args, cwd=self.repo / name)
        self.git('add', 'module')
        # A tracked file that became a folder is one entry too, but what is in it is sent.
        (self.repo / 'app.py').unlink()
        self.write('app.py/part.py', 'x\n')
        material, _ = self.build('hidden')
        self.assertEqual(material.files, ['.gitignore', 'app.py/part.py'])
        self.assertEqual({s['path']: s['reason'] for s in material.skipped},
                         {'module': 'a repository of its own', 'nested': 'a repository of its own'})

    def test_a_copy_needs_an_empty_folder(self):
        self.write('copy/left.txt', 'x\n', root=self.temp)
        with self.assertRaises(self.material.tt_repo.TeamTaskError):
            self.material.build_copy(self.repo, self.temp / 'copy', [])
        self.assertFalse((self.temp / 'copy/app.py').exists())

    def test_goal_parts_that_do_not_exist_yet_are_left_out(self):
        shutil.rmtree(self.repo / '.goal/tools')
        (self.repo / '.goal/check-done.sh').unlink()
        self.assertEqual(self.build()[0].goal_files, ['.goal/brief.md'])

    def test_a_linked_goal_folder_is_not_followed(self):
        for name in ('.goal/tools', '.goal'):
            with self.subTest(name):
                target = self.temp / f"moved{name.replace('/', '-')}"
                (self.repo / name).rename(target)
                (self.repo / name).symlink_to(target)
                material, names = self.build()
                self.assertIn({'path': name, 'reason': 'symlink'}, material.skipped)
                self.assertFalse([n for n in names if n.startswith(name + '/')])


class ListTests(OutsideCase):
    def test_the_preview_names_what_is_skipped_and_why(self):
        self.write('big.txt', 'x' * (2 * 1024 * 1024))
        self.write('.goal/tools/reply.bin', b'\xff\xfe')
        (self.repo / 'link').symlink_to(self.repo / 'app.py')
        out = self.ok('list', *MODELS)
        for line in ('big.txt: over 1 MiB', 'link: symlink', '.goal/tools/reply.bin: not UTF-8 text'):
            self.assertIn(line, out)
            self.assertIn(line, (self.repo / '.goal/outside/files.txt').read_text(encoding='utf-8'))
        self.assertEqual(self.saved('proposal.json')['files'], ['.gitignore', 'app.py'])

    def test_the_preview_says_who_gets_what(self):
        out = self.ok('list', *MODELS)
        for words in ('codex-demo', 'medium', 'grok-demo', 'app.py', *self.material.GOAL_PARTS, 'real responses'):
            self.assertIn(words, out)
        self.assertRegex(out, r'(?m)^Grok: grok-demo.*another xAI model.*name the session.*cannot be turned off')
        self.assertIn('effort high', self.ok('list', *MODELS, '--codex-effort', 'high'))

    def test_the_preview_says_what_happens_to_the_goal_files(self):
        out = self.ok('list', *MODELS)
        self.assertIn('3 files now', out)
        self.assertIn('project files that git ignores', out)
        self.assertRegex(out, r'\.goal/tools: .*even .* git ignores.*node_modules')

    def test_a_first_list_needs_both_models(self):
        for given in ((), MODELS[:2], MODELS[2:]):
            with self.subTest(given):
                text = self.refused(1, 'list', *given)
                for option in {'--codex-model', '--grok-model'} - set(given):
                    self.assertIn(option, text)
        self.assertFalse((self.repo / '.goal/outside').exists())

    def test_the_next_list_shows_only_what_changed(self):
        self.write('data/a.csv', 'x\n')
        self.agree()
        self.assertIn('same as last time', self.ok('list'))
        self.write('new.py', 'x\n')
        (self.repo / 'app.py').unlink()
        out = self.ok('list', '--exclude', 'data/', '--grok-model', 'grok-next')
        for line in ('+ new.py', '- app.py', '- data/a.csv', 'exclude: + data', 'grok_model: grok-demo -> grok-next'):
            self.assertIn(line, out)
        self.assertNotIn('same as last time', out)
        self.assertNotIn('.gitignore', out)

    def test_an_exclusion_is_kept_until_it_is_replaced_or_cleared(self):
        self.write('data/a.csv', 'x\n')
        self.write('logs/b.txt', 'x\n')
        self.agree(*MODELS, '--exclude', 'data', '--exclude', './data/')
        self.ok('list')
        self.assertEqual(self.saved('proposal.json')['exclude'], ['data'])
        out = self.ok('list', '--exclude', 'logs')
        self.assertIn('exclude: + logs', out)
        self.assertIn('exclude: - data', out)
        self.assertIn('exclude: - data', self.ok('list', '--no-exclude'))
        self.assertIn('data/a.csv', self.saved('proposal.json')['files'])

    def test_an_option_that_is_left_out_stays_as_in_the_last_list_of_this_task(self):
        self.write('data/a.csv', 'x\n')
        for agreed_before in (False, True):
            for failed_between in (False, True):
                with self.subTest(agreed_before=agreed_before, failed_between=failed_between):
                    shutil.rmtree(self.repo / '.goal/outside', ignore_errors=True)
                    self.material.remembered_path(self.repo).unlink(missing_ok=True)
                    if agreed_before:
                        self.agree()
                    self.ok('list', *MODELS, '--codex-effort', 'high', '--exclude', 'data')
                    if failed_between:
                        self.refused(1, 'list', '--codex-model', 'mistake', '--exclude', 'dta')
                        self.refused(1, 'consent')
                    out = self.ok('list', '--codex-model', 'codex-next')
                    self.assertIn('Excluded: data\n', out)
                    # What changed is still told against the choice that the user agreed to last.
                    self.assertEqual('exclude: + data' in out, agreed_before)
                    self.ok('consent')
                    consent = self.saved('consent.json')
                    self.assertEqual([consent[key] for key in ('codex_model', 'codex_effort', 'grok_model', 'exclude', 'files')],
                                     ['codex-next', 'high', 'grok-demo', ['data'], ['.gitignore', 'app.py']])

    def test_exclusions_of_this_task_can_be_dropped(self):
        self.write('data/a.csv', 'x\n')
        self.ok('list', *MODELS, '--exclude', 'data')
        self.assertIn('Excluded: nothing', self.ok('list', '--no-exclude'))
        self.assertIn('Excluded: nothing', self.ok('list'))

    def test_a_choice_of_this_task_that_cannot_be_read_counts_as_none(self):
        self.write('data/a.csv', 'x\n')
        self.agree(*MODELS, '--exclude', 'data')
        self.ok('list', '--no-exclude')
        for broken in ('{', '[]', '{"exclude": "app.py"}', json.dumps({**self.saved('choice.json'), 'unseen': [1]})):
            with self.subTest(broken):
                self.write('.goal/outside/choice.json', broken)
                self.assertIn('Excluded: data\n', self.ok('list'))

    def unseen(self, out):
        """What `list` says that the user has not seen yet, or None without such a block."""
        _, found, block = out.partition('New since an earlier list of this task, so the user has not seen them:\n')
        return block.splitlines() if found else None

    def test_what_came_after_the_last_list_of_this_task_is_named(self):
        for number in range(30):
            self.write(f'src/{number}.py', 'x\n')
        self.write('data/a.csv', 'x\n')
        self.assertIsNone(self.unseen(self.ok('list', *MODELS)))
        self.write('notes.txt', 'x\n')
        # As many files as before, so the number does not give it away. A list that fails has shown nothing.
        self.refused(1, 'list', '--exclude', 'dta')
        self.assertEqual(self.unseen(self.ok('list', '--exclude', 'data')), ['  + notes.txt'])
        self.ok('consent')
        self.assertIsNone(self.unseen(self.ok('list')))
        self.assertEqual(self.unseen(self.ok('list', '--no-exclude')), ['  + data/a.csv'])
        # A new task has shown nothing yet, and there the remembered choice tells what is new.
        shutil.rmtree(self.repo / '.goal/outside')
        self.write('later.txt', 'x\n')
        self.assertIsNone(self.unseen(self.ok('list')))

    def test_what_the_user_has_not_seen_is_named_until_the_consent(self):
        for name in ('data/a.csv', 'src/b.py'):
            self.write(name, 'x\n')
        listed = self.repo / '.goal/outside/files.txt'
        self.ok('list', *MODELS, '--exclude', '.goal/tools')
        self.write('notes.txt', 'x\n')
        self.write('later.txt', 'x\n')
        new = ['  + .goal/tools', '  + later.txt', '  + notes.txt']
        self.assertEqual(self.unseen(self.ok('list', '--codex-model', 'codex-next', '--no-exclude')), new)
        self.refused(1, 'list', '--exclude', 'dta')
        self.assertEqual(self.unseen(self.ok('list', '--exclude', 'data')), new)
        self.assertIn('of this task:\n  .goal/tools\n  later.txt\n  notes.txt\n', listed.read_text(encoding='utf-8'))
        # Only what would still be sent.
        (self.repo / 'later.txt').unlink()
        self.assertEqual(self.unseen(self.ok('list', '--exclude', '.goal/tools')), ['  + data/a.csv', '  + notes.txt'])
        self.ok('consent')
        for name in ('consent.json', 'proposal.json'):
            self.assertNotIn('unseen', self.saved(name))
        self.assertIsNone(self.unseen(self.ok('list')))
        self.assertNotIn('notes.txt\n', listed.read_text(encoding='utf-8').split('New since')[1])

    def test_an_older_choice_of_this_task_still_works(self):
        self.ok('list', *MODELS, '--exclude', 'app.py')
        older = self.saved('choice.json')
        older.pop('unseen', None)
        self.write('.goal/outside/choice.json', json.dumps(older))
        self.write('notes.txt', 'x\n')
        out = self.ok('list')
        self.assertIn('Excluded: app.py\n', out)
        self.assertEqual(self.unseen(out), ['  + notes.txt'])

    def test_a_goal_part_that_is_sent_again_is_named_too(self):
        self.ok('list', *MODELS, '--exclude', '.goal/tools')
        self.assertEqual(self.unseen(self.ok('list', '--exclude', 'app.py')), ['  + .goal/tools'])

    def test_many_files_after_the_last_list_are_summed_up(self):
        self.ok('list', *MODELS)
        for number in range(300):
            self.write(f'new{number % 3}/{number}.txt', 'x\n')
        out = self.ok('list')
        self.assertLess(len(out.splitlines()), 40)
        self.assertEqual(self.unseen(out), ['  + new0/: 100', '  + new1/: 100', '  + new2/: 100'])
        text = (self.repo / '.goal/outside/files.txt').read_text(encoding='utf-8')
        named = text.split('New since an earlier list of this task:\n')[1].split('Goal files so far:')[0]
        self.assertEqual(len(named.splitlines()), 300)
        self.assertIn('  new2/299.txt\n', named)

    def test_a_list_that_could_not_be_written_down_cannot_be_agreed_to(self):
        self.ok('list', *MODELS)
        listed = self.repo / '.goal/outside/files.txt'
        listed.unlink()
        listed.mkdir()
        self.write('notes.txt', 'x\n')
        self.refused(1, 'list')
        self.refused(1, 'consent')
        listed.rmdir()
        self.assertEqual(self.unseen(self.ok('list')), ['  + notes.txt'])

    def test_the_goal_parts_can_be_excluded_before_they_exist(self):
        shutil.rmtree(self.repo / '.goal/tools')
        (self.repo / '.goal/check-done.sh').unlink()
        (self.repo / '.goal/brief.md').unlink()
        for name in ('.goal/brief.md', '.goal/check-done.sh', './.goal/tools/'):
            with self.subTest(name):
                self.assertIn(f'Excluded: {os.path.normpath(name)}\n', self.ok('list', *MODELS, '--exclude', name))
        self.ok('consent')
        self.write('.goal/tools/t.py', 'x\n')
        self.assertEqual(self.build(*self.saved('consent.json')['exclude'])[0].goal_files, [])
        for name in ('.goal/tool', '.goal/tools/none.py'):
            self.assertIn('matches nothing', self.refused(1, 'list', *MODELS, '--exclude', name))

    def test_an_exclusion_that_would_do_nothing_is_refused(self):
        (self.repo / 'linked').symlink_to(self.temp)
        self.write('a.txt', 'x\n', root=self.temp)
        for name in ('', '.', '..', '../a.txt', 'dta', '*.py', 'linked/a.txt', self.temp):
            with self.subTest(name):
                self.assertIn('--exclude', self.refused(1, 'list', *MODELS, '--exclude', name))

    def test_a_remembered_exclusion_may_be_missing_here(self):
        self.write('data/a.csv', 'x\n')
        self.agree(*MODELS, '--exclude', 'data')
        shutil.rmtree(self.repo / 'data')
        self.assertIn('same as last time', self.ok('list'))

    def test_a_large_project_is_summed_up(self):
        def many(folder, text):
            for number in range(300):
                self.write(f'{folder}{number % 30}/{number}.txt', text)
        listed = self.repo / '.goal/outside/files.txt'
        many('src', 'x\n')
        self.write('logs/a.txt', 'x\n')
        out = self.ok('list', *MODELS, '--exclude', 'logs')
        self.assertLess(len(out.splitlines()), 40)
        self.assertIn('.goal/outside/files.txt', out)
        self.assertGreater(len(listed.read_text(encoding='utf-8').splitlines()), 300)
        self.ok('consent')
        # Every kind of change at once: added, no longer sent, and skipped.
        for number in range(30):
            shutil.rmtree(self.repo / f'src{number}')
        many('new', 'x\n')
        many('bin', b'\xff')
        self.write('data/a.csv', 'x\n')
        out = self.ok('list', '--codex-model', 'c', '--codex-effort', 'high', '--grok-model', 'g', '--exclude', 'data')
        self.assertLess(len(out.splitlines()), 40)
        text = listed.read_text(encoding='utf-8')
        self.assertIn('new29/299.txt', text)
        self.assertIn('bin29/299.txt: not UTF-8 text', text)

    def test_names_are_shown_while_they_fit(self):
        names = [f'src/{number}.py' for number in range(15)]
        for name in names:
            self.write(name, 'x\n')
        out = self.ok('list', *MODELS)
        self.assertEqual([n for n in names if n not in out], [])
        self.ok('consent')
        shutil.rmtree(self.repo / 'src')
        out = self.ok('list')
        self.assertEqual([n for n in names if f'- {n}' not in out], [])

    def test_the_whole_list_holds_what_the_screen_leaves_out(self):
        many = [f'd{number}' for number in range(25)]
        for name in many:
            self.write(f'{name}/x.txt', 'x\n')
        self.agree()
        self.write('new.py', 'x\n')
        out = self.ok('list', *(part for name in many for part in ('--exclude', name)))
        self.assertIn('(new)', out)
        sent, rest = (self.repo / '.goal/outside/files.txt').read_text(encoding='utf-8').split('No longer sent:\n')
        self.assertIn('  new.py  (new)\n', sent)
        removed, excluded = rest.split('Excluded:\n')
        for name in many:
            self.assertIn(f'  {name}/x.txt\n', removed)
            self.assertIn(f'  {name}\n', excluded)

    def test_names_cannot_control_the_terminal(self):
        self.write('中文檔.txt', 'x\n')
        self.write('a\x1b[2Jb\nfake.txt', 'x\n')
        self.write('c\x9b\u202ed.bin', b'\xff')
        out = self.ok('list', *MODELS)
        for text in (out, (self.repo / '.goal/outside/files.txt').read_text(encoding='utf-8')):
            self.assertIn('中文檔.txt', text)
            self.assertIn('a\\x1b[2Jb\\nfake.txt', text)
            self.assertFalse([c for c in text if c != '\n' and not c.isprintable()])
        self.ok('consent')
        self.write('e\x1b\nf.txt', 'x\n')
        self.assertIn('e\\x1b\\nf.txt', self.assertNoConsent())


class ConsentTests(OutsideCase):
    def test_a_remembered_choice_is_not_consent(self):
        self.agree()
        other = self.temp / 'other'
        self.git('worktree', 'add', '-q', '-b', 'second', str(other))
        self.enter(other)
        self.assertIn('codex-demo', self.ok('list'))
        self.assertEqual(self.material.load_remembered(other)['grok_model'], 'grok-demo')
        self.assertIn('not agreed', self.assertNoConsent(other))

    def test_consent_covers_only_what_was_listed(self):
        self.assertIn('list', self.refused(1, 'consent'))
        self.ok('list', *MODELS)
        self.write('later.py', 'x\n')
        self.assertIn('later.py', self.refused(1, 'consent'))
        (self.repo / 'later.py').unlink()
        (self.repo / 'app.py').unlink()
        self.assertIn('app.py', self.refused(1, 'consent'))
        self.assertFalse((self.repo / '.goal/outside/consent.json').exists())
        self.assertIsNone(self.material.load_remembered(self.repo))

    def test_consent_records_the_choice(self):
        self.agree()
        consent = self.material.require_consent(self.repo, self.build()[0])
        self.assertEqual(set(consent), {'codex_model', 'codex_effort', 'grok_model', 'exclude', 'files', 'date'})
        self.assertEqual(consent['files'], ['.gitignore', 'app.py'])
        self.assertEqual(consent, self.material.load_remembered(self.repo))
        self.assertEqual(self.material.remembered_path(self.repo), self.repo / '.git/goal-preflight/outside.json')

    def test_a_consent_that_could_not_be_saved_does_not_count(self):
        self.ok('list', *MODELS)
        self.write('.git/goal-preflight', 'a file where the folder belongs\n')
        self.refused(1, 'consent')
        self.assertNoConsent()

    def test_a_new_project_file_after_consent_is_refused(self):
        self.write('old.py', 'x\n')
        self.agree()
        self.write('app.py', 'changed\n')
        (self.repo / 'old.py').unlink()
        self.write('.goal/tools/b.py', 'x\n')
        material, _ = self.build()
        self.assertEqual(self.material.require_consent(self.repo, material)['grok_model'], 'grok-demo')
        self.write('new.py', 'x\n')
        self.assertIn('new.py', self.assertNoConsent())

    def test_a_new_list_needs_a_new_consent(self):
        self.agree()
        self.ok('list')
        self.assertNoConsent()

    def test_a_list_that_fails_also_takes_back_the_consent(self):
        for args in (('--exclude', 'dta'), ('--exclude', '..')):
            with self.subTest(args):
                self.agree()
                self.refused(1, 'list', *args)
                self.assertNoConsent()

    def test_after_a_list_that_fails_the_older_list_cannot_be_agreed_to(self):
        self.ok('list', *MODELS)
        self.refused(1, 'list', '--exclude', 'dta')
        self.assertIn('nothing was listed', self.refused(1, 'consent'))
        self.assertNoConsent()

    def test_a_goal_file_that_the_user_excluded_is_refused(self):
        self.agree(*MODELS, '--exclude', '.goal/tools')
        self.material.require_consent(self.repo, self.build('.goal/tools')[0])
        self.assertIn('.goal/tools/t.py', self.assertNoConsent())

    def test_consent_names_only_the_goal_parts_that_were_agreed(self):
        self.ok('list', *MODELS, '--exclude', '.goal/tools')
        out = self.ok('consent')
        self.assertIn('.goal/brief.md, .goal/check-done.sh', out)
        self.assertNotIn('.goal/tools', out)

    def test_a_broken_record_counts_as_the_first_time(self):
        self.agree()
        shutil.rmtree(self.repo / '.goal/outside')  # a new task, which has only the record of the project
        path = self.material.remembered_path(self.repo)
        good = json.loads(path.read_text(encoding='utf-8'))
        broken = ('{', '[]', '{}', b'\xff', json.dumps({**good, 'files': 5}),
                  json.dumps({**good, 'exclude': [1]}), json.dumps({**good, 'grok_model': None}))
        for text in broken:
            with self.subTest(text):
                path.write_bytes(text if isinstance(text, bytes) else text.encode())
                self.assertIsNone(self.material.load_remembered(self.repo))
                self.assertIn('--codex-model', self.refused(1, 'list'))

    def test_without_team_task_it_says_so(self):
        alone = self.temp / 'alone/goal-preflight/scripts'
        shutil.copytree(SCRIPTS, alone)
        done = subprocess.run([sys.executable, str(alone / 'outside_check.py'), 'list'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, '')
        self.assertRegex(done.stderr, r'\Aoutside check is not available: [^\n]+\n\Z')

    def test_outside_a_git_project_it_says_so(self):
        self.enter(self.temp)
        self.refused(1, 'list', *MODELS)


class SendCase(OutsideCase):
    def setUp(self):
        super().setUp()
        import grok_isolation
        import isolation_check
        import outside_send
        self.send = outside_send
        self.grok_home = self.temp / 'grok-home'
        self.sessions = self.grok_home / 'sessions'
        self.write('.grok/vendor/rg-1', 'search tool\n', root=self.home)
        self.real_scan, self.scanned = self.material.tt_repo.scan, []
        passed = [('read', True, '')]
        for patcher in (mock.patch.dict(os.environ, {'GOAL_PREFLIGHT_GROK_HOME': str(self.grok_home)}),
                        # The real checks start the real programs.
                        mock.patch.object(isolation_check, 'run_checks', return_value=passed),
                        mock.patch.object(grok_isolation, 'run_checks', return_value=passed),
                        # The real scanner takes about a second; the tests of secrets use it.
                        mock.patch.object(self.material.tt_repo, 'scan', self.scanned.append)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.checks = {'codex': isolation_check, 'grok': grok_isolation}
        for name in ('codex', 'grok'):
            self.install(name)
        self.write('.goal/evidence/outside-claude.md', 'CLAUDE-TAG\n')
        # What another task left in the shared folder.
        self.write('sessions/other/id/chat_history.jsonl', 'x', root=self.grok_home)
        self.consent()
        # A shell starts programs in the background with this one ignored, and ignored signals stay ignored.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))

    def consent(self, *exclude):
        """What list and consent would record, without running them."""
        self.material.save_record(self.repo / '.goal/outside/consent.json', {
            'codex_model': 'codex-demo', 'codex_effort': 'medium', 'grok_model': 'grok-demo', 'exclude': list(exclude),
            'files': self.material.tt_repo.list_files(self.repo, [*exclude, '.goal']), 'date': '2027-01-01'})

    def install(self, agent):
        (self.bin / agent).unlink(missing_ok=True)
        (self.bin / agent).symlink_to(AGENT_FILE)
        self.plan(agent, holes=[hole(f'{agent}-tag')])

    def plan(self, agent, **behaviour):
        self.write(f'{agent}.json', json.dumps(behaviour), root=self.temp)

    def started(self, agent):
        return len(list((self.temp / f'{agent}-calls').glob('*')))

    def received(self, agent, number, name):
        return (self.temp / f'{agent}-calls/{number}' / name).read_text(encoding='utf-8')

    def evidence(self, name):
        return json.loads((self.repo / '.goal/evidence' / name).read_text(encoding='utf-8'))

    def rounds(self):
        return self.saved('calls.json')['rounds']

    def assertNothingLeft(self):
        self.assertEqual(list((self.temp / 'scratch').iterdir()), [])
        self.assertEqual(sorted(path.name for path in self.sessions.iterdir()), ['other', 'tmp'])
        self.assertEqual(list((self.sessions / 'tmp').iterdir()), [])
        self.assertTrue((self.sessions / 'other/id/chat_history.jsonl').exists())

    def assertNotSent(self):
        self.assertEqual((self.started('codex'), self.started('grok')), (0, 0))
        self.assertFalse((self.repo / '.goal/outside/calls.json').exists())


class SendTests(SendCase):
    def test_both_answers_are_recorded(self):
        out = self.ok('send')
        for agent, model, cost in (('codex', 'codex-demo', None), ('grok', 'grok-demo-build', 0.07)):
            self.assertEqual(self.evidence(f'outside-{agent}-1.json'), {'holes': [hole(f'{agent}-tag')]})
            self.assertEqual(self.evidence('outside-1.json')[agent],
                             {'status': 'answered', 'reason': None, 'model': model, 'cost_usd': cost})
            self.assertRegex(out, rf'{agent.title()}: answered, 1 hole, model {model}, cost ')
            self.assertIn(f'.goal/evidence/outside-{agent}-1.json', out)
        self.assertIn('0.07 USD', out)
        self.assertNotIn('-tag', out)
        self.assertEqual(self.rounds(), [['codex', 'grok']])
        self.assertNothingLeft()

    def test_it_also_runs_as_a_program(self):
        with mock.patch.object(sys, 'argv', ['outside_check.py', 'send']), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as ended:
            runpy.run_path(str(SCRIPTS / 'outside_check.py'), run_name='__main__')
        self.assertEqual(ended.exception.code, 0)
        self.assertEqual(self.rounds(), [['codex', 'grok']])

    def test_nothing_is_sent_before_claude_has_written_its_own_list(self):
        own = self.repo / '.goal/evidence/outside-claude.md'
        for prepare in (own.unlink, lambda: own.write_text(' \n')):
            prepare()
            self.assertIn('outside-claude.md', self.refused(1, 'send'))
            self.assertNotSent()

    def test_nothing_is_copied_or_sent_without_consent(self):
        self.agree()
        self.ok('list')
        with mock.patch.object(self.send, 'build_copy') as copied:
            self.assertIn('not agreed', self.refused(1, 'send'))
        copied.assert_not_called()
        self.assertNotSent()

    def test_a_consent_that_is_taken_back_or_changed_meanwhile_does_not_count(self):
        self.write('data/a.csv', 'x\n')
        for agent in ('codex', 'grok'):
            for what, commands in (('taken back', (('list', *MODELS),)),
                                   ('changed', (('list', *MODELS, '--exclude', 'data'), ('consent',)))):
                with self.subTest(what, agent=agent):
                    self.consent()

                    def check(*_):
                        for command in commands:
                            self.ok(*command)
                        return [('read', True, '')]
                    (self.codex_home / 'isolation.json').unlink(missing_ok=True)
                    (self.grok_home / 'isolation.json').unlink(missing_ok=True)
                    with mock.patch.object(self.checks[agent], 'run_checks', check):
                        text = self.refused(1, 'send')
                    self.assertIn('nothing was sent and no round was used, because the consent was taken back or changed', text)
                    self.assertNotSent()

    def test_a_new_project_file_is_not_sent(self):
        self.write('new.py', 'x\n')
        self.assertIn('new.py', self.refused(1, 'send'))
        self.assertNotSent()
        self.assertEqual(self.scanned, [])

    def test_what_the_user_excluded_is_not_sent(self):
        self.write('data/a.csv', 'x\n')
        self.agree(*MODELS, '--exclude', 'data', '--exclude', '.goal/tools')
        self.ok('send')
        for agent in ('codex', 'grok'):
            copy = self.temp / f'{agent}-calls/1/copy'
            self.assertTrue((copy / 'app.py').exists())
            self.assertFalse((copy / 'data').exists() or (copy / '.goal/tools').exists())

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_a_secret_stops_both(self):
        for name in ('app.py', '.goal/tools/t.py'):
            with self.subTest(name), mock.patch.object(self.material.tt_repo, 'scan', self.real_scan):
                path = self.repo / name
                before = path.read_text(encoding='utf-8')
                self.write(name, f'token = "{FAKE_SECRET}"\n')
                text = self.refused(1, 'send')
                self.assertIn(name, text)
                self.assertNotIn(FAKE_SECRET, text)
                self.assertNotSent()
                path.write_text(before, encoding='utf-8')
        self.assertEqual(list((self.temp / 'scratch').iterdir()), [])

    def test_a_scan_that_did_not_finish_stops_both(self):
        self.uninstall('gitleaks')
        with mock.patch.object(self.material.tt_repo, 'scan', self.real_scan):
            self.assertIn('did not complete', self.refused(1, 'send'))
        self.assertNotSent()

    def test_without_the_task_or_the_check_nothing_is_sent(self):
        for name in ('.goal/brief.md', '.goal/check-done.sh'):
            path = self.repo / name

            def linked():
                path.unlink()
                path.symlink_to(self.repo / 'app.py')
            for reason, change in (('excluded', lambda: self.consent(name)), ('no such file', path.unlink), ('symlink', linked),
                                   ('over 1 MiB', lambda: path.write_text('x' * (1024 * 1024 + 1))),
                                   ('not UTF-8', lambda: path.write_bytes(b'\xff'))):
                with self.subTest(name, reason=reason):
                    change()
                    text = self.refused(1, 'send')
                    self.assertIn(f'{name}: ', text)
                    self.assertIn(reason, text)
                    path.unlink(missing_ok=True)
                    path.write_text('x\n')
                    self.consent()
        self.assertNotSent()
        self.assertEqual(self.scanned, [])

    def test_kept_back_content_does_not_leave_through_the_goal_tools(self):
        self.write('.gitignore', '.env\nignored.txt\n*.db\ndeps/\n')
        kept = {'data/customers.csv': 'name,phone\n', 'data/raw/dump.db': 'git ignores this\n', '.env': 'KEY=abc\n',
                'deps/a/.env.local': 'KEY=def\n', 'data/inner/b.txt': 'in a repository of its own\n', 'data/twin.txt': 'also in the project\n',
                '.goal/tools/.env': 'KEY=ghi\n'}
        for name, text in kept.items():
            self.write(name, text)
        self.write('twin.txt', 'also in the project\n')
        self.git('init', '-q', cwd=self.repo / 'data/inner')
        self.consent('data')
        for name, text in kept.items():
            with self.subTest(name):
                self.write('.goal/tools/fixture.csv', text)
                shown = self.refused(1, 'send')
                self.assertIn(f'.goal/tools/fixture.csv has the content of {name}', shown)
                self.assertNotIn(text.strip(), shown)
        self.assertNotSent()
        self.assertEqual(self.scanned, [])

    def test_blank_and_different_files_are_no_kept_back_content(self):
        self.write('data/blank.txt', '\n')
        self.write('data/a.csv', 'one\n')
        self.write('.env.example', 'KEY=\n')
        (self.repo / 'data/link').symlink_to(self.repo / '.goal/brief.md')
        self.write('.goal/tools/blank.txt', '\n')
        self.write('.goal/tools/b.csv', 'two\n')
        self.write('.goal/tools/c.txt', 'KEY=\n')
        self.consent('data')
        self.ok('send')

    def test_the_prompt_and_the_format_are_scanned_too(self):
        scanned = []
        with mock.patch.object(self.material.tt_repo, 'scan', lambda folders: scanned.extend(
                path.name for folder in folders for path in folder.rglob('*'))):
            self.ok('send')
        self.assertLessEqual({'app.py', 'check-done.sh', 't.py', 'outside-prompt.md', 'outside-answer.json'}, set(scanned))

    def test_both_get_the_same_copy_and_not_each_others_answers(self):
        self.ok('send')
        self.ok('send')
        for number in (1, 2):
            found = []
            for agent in ('codex', 'grok'):
                copy = self.temp / f'{agent}-calls/{number}/copy'
                found.append({path.relative_to(copy).as_posix(): path.read_bytes() for path in copy.rglob('*') if path.is_file()})
            self.assertEqual(found[0], found[1])
            self.assertEqual(set(found[0]), {'.gitignore', 'app.py', '.goal/brief.md', '.goal/check-done.sh', '.goal/tools/t.py'})
            codex, grok = (json.loads(self.received(agent, number, 'argv')) for agent in ('codex', 'grok'))
            prompt = self.received('codex', number, 'stdin')
            self.assertEqual(grok[grok.index('-p') + 1], prompt)
            self.assertTrue(prompt[0].isalpha(), 'Grok takes a leading / as a command')
            # Where Codex writes its answer must be out of reach of Grok.
            self.assertFalse(codex[codex.index('-o') + 1].startswith(codex[codex.index('-C') + 1] + '/'))
            sent = json.dumps([codex, grok, prompt]) + str(found)
            for tag in ('codex-tag', 'grok-tag', 'CLAUDE-TAG'):
                self.assertNotIn(tag, sent)

    def test_the_prompt_and_the_format_fit_together(self):
        prompt = (self.send.ASSETS / 'outside-prompt.md').read_text(encoding='utf-8')
        schema = json.loads((self.send.ASSETS / 'outside-answer.json').read_text(encoding='utf-8'))
        fields = {'title', 'change', 'user_sees', 'breaks', 'why_passes'}
        item = schema['properties']['holes']['items']
        self.assertEqual((set(item['properties']), set(item['required'])), (fields, fields))
        self.assertFalse(item['additionalProperties'] or schema['additionalProperties'])
        for words in (*fields, *self.material.GOAL_PARTS, f'{self.send.MAX_HOLES} holes', 'Traditional Chinese'):
            self.assertIn(words, prompt)

    def test_only_the_first_holes_are_kept(self):
        self.plan('grok', holes=[hole(str(number)) for number in range(11)])
        out = self.ok('send')
        self.assertEqual([item['title'] for item in self.evidence('outside-grok-1.json')['holes']], list('01234567'))
        self.assertIn('Grok named 11 holes; only the first 8 were kept', out)

    def test_an_answer_cannot_control_the_terminal_or_break_the_record(self):
        self.plan('codex', holes=[hole('中文\ud800\x1b[2J')])
        self.plan('grok', exit=1, error='bad \x1b[2J\u202e')
        out = self.ok('send')
        self.assertFalse([c for c in out if c != '\n' and not c.isprintable()])
        self.assertIn('bad \\x1b[2J', out)
        self.assertEqual(self.evidence('outside-codex-1.json')['holes'][0]['title'], '中文\ud800\x1b[2J')
        self.assertIn('中文', (self.repo / '.goal/evidence/outside-codex-1.json').read_text(encoding='utf-8'))


class AbsentTests(SendCase):
    def absent(self, agent):
        entry = self.evidence('outside-1.json')[agent]
        self.assertEqual((entry['status'], entry['cost_usd']), ('absent', None))
        return entry['reason']

    def impatient(self, agent):
        """Shorten the limit for the call of this agent only, if the call gets the limit for calls."""
        agents = self.send.tt_agents
        run = agents.run

        def shorter(argv, stdin, cwd, env, timeout=None):
            return run(argv, stdin, cwd, env, 2 if argv[0] == agent and timeout == 601 else timeout)
        return mock.patch.multiple(agents, run=shorter, CALL_TIMEOUT=601)

    def test_an_unexpected_error_does_not_lose_the_other_answer(self):
        for number, (agent, other) in enumerate((('codex', 'grok'), ('grok', 'codex')), 1):
            with self.subTest(agent), mock.patch.object(self.send, f'call_{agent}', side_effect=RuntimeError('odd')):
                self.ok('send')
                record = self.evidence(f'outside-{number}.json')
                self.assertEqual((record[agent]['reason'], record[other]['status']), ('RuntimeError: odd', 'answered'))

    def test_a_reason_says_whom_it_is_about(self):
        """The words of each check are about one agent, and the other one was called."""
        for agent, other in (('codex', 'grok'), ('grok', 'codex')):
            with self.subTest(agent), mock.patch.object(self.checks[agent], 'run_checks', return_value=[('reads', False, 'leaked')]):
                (self.codex_home / 'isolation.json').unlink(missing_ok=True)
                (self.grok_home / 'isolation.json').unlink(missing_ok=True)
                (self.repo / '.goal/outside/calls.json').unlink(missing_ok=True)
                out = self.ok('send')
                for text in (out, self.absent(agent)):
                    self.assertIn(f'{agent.title()} was not called', text)
                if agent == 'codex':
                    self.assertIn('this is about Codex only', out)
                else:
                    self.assertNotIn('nothing was sent', out)

    def test_one_absent_does_not_stop_the_other(self):
        """For each agent: what goes wrong, what the reason says, and whether a call was used."""
        denied = mock.Mock(side_effect=PermissionError(13, 'Permission denied', 'vendor'))

        def cases(agent):
            check = self.checks[agent]
            yield 'not installed', lambda: self.uninstall(agent), f'{agent} is not installed', 0
            yield 'not logged in', lambda: self.write(f'{agent}-logged-out', '', root=self.temp), 'not logged in', 0
            yield 'isolation', mock.patch.object(check, 'run_checks', return_value=[('reads', False, 'leaked')]), 'leaked', 0
            yield 'system error', mock.patch.object(check, 'run_checks', denied), 'Permission denied', 0
            yield 'timeout', self.impatient(agent), 'did not finish', 1
            yield 'no JSON', lambda: self.plan(agent, raw='sorry'), 'no usable answer', 1
            yield 'deep JSON', lambda: self.plan(agent, raw='[' * 200_000), 'no usable answer', 1
            yield 'wrong fields', lambda: self.plan(agent, holes=[{'title': 'x'}]), 'missing', 1
            yield 'exit code', lambda: self.plan(agent, exit=7, error='limit reached'), 'limit reached', 1
        for agent, other in (('codex', 'grok'), ('grok', 'codex')):
            for name, change, reason, calls in cases(agent):
                with self.subTest(name, agent=agent):
                    for path in (self.repo / '.goal/outside/calls.json', self.temp / f'{agent}-logged-out'):
                        path.unlink(missing_ok=True)
                    for path in (self.repo / '.goal/evidence').glob('*.json'):
                        path.unlink()
                    for path in (self.codex_home, self.grok_home):
                        (path / 'isolation.json').unlink(missing_ok=True)
                    for folder in ('codex-calls', 'grok-calls'):
                        shutil.rmtree(self.temp / folder, ignore_errors=True)
                    for program in ('codex', 'grok'):
                        self.install(program)
                    if name == 'timeout':
                        self.plan(agent, sleep=60)
                    if callable(change) and not hasattr(change, '__enter__'):
                        change()
                        change = contextlib.nullcontext()
                    with change:
                        out = self.ok('send')
                    self.assertIn(reason, self.absent(agent))
                    self.assertIn(f'{agent.title()}: absent', out)
                    self.assertIn(reason, out)
                    self.assertFalse((self.repo / f'.goal/evidence/outside-{agent}-1.json').exists())
                    self.assertEqual((self.started(agent), self.started(other)), (calls, 1))
                    self.assertEqual(self.evidence('outside-1.json')[other]['status'], 'answered')
                    self.assertEqual(self.rounds(), [['codex', 'grok'] if calls else [other]])
                    self.assertNothingLeft()

    def test_both_absent_exits_3(self):
        for agent in ('codex', 'grok'):
            self.plan(agent, exit=1)
        self.refused(3, 'send')
        self.assertEqual(self.rounds(), [['codex', 'grok']])
        self.assertEqual({entry['status'] for entry in self.evidence('outside-1.json').values()}, {'absent'})

    def test_when_neither_is_ready_no_round_is_used_up(self):
        for agent in ('codex', 'grok'):
            self.write(f'{agent}-logged-out', '', root=self.temp)
        for _ in range(3):
            self.assertIn('No round was used up', self.refused(3, 'send'))
        self.assertNotSent()
        self.assertIn('not logged in', self.absent('codex'))
        self.assertIn('not logged in', self.absent('grok'))
        (self.temp / 'codex-logged-out').unlink()
        self.ok('send')
        self.assertEqual(self.rounds(), [['codex']])

    def test_a_busy_grok_folder_makes_grok_absent(self):
        before = (self.grok_home / 'config.toml').exists()
        with open(self.grok_home / 'goal-preflight.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.ok('send')
        self.assertIn('another', self.absent('grok'))
        self.assertEqual(self.started('grok'), 0)
        # The other run relies on the settings in there.
        self.assertEqual((self.grok_home / 'config.toml').exists(), before)

    def test_the_grok_folder_is_locked_during_the_checks_and_the_call(self):
        probe = (f'{sys.executable} -c "import fcntl; fcntl.flock(open({str(self.grok_home / "goal-preflight.lock")!r}), '
                 f'fcntl.LOCK_EX | fcntl.LOCK_NB)" 2>/dev/null; echo $? >> {self.temp}/locked')

        def check():
            os.system(probe)
            return [('read', True, '')]
        self.plan('grok', during=probe)
        with mock.patch.object(self.checks['grok'], 'run_checks', check):
            self.ok('send')
        os.system(probe)
        self.assertEqual((self.temp / 'locked').read_text().split(), ['1', '1', '0'])

    def test_a_grok_folder_that_no_rule_can_close_costs_no_call(self):
        with mock.patch.dict(os.environ, {'GOAL_PREFLIGHT_GROK_HOME': str(self.temp / 'grok (new)')}):
            self.ok('send')
        self.assertIn('no rule can keep', self.absent('grok'))
        self.assertEqual(self.rounds(), [['codex']])

    def test_the_users_own_grok_folder_is_left_alone(self):
        with mock.patch.dict(os.environ, {'GOAL_PREFLIGHT_GROK_HOME': str(self.home / '.grok')}):
            self.ok('send')
        self.assertIn('own Grok folder', self.absent('grok'))
        self.assertEqual([path.name for path in (self.home / '.grok').iterdir()], ['vendor'])


class RoundTests(SendCase):
    def test_a_third_round_is_refused(self):
        self.ok('send')
        self.ok('send')
        self.assertTrue((self.repo / '.goal/evidence/outside-codex-2.json').exists())
        with mock.patch.object(self.send, 'build_copy') as copied:
            self.assertIn('2 rounds', self.refused(1, 'send'))
        copied.assert_not_called()
        self.assertEqual(self.started('codex') + self.started('grok'), 4)

    def test_a_new_consent_does_not_give_new_rounds(self):
        self.ok('send')
        self.agree(*MODELS)
        self.ok('send')
        self.agree()
        self.refused(1, 'send')

    def test_a_broken_count_is_not_zero(self):
        path = self.repo / '.goal/outside/calls.json'
        for text in (b'', b'{', b'\xff', b'[]', b'{}', b'{"rounds": 0}', b'{"rounds": [[]]}', b'{"rounds": ["codex"]}',
                     b'{"rounds": [["codex", "codex"]]}', b'{"rounds": [["other"]]}', b'{"rounds": [[{}]]}'):
            with self.subTest(text):
                path.write_bytes(text)
                self.assertIn('calls.json', self.refused(1, 'send'))
                self.assertEqual(path.read_bytes(), text)
        path.unlink()
        path.mkdir()
        self.assertIn('calls.json', self.refused(1, 'send'))
        self.assertEqual(self.started('codex') + self.started('grok'), 0)

    def test_two_at_the_same_time_are_refused(self):
        with open(self.repo / '.goal/outside/send.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn('still running', self.refused(1, 'send'))
        self.assertNotSent()

    def test_a_file_changed_during_the_call_voids_the_round(self):
        for number, name in enumerate(('app.py', '.goal/check-done.sh'), 1):
            with self.subTest(name):
                self.plan('grok', during=f'echo changed >> {self.repo / name}')
                text = self.refused(1, 'send')
                self.assertIn(f'during the calls: {name}', text)
                for agent, cost in (('codex', None), ('grok', 0.07)):
                    self.assertFalse((self.repo / f'.goal/evidence/outside-{agent}-{number}.json').exists())
                    entry = self.evidence(f'outside-{number}.json')[agent]
                    self.assertEqual((entry['status'], entry['cost_usd']), ('absent', cost))
                    self.assertIn(name, entry['reason'])
                self.assertEqual(len(self.rounds()), number)
                self.assertNothingLeft()

    def test_a_file_changed_before_the_call_uses_no_round(self):
        for agent in ('codex', 'grok'):
            for name in ('app.py', '.goal/check-done.sh', 'new.py'):
                with self.subTest(name, agent=agent):
                    def check(*_):
                        with open(self.repo / name, 'a') as handle:
                            handle.write('# changed\n')
                        return [('read', True, '')]
                    (self.codex_home / 'isolation.json').unlink(missing_ok=True)
                    (self.grok_home / 'isolation.json').unlink(missing_ok=True)
                    with mock.patch.object(self.checks[agent], 'run_checks', check):
                        text = self.refused(1, 'send')
                    self.assertIn(f'before the calls: {name}', text)
                    self.assertNotSent()
                    (self.repo / 'new.py').unlink(missing_ok=True)

    def test_files_that_cannot_be_compared_void_the_round(self):
        self.plan('grok', during=f'rm -rf {self.repo}/.git')
        self.refused(1, 'send')
        self.assertIn('cannot be compared', self.evidence('outside-1.json')['codex']['reason'])

    def test_its_own_records_are_no_change(self):
        # Without the ignore file git shows the records, and here it even tracks one.
        (self.repo / '.goal/.gitignore').unlink()
        self.write('.goal/outside/calls.json', '{"rounds": [["codex"]]}')
        self.git('add', '-f', '.goal/outside/calls.json')
        self.ok('send')
        self.assertEqual(self.evidence('outside-2.json')['codex']['status'], 'answered')

    def test_a_temporary_folder_in_the_project_is_refused(self):
        (self.repo / 'scratch').mkdir()
        with mock.patch.object(tempfile, 'tempdir', str(self.repo / 'scratch')):
            self.assertIn('TMPDIR', self.refused(1, 'send'))
        self.assertNotSent()
        self.assertEqual(list((self.repo / 'scratch').iterdir()), [])


class CleanupTests(SendCase):
    def signal_once_both_run(self, agent, other, number, answered=False):
        """Or, when the other one has `answered`, once it has ended."""
        ready = self.temp / f'{other}-calls/1/pid'
        ended = f'while kill -0 $(cat {ready}) 2>/dev/null; do sleep 0.02; done; ' if answered else ''
        self.plan(other, sleep=0 if answered else 60)
        self.plan(agent, sleep=60, during=f'while [ ! -s {ready} ]; do sleep 0.02; done; {ended}kill -{int(number)} {os.getpid()}')

    def assertInterrupted(self, started=True):
        begun = time.monotonic()
        code, out, err = self.cli('send')
        self.assertLess(time.monotonic() - begun, 30, 'it waited for the agents instead of stopping them')
        self.assertEqual(code, 130, out + err)
        self.assertIn('Round 1 was interrupted and counts', err)
        self.assertEqual(self.rounds(), [['codex', 'grok']])
        # A call that was missed would start its program only now.
        for thread in threading.enumerate():
            if thread is not threading.current_thread() and not thread.daemon:
                thread.join(20)
        for agent in ('codex', 'grok'):
            self.assertEqual(self.started(agent), int(started))
            if started:
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(self.received(agent, 1, 'pid')), 0)
            self.assertIn('interrupted', self.evidence('outside-1.json')[agent]['reason'])
        self.assertNothingLeft()

    def reset(self):
        (self.repo / '.goal/outside/calls.json').unlink(missing_ok=True)
        for agent in ('codex', 'grok'):
            shutil.rmtree(self.temp / f'{agent}-calls', ignore_errors=True)

    def test_an_interrupted_round_counts_and_leaves_nothing(self):
        before = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        # Each signal once, and each state of the two calls once.
        for number, agent, other, answered in ((signal.SIGINT, 'codex', 'grok', False), (signal.SIGTERM, 'grok', 'codex', False),
                                               (signal.SIGHUP, 'grok', 'codex', True), (signal.SIGTERM, 'codex', 'grok', True)):
            with self.subTest(number, agent=agent, answered=answered):
                self.reset()
                self.signal_once_both_run(agent, other, number, answered)
                self.assertInterrupted()
        self.assertEqual({number: signal.getsignal(number) for number in before}, before)

    def test_a_second_signal_does_not_disturb_the_cleaning_up(self):
        stop = self.send.tt_agents.stop_all
        self.signal_once_both_run('grok', 'codex', signal.SIGTERM)

        def again():
            os.kill(os.getpid(), signal.SIGINT)
            stop()
        with mock.patch.object(self.send.tt_agents, 'stop_all', again):
            self.assertInterrupted()

    def test_a_call_that_is_being_started_is_not_missed(self):
        submit = ThreadPoolExecutor.submit
        for last in (1, 2):
            with self.subTest(last):
                self.reset()
                submitted = []

                def interrupted(pool, *args):
                    future = submit(pool, *args)
                    submitted.append(future)
                    if len(submitted) == last:
                        os.kill(os.getpid(), signal.SIGTERM)
                    return future
                with mock.patch.object(ThreadPoolExecutor, 'submit', interrupted):
                    self.assertInterrupted(started=False)

    def test_a_signal_right_after_the_count_still_leaves_a_record(self):
        save = self.send.save_record

        def interrupted(path, value):
            save(path, value)
            if path.name == 'calls.json':
                os.kill(os.getpid(), signal.SIGINT)
        with mock.patch.object(self.send, 'save_record', interrupted):
            self.assertInterrupted(started=False)

    def test_an_interrupted_scan_ends_first(self):
        # The scanner removes its own temporary files, but not when it is killed.
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number):
                ended = []

                def scan(_):
                    os.kill(os.getpid(), number)
                    ended.append(subprocess.run(['true']).returncode)
                with mock.patch.object(self.material.tt_repo, 'scan', scan):
                    self.assertEqual(self.cli('send')[0], 130)
                self.assertEqual(ended, [0])
                self.assertNotSent()
        self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK, ()), set())

    def test_an_interruption_before_the_round_does_not_count(self):
        with mock.patch.object(self.checks['grok'], 'run_checks', side_effect=KeyboardInterrupt):
            code, _, err = self.cli('send')
        self.assertEqual(code, 130)
        self.assertNotIn('counts', err)
        self.assertNotSent()
        self.assertNothingLeft()

    def test_the_session_is_removed_when_its_name_is_too_long(self):
        deep = self.temp / 'scratch' / ('ü' * 60)
        deep.mkdir()
        self.write('sessions/copy-other/.cwd', '/another/copy', root=self.grok_home)
        with mock.patch.object(tempfile, 'tempdir', str(deep)):
            self.ok('send')
        self.assertEqual(sorted(path.name for path in self.sessions.iterdir()), ['copy-other', 'other', 'tmp'])

    def test_a_session_that_cannot_be_removed_is_reported(self):
        self.addCleanup(self.sessions.chmod, 0o700)
        for number, behaviour in enumerate(({}, {'exit': 1}), 1):
            with self.subTest(behaviour):
                self.sessions.chmod(0o700)
                self.plan('grok', during=f'chmod 500 {self.sessions}', **behaviour)
                code, out, err = self.cli('send')
                self.assertEqual(code, 0)
                for text in (err, json.dumps(self.evidence(f'outside-{number}.json')['grok'])):
                    self.assertRegex(text, r'%2F\S* \(could not be removed')
                    self.assertRegex(text, r'session_search\.sqlite \(could not be removed')
                    self.assertIn(str(self.sessions), text)
        self.assertEqual(self.evidence('outside-1.json')['grok']['status'], 'answered')

    def test_the_search_index_and_the_temporary_files_are_removed(self):
        """In every outcome, also those of an earlier run, and without following a link."""
        kept = self.write('elsewhere/kept.txt', 'x', root=self.temp)
        for outcome, behaviour in (('answered', {}), ('failed', {'exit': 1}), ('interrupted', None)):
            with self.subTest(outcome):
                self.reset()
                for end in ('', '-journal', '-shm', '-wal'):
                    self.write(f'sessions/session_search.sqlite{end}', 'an older prompt', root=self.grok_home)
                self.write('sessions/tmp/grok-sessions-0/id/read.txt', 'x', root=self.grok_home)
                (self.sessions / 'tmp/folder').symlink_to(kept.parent)
                (self.sessions / 'tmp/file').symlink_to(kept)
                if behaviour is None:
                    self.signal_once_both_run('grok', 'codex', signal.SIGTERM)
                else:
                    self.plan('grok', **behaviour)
                code, _, err = self.cli('send')
                self.assertEqual(code, 130 if behaviour is None else 0)
                self.assertNotIn('WARNING', err)
                self.assertNothingLeft()
                self.assertTrue(kept.exists())

    def test_temporary_files_that_cannot_be_removed_are_reported(self):
        temp, kept = self.sessions / 'tmp', self.write('elsewhere/kept.txt', 'x', root=self.temp)
        self.plan('grok', during=f'mkdir {temp}/closed && touch {temp}/closed/x && chmod 500 {temp}/closed')
        self.addCleanup(lambda: (temp / 'closed').is_dir() and (temp / 'closed').chmod(0o700))
        self.assertRegex(self.cli('send')[2], r'WARNING: .*tmp/closed \(could not be removed')
        self.assertFalse((temp / 'grok-sessions-1').exists())
        (temp / 'closed').chmod(0o700)
        self.plan('grok', during=f'rm -rf {temp} && ln -s {kept.parent} {temp}')
        self.assertRegex(self.cli('send')[2], r'WARNING: .*: tmp \(is a link')
        self.assertTrue(kept.exists())

    def test_files_elsewhere_that_name_the_copy_are_reported(self):
        events = self.write('sessions/sandbox-events.jsonl', '', root=self.grok_home)
        self.write('auth.json', '{}', root=self.grok_home)
        home = self.grok_home
        self.plan('grok', during=f'mkdir {home}/cache; pwd -P > {home}/cache/plain; ls {self.sessions} | grep %2F > {home}/cache/encoded; '
                                 f'echo nothing > {home}/cache/harmless; pwd -P > {home}/cache/old; touch -t 202001010000 {home}/cache/old; '
                                 # The login is never read, and the last two hold the path after every run.
                                 f'pwd -P > {home}/auth.json; pwd -P > {home}/vendor/x; pwd -P > {events}; '
                                 f'ln -s {home}/cache/old {home}/cache/link')
        code, _, err = self.cli('send')
        self.assertEqual(code, 0)
        self.assertRegex(err, r'WARNING: .*path of the copy.*: cache/encoded, cache/plain\n')
        self.assertEqual(self.evidence('outside-1.json')['grok']['status'], 'answered')
        self.assertIn('cache/plain', self.evidence('outside-1.json')['grok']['warning'])

    def test_anything_else_that_is_new_in_the_sessions_is_reported(self):
        """In every outcome, and only if it is new."""
        move = f'cd {self.sessions} && mv %2F* elsewhere'
        for outcome, behaviour in (('answered', {}), ('failed', {'exit': 1}), ('interrupted', None)):
            with self.subTest(outcome):
                self.reset()
                if behaviour is None:
                    self.signal_once_both_run('grok', 'codex', signal.SIGTERM)
                    plan = json.loads((self.temp / 'grok.json').read_text())
                    self.plan('grok', **{**plan, 'during': f"{move}; {plan['during']}"})
                else:
                    self.plan('grok', during=move, **behaviour)
                code, _, err = self.cli('send')
                self.assertEqual(code, 130 if behaviour is None else 0)
                self.assertRegex(err, f'WARNING: .*{self.sessions}.*: elsewhere')
                self.assertNotRegex(err, r'\bother\b')
                shutil.rmtree(self.sessions / 'elsewhere')

    def test_a_conversation_that_is_nowhere_to_be_found_is_reported(self):
        self.plan('grok', during=f'mv {self.sessions}/%2F* {self.grok_home}/elsewhere')
        self.assertIn('no conversation', self.cli('send')[2])


if __name__ == '__main__':
    unittest.main()
