"""team-task: start gates, the brief, approvals and the call counter."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from team_task_support import BRIEF, FAKE_SECRET, GITLEAKS, ROOT, RepoCase


class CheckTests(RepoCase):
    def test_check_refuses_default_branch(self):
        self.git('checkout', '-q', 'main')
        text = self.refused(2, 'check', '--purpose', 'add login')
        self.assertIn('/repo-workflow:task-bootstrap add login', text)
        self.assertIn('git worktree add -b', text)  # for users without the repo-workflow plugin

    def hint(self, cwd):
        """Paste the printed command, as the user would, and return where the worktree is."""
        self.enter(cwd)
        line = next(line for line in self.refused(2, 'check').splitlines() if line.startswith('git worktree add'))
        done = subprocess.run(['/bin/sh', '-c', line.replace('<name>', 'demo')], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, f'{line}: {done.stderr}')
        listed = self.git('worktree', 'list', '--porcelain', cwd=cwd).splitlines()
        return next(Path(entry[9:]) for entry in listed if entry.startswith('worktree ') and entry.endswith('/demo'))

    def test_the_printed_command_puts_the_worktree_beside_the_main_repository(self):
        base = self.temp / "Sam's code"
        shutil.copytree(self.repo, base / 'shop')
        self.git('checkout', '-q', 'main', cwd=base / 'shop')
        self.git('clone', '-q', '--bare', str(base / 'shop'), str(base / 'plain.git'))
        self.git('clone', '-q', '--bare', str(base / 'shop'), str(base / 'hidden/.bare'))
        (base / 'data').mkdir()
        self.git('clone', '-q', '--separate-git-dir', str(base / 'data/x'), str(base / 'shop'), str(base / 'split'))
        for repo, folder in (('shop', 'elsewhere/old-name'), ('plain.git', 'plain-tree'), ('hidden/.bare', 'hidden/tree')):
            self.git('worktree', 'add', '-q', '--detach', str(base / folder), cwd=base / repo)
        (base / 'outer').mkdir()
        self.git('init', '-q', '-b', 'main', cwd=base / 'outer')
        self.git('-c', 'protocol.file.allow=always', 'submodule', '--quiet', 'add', str(base / 'shop'), 'part', cwd=base / 'outer')
        self.git('worktree', 'add', '-q', '--detach', str(base / 'part-tree'), cwd=base / 'outer/part')
        for cwd, name in (('elsewhere/old-name', 'shop'), ('plain-tree', 'plain'), ('hidden/tree', 'hidden'), ('split', 'split'),
                          ('outer/part', 'part'), ('part-tree', 'part')):  # a submodule's are not inside the outer project
            with self.subTest(cwd):
                made = self.hint(base / cwd)
                self.assertEqual(made, base / 'worktrees' / name / 'demo')
                # Two of them belong to the same repository.
                self.git('worktree', 'remove', '--force', str(made), cwd=base / cwd)
                self.git('branch', '-D', 'task/demo', cwd=base / cwd)

    def test_check_refuses_detached_head(self):
        self.git('checkout', '-q', '--detach')
        self.assertIn('/repo-workflow:task-bootstrap', self.refused(2, 'check'))

    def test_check_refuses_dirty_tree(self):
        self.write('new.txt', 'x')
        self.assertIn('new.txt', self.refused(2, 'check'))

    def test_check_accepts_clean_task_branch(self):
        self.ok('check')

    def test_check_sees_changes_that_git_was_told_to_hide(self):
        self.git('config', 'status.showUntrackedFiles', 'no')
        self.write('draft.txt', 'x')
        self.assertIn('draft.txt', self.refused(2, 'check'))
        (self.repo / 'draft.txt').unlink()
        for on, off in (('--skip-worktree', '--no-skip-worktree'), ('--assume-unchanged', '--no-assume-unchanged')):
            self.git('update-index', on, 'app.py')
            self.ok('check')
            self.write('app.py', 'local = 1\n')
            self.assertIn('app.py', self.refused(2, 'check'))
            self.write('app.py', 'print("hi")\n')
            self.git('update-index', off, 'app.py')
        (self.repo / 'link').symlink_to('app.py')
        self.git('add', '-A'); self.git('commit', '-qm', 'link')
        self.git('update-index', '--assume-unchanged', 'link')
        self.ok('check')
        (self.repo / 'link').unlink()
        (self.repo / 'link').symlink_to('.gitignore')
        self.assertIn('link', self.refused(2, 'check'))

    def test_check_refuses_second_active_task(self):
        record = self.start()
        self.ok('approve', 'brief', '--quote', 'ok')
        self.assertIn(record.name, self.refused(2, 'check'))
        self.refused(2, 'start', '--brief', self.brief(title='Second'))

    def test_outside_a_repo_is_a_clean_error(self):
        self.enter(self.temp)
        self.refused(2, 'check')


class StartTests(RepoCase):
    def test_record_lives_in_main_checkout_when_run_from_worktree(self):
        tree = self.temp / 'tree'
        self.git('worktree', 'add', '-q', '-b', 'side', str(tree))
        self.enter(tree)
        self.ok('start', '--brief', self.brief())
        self.ok('start', '--brief', self.brief(goal='Changed'))
        self.assertFalse((tree / '.team-task').exists())
        self.assertIn('Changed', (self.record() / 'brief.md').read_text(encoding='utf-8'))
        exclude = (self.repo / '.git/info/exclude').read_text(encoding='utf-8').splitlines()
        self.assertEqual(exclude.count('/.team-task/'), 1)
        self.assertEqual((self.repo / '.gitignore').read_text(encoding='utf-8'), 'ignored.txt\n')
        self.assertEqual(self.git('status', '--porcelain'), '')

    def test_brief_rejects_gemini_model(self):
        self.assertIn('gemini', self.refused(2, 'start', '--brief', self.brief(omp_model='x/Gemini-9')).lower())

    def test_brief_needs_an_exact_omp_model(self):
        # omp matches a bare name loosely, so "flash" could select a Gemini model.
        self.assertIn('provider/model', self.refused(2, 'start', '--brief', self.brief(omp_model='flash')))

    def test_brief_rejects_excluding_the_whole_project(self):
        for name in ('.', './', 'app.py/..'):
            self.refused(2, 'start', '--brief', self.brief(exclude=[name]))

    def test_brief_names_everything_that_is_sent(self):
        text = (self.start() / 'brief.md').read_text(encoding='utf-8')
        part = text.split('## 送出的資料')[1].split('## ')[0]
        for words in ('計畫', '差異', '測試', '假資料'):
            self.assertIn(words, part)

    def test_brief_rejects_an_excluded_link(self):
        self.write('real/users.csv', 'x')
        (self.repo / 'data').symlink_to('real')
        self.git('add', '-A'); self.git('commit', '-qm', 'link')
        self.assertIn('link', self.refused(2, 'start', '--brief', self.brief(exclude=['data'])))

    def test_brief_rejects_unknown_and_missing_fields(self):
        self.assertIn('extra', self.refused(2, 'start', '--brief', self.brief(extra=1)))
        data = json.loads(self.brief().read_text(encoding='utf-8'))
        del data['goal']
        self.assertIn('goal', self.refused(2, 'start', '--brief', self.write('b.json', json.dumps(data), self.temp)))

    def test_brief_rejects_exclude_that_matches_nothing(self):
        # A typo here would silently send the data it was meant to hold back.
        self.assertIn('secrte', self.refused(2, 'start', '--brief', self.brief(exclude=['secrte/'])))

    def test_brief_rejects_paths_outside_the_repo(self):
        self.refused(2, 'start', '--brief', self.brief(omp_files=['../x']))
        self.refused(2, 'start', '--brief', self.brief(omp_files=['/etc/hosts']))

    def test_brief_rejects_omp_file_that_is_excluded(self):
        self.assertIn('app.py', self.refused(2, 'start', '--brief', self.brief(exclude=['app.py'])))


class InstalledTests(RepoCase):
    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_installed_plugin_copy_finds_its_scanner(self):
        copy = self.temp / 'cache/quality-gates/0.0.0'
        shutil.copytree(ROOT / 'plugins/claude/quality-gates', copy)
        env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
        code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import team_task, tt_repo;"
                "tt_repo.scan([Path(sys.argv[2])])")
        folder = self.temp / 'send'
        self.write('a.txt', f'TOKEN = "{FAKE_SECRET}"\n', root=folder)
        run = subprocess.run([sys.executable, '-c', code, str(copy / 'skills/team-task/scripts'), str(folder)],
                             capture_output=True, text=True, env=env)
        self.assertIn('a.txt', run.stderr)
        self.assertNotIn('ModuleNotFoundError', run.stderr)
        self.assertNotIn(FAKE_SECRET, run.stderr + run.stdout)


class ToolTests(RepoCase):
    def test_check_names_everything_that_is_missing_at_once(self):
        self.uninstall('gitleaks', 'omp')
        self.codex_home.rmdir()
        self.git('checkout', '-q', 'main')
        text = self.refused(2, 'check', '--purpose', 'x')
        for words in ('brew install gitleaks', 'codex login', 'omp', 'task-bootstrap x'):
            self.assertIn(words, text)

    def test_installed_but_not_logged_in_stops_instead_of_falling_back(self):
        self.codex_home.rmdir()
        for command in (('check',), ('start', '--brief', self.brief())):
            text = self.refused(2, *command)
            self.assertIn('codex login', text)
            self.assertNotIn('subagent', text)

    def test_missing_agents_are_replaced_and_the_brief_says_so(self):
        for gone, codex, omp in ((('omp',), 'cli', 'subagent'), (('codex',), 'subagent', 'subagent')):
            self.uninstall(*gone)
            self.assertIn('subagent', self.ok('check'))
            record = self.start(omp_model='')
            self.assertEqual(self.state()['agents'], {'codex': codex, 'omp': omp})
            text = (record / 'brief.md').read_text(encoding='utf-8')
            self.assertEqual('代替 Codex' in text, codex == 'subagent')
            self.assertIn('代替 omp', text)
        self.assertIn('0 次外部呼叫', text)
        self.ok('approve', 'brief', '--quote', 'ok')
        self.assertIn('代替 Codex', (record / 'approval.md').read_text(encoding='utf-8'))

    def test_both_installed_means_no_replacement(self):
        self.assertNotIn('subagent', self.ok('check'))
        record = self.start()
        self.assertEqual(self.state()['agents'], {'codex': 'cli', 'omp': 'cli'})
        self.assertNotIn('代替', (record / 'brief.md').read_text(encoding='utf-8'))
        self.assertIn('omp_model', self.refused(2, 'start', '--brief', self.brief(omp_model='')))

    def test_tools_that_change_before_approval_need_a_new_brief(self):
        self.start()
        self.uninstall('omp')
        self.assertIn('start', self.refused(2, 'approve', 'brief', '--quote', 'ok'))
        self.assertEqual(self.state()['stage'], 'draft')


class ApprovalTests(RepoCase):
    def test_brief_changed_after_start_is_refused(self):
        record = self.start()
        data = json.loads((record / 'brief.json').read_text(encoding='utf-8'))
        (record / 'brief.json').write_text(json.dumps({**data, 'goal': 'Other'}), encoding='utf-8')
        self.assertIn('brief', self.refused(2, 'approve', 'brief', '--quote', 'ok'))

    def test_brief_changed_after_approval_is_refused(self):
        record = self.start()
        self.ok('approve', 'brief', '--quote', 'ok')
        (record / 'proposal-claude.md').write_text('mine', encoding='utf-8')
        data = json.loads((record / 'brief.json').read_text(encoding='utf-8'))
        (record / 'brief.json').write_text(json.dumps({**data, 'goal': 'Other'}), encoding='utf-8')
        self.assertIn('brief', self.refused(2, 'propose'))

    def test_baseline_test_failure_stops(self):
        record = self.start(test_command='echo broken; exit 3')
        self.refused(4, 'approve', 'brief', '--quote', 'ok')
        text = (record / 'tests-0.txt').read_text(encoding='utf-8')
        self.assertIn('broken', text)
        self.assertIn('exit code: 3', text)
        self.assertEqual(self.state()['stage'], 'draft')
        self.assertEqual(self.state()['calls'], {})

    def test_approval_records_quote_time_and_hash(self):
        record = self.start()
        self.ok('approve', 'brief', '--quote', '可以，照這樣做')
        text = (record / 'approval.md').read_text(encoding='utf-8')
        self.assertIn('可以，照這樣做', text)
        self.assertRegex(text, r'\d{4}-\d\d-\d\dT\d\d:\d\d')
        self.assertRegex(text, r'[0-9a-f]{64}')
        self.assertEqual((record / 'base-commit.txt').read_text().strip(), self.git('rev-parse', 'HEAD').strip())

    def test_brief_replaced_during_the_baseline_tests_is_not_approved(self):
        # The test command stands in for another process that rewrites the brief meanwhile.
        record = self.start(test_command='sh ../swap.sh')
        self.write('swap.sh', f"sed -i.bak 's/Add a feature/UNAPPROVED/' '{record}/brief.json'", root=self.temp)
        self.refused(2, 'approve', 'brief', '--quote', 'ok')
        self.assertEqual(self.state()['stage'], 'draft')

    def test_the_text_that_the_user_read_is_what_gets_approved(self):
        record = self.start()
        (record / 'brief.md').write_text('something harmless', encoding='utf-8')
        self.assertIn('brief.md', self.refused(2, 'approve', 'brief', '--quote', 'ok'))
        self.start()
        self.ok('approve', 'brief', '--quote', 'ok')

    def test_changed_report_cannot_close_the_task(self):
        record = self.start()
        self.ok('report')
        (record / 'report.md').write_text('all good', encoding='utf-8')
        self.assertIn('report', self.refused(2, 'close', '--decision', 'ok'))
        self.ok('report')
        self.ok('close', '--decision', 'ok')

    def test_start_waits_for_a_running_command(self):
        import team_task
        record = self.start()
        with team_task.command_lock(record.parent):
            self.assertIn('running', self.refused(2, 'start', '--brief', self.brief(goal='Other')))

    def test_files_left_by_the_tests_are_named_and_do_not_lock_the_task(self):
        self.start(test_command='echo x > leftover.log')
        text = self.refused(2, 'approve', 'brief', '--quote', 'ok')
        self.assertIn('leftover.log', text)
        self.assertIn('info/exclude', text)
        (self.repo / '.git/info/exclude').open('a').write('leftover.log\n')
        self.ok('approve', 'brief', '--quote', 'ok')

    def test_edited_brief_or_lost_worktree_can_still_be_closed(self):
        tree = self.temp / 'tree'
        self.git('worktree', 'add', '-q', '-b', 'side', str(tree))
        self.enter(tree)
        record = self.start()
        self.ok('approve', 'brief', '--quote', 'ok')
        (record / 'brief.json').write_text('{}', encoding='utf-8')
        self.refused(2, 'propose')
        self.ok('status')
        self.enter(self.repo)
        self.git('worktree', 'remove', '--force', str(tree))
        self.ok('report')
        report = (record / 'report.md').read_text(encoding='utf-8')
        self.assertIn('brief.json', report)
        self.assertIn(str(tree), report)
        tree.mkdir()  # a plain folder with the old name, as Finder may leave behind
        self.ok('report')
        self.ok('close', '--decision', 'drop')
        self.git('checkout', '-qb', 'next')
        self.ok('check')

    def test_one_task_at_a_time_with_a_bare_repository(self):
        bare = self.temp / 'bare.git'
        self.git('clone', '-q', '--bare', str(self.repo), str(bare))
        for name in ('one', 'two'):
            self.git('worktree', 'add', '-q', '-b', name, str(self.temp / name), 'main', cwd=bare)
        self.enter(self.temp / 'one')
        self.ok('start', '--brief', self.brief())
        self.ok('approve', 'brief', '--quote', 'ok')
        self.assertFalse((self.temp / 'one/.team-task').exists())
        self.enter(self.temp / 'two')
        self.assertIn('active', self.refused(2, 'check'))

    def test_blank_quote_is_refused(self):
        self.start()
        self.refused(2, 'approve', 'brief', '--quote', '  ')

    def test_commands_refuse_to_run_from_another_worktree(self):
        self.start()
        self.git('worktree', 'add', '-q', '-b', 'side', str(self.temp / 'tree'))
        self.enter(self.temp / 'tree')
        self.assertIn('repo', self.refused(2, 'approve', 'brief', '--quote', 'ok'))


class LimitTests(RepoCase):
    def test_new_task_stores_the_limits_and_the_brief_names_them(self):
        text = (self.start() / 'brief.md').read_text(encoding='utf-8')
        self.assertEqual(self.state()['limits'], {'debate': 2, 'review': 4})
        self.assertEqual(self.state()['extra'], {})
        for words in ('最多 7 次', '辯論最多 2 次', '審查最多 4 輪', '最多 8 次外部呼叫'):
            self.assertIn(words, text)
        self.assertIn('debate 0/2, review 0/4', self.ok('status'))

    def test_record_without_limits_keeps_the_old_ones(self):
        import team_task
        self.assertEqual(team_task.limits_of({}), {'debate': 1, 'review': 2})
        self.assertEqual(team_task.allowed_rounds({'extra': {'review': 1}}, 'review'), 3)
        agents = {'codex': 'cli', 'omp': 'cli'}
        text = team_task.render_brief(BRIEF, agents, team_task.limits_of({}), outgoing=True)
        self.assertIn('最多 4 次', text)
        self.assertIn('最多 5 次外部呼叫', text)

    def test_call_names_keep_every_digit(self):
        import team_task
        for name, call in (('debate', ('debate', 1)), ('debate-2', ('debate', 2)), ('review-10', ('review', 10))):
            self.assertEqual(team_task.parse_call(name), call)
            self.assertEqual(team_task.call_name(*call), name)


class CallCounterTests(RepoCase):
    def test_reserve_call_persists_before_spawn_and_refuses_repeats(self):
        import team_task
        record = self.start()
        stages = ('propose', 'debate', 'debate-2', 'review-1', 'review-2', 'review-3', 'review-4')
        for number, stage in enumerate(stages, 1):
            self.assertEqual(team_task.reserve_call(record, stage), number)
            self.assertEqual(self.state()['calls'][stage], 1)
        for stage in ('propose', 'review-4', 'review-5', 'debate-3', 'review-0', 'other'):
            with self.assertRaises(team_task.TeamTaskError) as caught:
                team_task.reserve_call(record, stage)
            self.assertEqual(caught.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
