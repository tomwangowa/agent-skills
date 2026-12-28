"""team-task: agent command lines, the process runner, output validation, isolation bookkeeping."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from team_task_support import RepoCase

FINDING = {'severity': 'major', 'file': 'app.py', 'line': 3, 'problem': 'p', 'impact': 'i',
           'evidence': 'e', 'confidence': 'high'}


class AgentCase(RepoCase):
    def setUp(self):
        super().setUp()
        import tt_agents
        self.tt = tt_agents

    def script(self, name, body):
        path = self.write(f'bin/{name}', f'#!{sys.executable}\n{body}', root=self.temp)
        path.chmod(0o755)
        return path


class ArgvTests(AgentCase):
    def argv(self, copy='/tmp/copy'):
        return self.tt.codex_argv(Path(copy), Path('/s.json'), Path('/o.json'), 'gpt-6.2-sol', 'medium')

    def test_codex_argv_never_sets_sandbox_flag(self):
        # Measured on 0.180.0: `-s read-only` silently cancels the permission profile.
        argv = self.argv()
        for flag in ('-s', '--sandbox', '--add-dir', '--approve-for-me', '-p', '--profile'):
            self.assertNotIn(flag, argv)
        self.assertFalse([a for a in argv if 'dangerously' in a or a.startswith('--sandbox=')])

    def test_codex_argv_disables_every_listed_feature(self):
        argv = self.argv()
        off = {argv[i + 1] for i, a in enumerate(argv) if a == '--disable'}
        self.assertEqual(off, {'apps', 'plugins', 'remote_plugin', 'browser_use', 'computer_use',
                               'multi_agent', 'image_generation', 'memories', 'hooks', 'goals',
                               'tool_suggest', 'view_image'})
        for flag in ('--ignore-user-config', '--ignore-rules', '--strict-config', '--ephemeral',
                     '--no-subagents'):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index('--web-search') + 1], 'disabled')
        self.assertEqual(argv[argv.index('--effort') + 1], 'medium')
        self.assertIn('approval_policy="never"', argv)
        self.assertIn('default_permissions="tt"', argv)
        self.assertEqual(argv[-1], '-')

    def test_permission_profile_allows_only_the_copy(self):
        import tomllib
        copy = '/tmp/it"s \\ here'
        setting = next(a for a in self.argv(copy) if a.startswith('permissions.tt='))
        profile = tomllib.loads(setting)['permissions']['tt']
        self.assertEqual(profile['filesystem'], {':minimal': 'read', ':slash_tmp': 'deny',
                                                 ':tmpdir': 'deny', copy: 'read'})
        self.assertEqual(profile['network'], {'enabled': False})

    def test_codex_gets_no_secrets_from_the_environment(self):
        # Codex can run `env`, and whatever it prints goes to the provider.
        with mock.patch.dict(os.environ, {'GH_TOKEN': 'x', 'MY_SETTING': 'y', 'LANG': 'C'}):
            env = self.tt.codex_env(Path('/h'))
        self.assertEqual((env['CODEX_HOME'], env['LANG'], env['PATH']), ('/h', 'C', os.environ['PATH']))
        self.assertFalse({'GH_TOKEN', 'MY_SETTING'} & set(env))
        self.assertIn('shell_environment_policy.inherit="core"', self.argv())

    def test_omp_argv_has_no_tools(self):
        argv = self.tt.omp_argv(Path('/w'), ['PROMPT.md', 'file-1.py'], 'demo')
        for flag in ('--no-tools', '--no-session', '--no-context-files', '--no-skills', '--no-rules'):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index('--mode') + 1], 'json')
        self.assertEqual(argv[argv.index('--max-cost') + 1], '1')
        self.assertEqual(argv[-2:], ['@PROMPT.md', '@file-1.py'])


class RunTests(AgentCase):
    def test_run_returns_code_and_output(self):
        code, out, err = self.tt.run([sys.executable, '-c',
                                      'import sys; print(sys.stdin.read()); print("e", file=sys.stderr); sys.exit(3)'],
                                     'hello', self.temp, dict(os.environ))
        self.assertEqual((code, out.strip(), err.strip()), (3, 'hello', 'e'))

    def test_missing_program_is_a_failure_not_a_traceback(self):
        code, _, err = self.tt.run(['no-such-program'], None, self.temp, dict(os.environ))
        self.assertEqual(code, 127)
        self.assertIn('no-such-program', err)

    def test_timeout_kills_detached_grandchild(self):
        pids = self.temp / 'pids'
        program = self.script('slow', f'''
import os, subprocess, time
child = subprocess.Popen(["/bin/sleep", "60"], start_new_session=True)
open({str(pids)!r}, "w").write(f"{{os.getpid()}} {{child.pid}}")
time.sleep(60)
''')
        started = time.monotonic()
        code, _, _ = self.tt.run([str(program)], None, self.temp, dict(os.environ), timeout=2)
        self.assertEqual(code, self.tt.TIMED_OUT)
        self.assertLess(time.monotonic() - started, 15)
        time.sleep(0.3)
        for pid in pids.read_text().split():
            state = subprocess.run(['ps', '-o', 'stat=', '-p', pid], capture_output=True, text=True).stdout.strip()
            self.assertTrue(state == '' or state.startswith('Z'), f'{pid} is still running: {state}')


    def test_leftover_background_process_neither_blocks_nor_survives(self):
        started = time.monotonic()
        code, out, _ = self.tt.run(['/bin/sh', '-c', 'sleep 30 & echo $!'], None, self.temp,
                                   dict(os.environ), timeout=20)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(code, 0)
        time.sleep(0.3)
        state = subprocess.run(['ps', '-o', 'stat=', '-p', out.strip()], capture_output=True, text=True).stdout.strip()
        self.assertTrue(state == '' or state.startswith('Z'), state)


class ParseTests(AgentCase):
    def out(self, data):
        return self.write('out.json', data if isinstance(data, str) else json.dumps(data), root=self.temp)

    def assertBad(self, call):
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            call()
        self.assertEqual(caught.exception.code, 5)

    def test_bad_json_missing_field_and_missing_file_are_errors(self):
        good = {'findings': [FINDING], 'prior': []}
        self.assertEqual(self.tt.parse_answer(self.out(good), 'review', 'codex'), good)
        self.assertBad(lambda: self.tt.parse_answer(self.out('not json'), 'review', 'codex'))
        self.assertBad(lambda: self.tt.parse_answer(self.out({'findings': []}), 'review', 'codex'))
        self.assertBad(lambda: self.tt.parse_answer(self.temp / 'absent.json', 'review', 'codex'))
        self.assertBad(lambda: self.tt.parse_answer(self.out({**good, 'extra': 1}), 'review', 'codex'))
        for change in ({'severity': 'critical'}, {'line': '3'}, {'line': True}):
            self.assertBad(lambda: self.tt.parse_answer(
                self.out({'findings': [{**FINDING, **change}], 'prior': []}), 'review', 'codex'))

    def test_parse_omp_reads_final_text_after_reasoning(self):
        good = {'summary': 's', 'approach': [], 'risks': [], 'ideas': []}
        def stream(text):
            content = [{'type': 'thinking', 'thinking': 'hmm'}, {'type': 'text', 'text': text}]
            return 'noise\n' + json.dumps({'type': 'agent_end', 'messages': [{'role': 'assistant', 'content': content}]})
        self.assertEqual(self.tt.parse_omp(stream(json.dumps(good))), good)
        self.assertEqual(self.tt.parse_omp(stream('```json\n' + json.dumps(good) + '\n```')), good)
        self.assertBad(lambda: self.tt.parse_omp(stream('Sure! ' + json.dumps(good))))
        self.assertBad(lambda: self.tt.parse_omp(''))
        self.assertBad(lambda: self.tt.parse_omp(json.dumps({'type': 'agent_end', 'messages': []})))

    def test_omp_model_is_compared_without_the_effort_suffix(self):
        good = {'summary': 's', 'approach': [], 'risks': [], 'ideas': []}
        text = json.dumps({'type': 'agent_end', 'messages': [
            {'model': 'm1', 'content': [{'type': 'text', 'text': json.dumps(good)}]}]})
        for asked in ('p/m1', 'p/m1:high'):
            self.assertEqual(self.tt.parse_omp(text, asked), good)
        self.assertBad(lambda: self.tt.parse_omp(text, 'p/m2'))

    def test_blank_evidence_becomes_minor(self):
        found = self.tt.normalize_findings({'findings': [{**FINDING, 'severity': 'blocker', 'evidence': ' \n'},
                                                         FINDING]}, 1)
        self.assertEqual([f['severity'] for f in found], ['minor', 'major'])
        self.assertEqual(found[0]['downgraded_from'], 'blocker')

    def test_script_assigns_ids(self):
        found = self.tt.normalize_findings({'findings': [FINDING, FINDING]}, 1)
        self.assertEqual([(f['id'], f['status']) for f in found], [('R1-1', 'new'), ('R1-2', 'new')])

    def test_round2_missing_prior_id_is_format_error(self):
        entry = {'id': 'R1-1', 'status': 'resolved', 'reason': 'r'}
        self.tt.require_prior({'prior': [entry]}, ['R1-1'])
        for prior in ([], [entry, entry], [entry, {**entry, 'id': 'R1-9'}]):
            self.assertBad(lambda: self.tt.require_prior({'prior': prior}, ['R1-1']))


class IsolationTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.version = self.write('version', 'codex-cli 1.0', root=self.temp)
        self.script('codex', f'''
import sys
if sys.argv[1:] == ["--version"]: print(open({str(self.version)!r}).read())
elif sys.argv[1:] == ["login", "status"]: sys.exit(0)
else: sys.exit(9)
''')

    def test_version_or_argv_change_requires_new_isolation_check(self):
        import isolation_check
        with mock.patch.object(isolation_check, 'run_checks', return_value=[('read', True, '')]) as checks:
            self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            self.assertEqual(checks.call_count, 1)
            self.tt.ensure_isolated(self.codex_home, 'm2', 'medium')
            self.assertEqual(checks.call_args.args, (self.codex_home, 'm2', 'medium'))
            checks.reset_mock()
            self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            self.version.write_text('codex-cli 1.1')
            self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            self.assertEqual(checks.call_count, 2)
            with mock.patch.object(self.tt, 'DISABLED_FEATURES', ('apps',)):
                self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            self.assertEqual(checks.call_count, 3)
            # A stricter check must not be satisfied by the result of the older one.
            stricter = self.write('isolation_check.py', '# new', root=self.temp)
            self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            with mock.patch.object(isolation_check, '__file__', str(stricter)):
                self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            self.assertEqual(checks.call_count, 5)

    def test_failed_or_empty_isolation_check_blocks_and_is_not_remembered(self):
        import isolation_check
        for result in ([('read outside', False, 'leaked')], []):
            with mock.patch.object(isolation_check, 'run_checks', return_value=result):
                with self.assertRaises(self.tt.TeamTaskError) as caught:
                    self.tt.ensure_isolated(self.codex_home, 'm1', 'medium')
            self.assertEqual(caught.exception.code, 5)
            self.assertFalse((self.codex_home / 'isolation.json').exists())

    def test_missing_home_or_login_explains_the_one_time_step(self):
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.tt.ensure_login(self.temp / 'nowhere')
        self.assertEqual(caught.exception.code, 2)
        self.assertIn('codex login', str(caught.exception))
        self.tt.ensure_login(self.codex_home)
        self.script('codex', 'import sys; sys.exit(1)')
        with self.assertRaises(self.tt.TeamTaskError):
            self.tt.ensure_login(self.codex_home)

    def test_global_agents_file_in_the_dedicated_home_is_refused(self):
        self.write('AGENTS.md', 'be nice', root=self.codex_home)
        with self.assertRaises(self.tt.TeamTaskError) as caught:
            self.tt.ensure_login(self.codex_home)
        self.assertIn('AGENTS.md', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
