"""team-task: Grok as an optional proposer, which is asked once and may be absent.

A stand-in plays grok, so nothing is sent and no machine needs the real one. It leaves the same traces in its folder.
"""
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_team_task_flow as flow
from team_task_support import ROOT, SCRIPTS, RepoCase

MODEL = 'grok-demo'
FAKE_GROK = '''
import json, os, pathlib, shutil, sys, time
from urllib.parse import quote
temp, args = pathlib.Path(__file__).absolute().parents[1], sys.argv[1:]  # of the link, because all tests share the file
plan = json.loads((temp / 'grok.json').read_text())
if args == ['--version']: sys.exit(print('grok 1.0'))
if args == ['models']: sys.exit(print('You are not authenticated.' if plan.get('logged_out') else 'You are logged in.'))
value = lambda flag: args[args.index(flag) + 1]
calls = temp / 'grok-calls'; calls.mkdir(exist_ok=True)
here, given = calls / str(len(list(calls.iterdir())) + 1), value('--cwd')
shutil.copytree(given, here)
home = pathlib.Path(os.environ['GROK_HOME'])
for name in (quote(given, safe=''), *plan.get('stray', [])):
    (home / 'sessions' / name).mkdir()
(home / 'sessions/session_search.sqlite').write_text('what it has read')
(here / 'ARGV').write_text(json.dumps(args))
(here / 'PID').write_text(str(os.getpid()))
if 'during' in plan: os.system(plan['during'])
time.sleep(plan.get('sleep', 0))
print(plan.get('raw', json.dumps({'is_error': False, 'result': 'an early draft', 'structured_output': plan.get('data'),
                                  'modelUsage': {plan.get('model', value('-m') + '-build'): {}}, 'total_cost_usd': 0.07})))
print(plan.get('error', ''), file=sys.stderr)
sys.exit(plan.get('exit', 0))
'''


def setUpModule():
    """macOS examines every new program at its first start, which takes longer than most of these tests."""
    global GROK_FILE
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    GROK_FILE = Path(folder.name) / 'grok'
    GROK_FILE.write_text(f'#!{sys.executable}\n{FAKE_GROK}', encoding='utf-8')
    GROK_FILE.chmod(0o755)


class GrokCase(flow.FlowCase):
    __unittest_skip__ = False  # the secret scan is replaced here, so these tests need no scanner

    def setUp(self):
        super().setUp()
        import grok_isolation
        import outside_grok
        import team_task
        self.shared, self.task = outside_grok, team_task
        self.grok_home = self.temp / 'grok-home'
        self.write('.grok/vendor/rg-1', 'search tool\n', root=self.home)
        (self.bin / 'grok').symlink_to(GROK_FILE)
        self.isolation = mock.Mock(return_value=[('ok', True, '')])
        for patcher in (mock.patch.dict(os.environ, {'GOAL_PREFLIGHT_GROK_HOME': str(self.grok_home)}),
                        mock.patch.object(grok_isolation, 'run_checks', self.isolation)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.codex(flow.proposal('CODEX-TAG'), flow.DEBATE, flow.review())
        self.grok()

    def grok(self, **behaviour):
        self.write('grok.json', json.dumps({**flow.proposal('GROK-TAG', ideas=2), **behaviour}), root=self.temp)

    def record(self, root=None):
        """The task at hand, because several follow each other in some tests."""
        found = self.task.active_record(self.repo)
        return found[0] if found else super().record(root)

    def to_briefed(self, **brief):
        super().to_briefed(**{'grok_model': MODEL, **brief})

    def adopt(self):
        """Every idea that was saved, so that the plan can be debated."""
        rows = [{'idea_id': idea['id'], 'source': agent, 'adopted': True, 'reason': f'why-{idea["id"]}'}
                for agent in ('codex', 'omp', 'grok') if (self.record() / f'proposal-{agent}.json').exists()
                for idea in json.loads((self.record() / f'proposal-{agent}.json').read_text())['ideas']]
        self.put('plan.md', 'PLAN-TAG')
        self.put('adoptions.json', rows)
        return rows

    def report(self):
        self.ok('report')
        return (self.record() / 'report.md').read_text(encoding='utf-8')

    def assertNothingLeft(self):
        self.assertEqual([p.name for p in (self.grok_home / 'sessions').iterdir()], ['tmp'])
        self.assertEqual([p.name for p in (self.temp / 'scratch').iterdir()], [])


class BriefTests(GrokCase):
    def text(self, **brief):
        return (self.start(**brief) / 'brief.md').read_text(encoding='utf-8')

    def test_the_brief_says_what_grok_gets_and_counts_its_call(self):
        text = self.text(grok_model=MODEL)
        line = next(line for line in text.splitlines() if line.startswith(f'- Grok：`{MODEL}`'))
        self.assertIn('最多 1 次', line)
        self.assertIn('最多 9 次外部呼叫', text)
        self.assertIn('對話也會送給另一個 xAI 模型取標題', text)
        self.assertIn('相同的專案副本與任務單', text)
        self.ok('approve', 'brief', '--quote', 'ok')
        self.assertIn('Codex、omp、Grok', (self.record() / 'approval.md').read_text(encoding='utf-8'))

    def test_without_a_model_grok_is_not_used_and_not_named(self):
        for brief in ({}, {'grok_model': ''}, {'grok_model': '  '}):
            with self.subTest(brief):
                text = self.text(**brief)
                self.assertIn('最多 8 次外部呼叫', text)
                self.assertNotIn('Grok', text)
        self.ok('approve', 'brief', '--quote', 'ok')
        self.put('proposal-claude.md', 'mine')
        self.ok('propose')
        self.assertNotIn('Grok', self.report())
        self.assertEqual(self.count('grok'), 0)
        self.assertFalse(self.grok_home.exists())

    def test_a_bad_model_name_is_refused(self):
        for model in ('gemini-3-pro', 'grok 4; rm', '--help', ' grok-4'):
            with self.subTest(model):
                self.assertIn('grok_model', self.refused(2, 'start', '--brief', self.brief(grok_model=model)))

    def test_start_says_when_grok_cannot_be_called_yet(self):
        brief = self.brief(grok_model=MODEL)
        self.assertNotIn('NOTE', self.ok('start', '--brief', brief))
        self.grok(logged_out=True)
        self.assertIn('grok login', self.ok('start', '--brief', brief))
        self.uninstall('grok')
        self.assertIn('not installed', self.ok('start', '--brief', brief))
        self.isolation.assert_not_called()  # it is slow, and propose runs it anyway

    def test_only_the_brief_has_a_field_that_may_be_left_out(self):
        """The answers of the AIs are checked with the same code, and nothing may be missing there."""
        def optional(schema):
            inner = [*schema.get('properties', {}).values(), *([schema['items']] if 'items' in schema else [])]
            return set(schema.get('properties', {})) - set(schema.get('required', [])) | {n for s in inner for n in optional(s)}
        found = {path.stem: optional(json.loads(path.read_text())) for path in (ROOT / 'team-task/schema').glob('*.json')}
        self.assertEqual({name: names for name, names in found.items() if names}, {'brief': {'grok_model'}})


class ProposeTests(GrokCase):
    def test_grok_gets_the_copy_of_codex_and_its_answer_is_saved(self):
        self.write('src/deep/part.py', 'DEEP = 1\n')
        self.write('private/people.txt', 'PRIVATE-ROW\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'more')
        self.to_briefed(exclude=['private'])
        self.ok('propose')
        codex, grok = self.temp / 'codex-calls/1', self.temp / 'grok-calls/1'
        for part in ('repo', 'material'):
            content = [{p.relative_to(f / part): p.read_bytes() for p in (f / part).rglob('*') if p.is_file()} for f in (codex, grok)]
            self.assertEqual(*content)
            self.assertTrue(content[0])
        sent = self.sent('grok', 1)
        for tag in ('CLAUDE-TAG', 'CODEX-TAG', 'OMP-TAG', 'PRIVATE-ROW', 'people.txt', '`private`'):
            self.assertNotIn(tag, sent)
        self.assertIn('It works', sent)
        argv = json.loads((grok / 'ARGV').read_text())
        self.assertEqual(argv[argv.index('-m') + 1], MODEL)
        self.assertEqual(argv[argv.index('-p') + 1], (grok / 'PROMPT.md').read_text(encoding='utf-8'))
        self.assertIn('grok', self.scanned[0][0])
        ideas = json.loads((self.record() / 'proposal-grok.json').read_text())['ideas']
        self.assertEqual([(idea['id'], idea['title'], idea['reason'], idea['evidence']) for idea in ideas],
                         [('grok-1', 'GROK-TAG-idea-0', 'r', 'e'), ('grok-2', 'GROK-TAG-idea-1', 'r', 'e')])
        self.assertIn('0.07 USD', (self.record() / 'log-propose-grok.txt').read_text())
        # Three at the same time, and nobody has overwritten what another one noted.
        state = self.state()
        self.assertEqual(state['calls'], {'propose': 1, 'propose-omp': 1, 'propose-grok': 1})
        self.assertEqual((state['omp'], state['grok'], state['stage']), ('answered', 'answered', 'proposed'))
        self.assertNothingLeft()

    def test_grok_is_asked_once_in_the_whole_task(self):
        self.to_briefed()
        self.ok('propose')
        rows = self.adopt()
        self.put('adoptions.json', [row for row in rows if row['idea_id'] != 'grok-2'])
        self.assertIn('grok-2 is not accounted for', self.refused(2, 'debate'))
        self.put('adoptions.json', [{**row, 'source': 'omp'} for row in rows])
        self.assertIn('grok-1 has the wrong source', self.refused(2, 'debate'))
        self.adopt()
        self.ok('debate')
        self.ok('approve', 'plan', '--quote', 'go')
        self.write('app.py', 'print("IMPLEMENTED")\n')
        self.ok('review')
        text = self.report()
        self.assertIn('外部呼叫 5 次。', text)
        self.assertIn('- Grok：GROK-TAG-idea-0（why-grok-1）\n- Grok：GROK-TAG-idea-1（why-grok-2）', text)
        self.ok('close', '--decision', 'fine')
        self.assertEqual((self.count('grok'), self.count('codex')), (1, 3))

    def test_codex_and_omp_as_subagents_leave_grok_an_outside_call(self):
        self.uninstall('codex', 'omp')
        self.to_briefed()
        self.assertIn('最多 1 次外部呼叫', (self.record() / 'brief.md').read_text(encoding='utf-8'))
        out = self.ok('propose')
        self.assertEqual(sorted(self.state()['pending']['roles']), ['codex', 'omp'])
        self.assertNotIn('- grok:', out)
        self.assertTrue((self.record() / 'proposal-grok.json').exists())
        self.assertIn('外部呼叫 1 次，Claude subagent 2 次', self.report())
        for role in ('omp', 'codex'):
            folder = Path(self.state()['pending']['folder']) / role
            (folder / 'answer.json').write_text(json.dumps(flow.proposal(role)['data']))
            self.ok('submit', '--role', role)
        self.assertEqual(self.state()['stage'], 'proposed')
        self.assertNothingLeft()

    def test_a_secret_or_a_failed_codex_check_stops_before_grok(self):
        import isolation_check
        secret = self.task.TeamTaskError('possible secret found', 3)
        for code, patcher in ((3, mock.patch.object(self.task, 'scan', side_effect=secret)),
                              (5, mock.patch.object(isolation_check, 'run_checks', return_value=[('read', False, 'leaked')]))):
            with self.subTest(code):
                if not self.repo.joinpath('.team-task').exists():
                    self.to_briefed()
                with patcher:
                    self.refused(code, 'propose')
                self.assertEqual((self.count('grok'), self.state()['calls']), (0, {}))
        self.ok('propose')  # nothing was used up
        self.assertEqual(self.state()['grok'], 'answered')

    def test_a_file_changed_during_the_call_stops(self):
        self.grok(during=f'echo x >> {self.repo}/app.py')
        self.to_briefed()
        self.assertIn('app.py', self.refused(5, 'propose'))

    def test_another_task_can_use_the_folder_once_grok_has_ended(self):
        lock = self.grok_home / 'goal-preflight.lock'
        probe = (f'{sys.executable} -c "import fcntl; fcntl.flock(open({str(lock)!r}), fcntl.LOCK_EX | fcntl.LOCK_NB)" '
                 f'2>/dev/null; echo $? >> {self.temp}/locked')
        ended = f'for i in $(seq 200); do [ -s {self.temp}/grok-calls/1/PID ] && ! kill -0 $(cat {self.temp}/grok-calls/1/PID) 2>/dev/null && break; sleep 0.05; done'
        self.grok(during=probe)
        # A moment more, because the traces are removed before the folder is free.
        self.codex({**flow.proposal('C'), 'during': f'{ended}; sleep 1; {probe}'})
        self.to_briefed()
        self.ok('propose')
        self.assertEqual((self.temp / 'locked').read_text().split(), ['1', '0'])


class AbsentTests(GrokCase):
    def test_an_absent_grok_does_not_stop_the_task(self):
        """What goes wrong, what the reason says, and how many calls the report counts."""
        self.grok_home.mkdir()
        busy = open(self.grok_home / 'goal-preflight.lock', 'w')
        self.addCleanup(busy.close)
        broken = flow.proposal('G')['data']
        broken['summary'] = 'half \ud800'
        cases = {
            'exit code': (lambda: self.grok(exit=7, error='first line\nlimit \x1b[2Jreached'), 'limit', 3),
            'no JSON': (lambda: self.grok(raw='sorry'), 'not a JSON object', 3),
            'half a character': (lambda: self.grok(data=broken), 'surrogates', 3),
            'wrong fields': (lambda: self.grok(data={'summary': 's'}), 'missing', 3),
            'other model': (lambda: self.grok(model='grok-other'), 'grok-other', 3),
            'timeout': (lambda: self.grok(sleep=60), 'did not finish in time', 3),
            'logged out': (lambda: self.grok(logged_out=True), 'grok login', 2),
            'isolation': (lambda: self.isolation.configure_mock(return_value=[('read', False, 'leaked')]), 'isolation check failed', 2),
            'busy': (lambda: fcntl.flock(busy, fcntl.LOCK_EX), 'another task', 2),
            'not installed': (lambda: self.uninstall('grok'), 'grok is not installed', 2)}
        import tt_agents
        run = tt_agents.run

        def impatient(argv, stdin, cwd, env, timeout=600):
            return run(argv, stdin, cwd, env, 3 if argv[0] == 'grok' and '-p' in argv else timeout)
        for name, (change, reason, calls) in cases.items():
            with self.subTest(name):
                self.grok()
                self.isolation.configure_mock(return_value=[('ok', True, '')])
                (self.grok_home / 'isolation.json').unlink(missing_ok=True)
                fcntl.flock(busy, fcntl.LOCK_UN)
                for agent in ('codex', 'omp'):  # each task starts with the first reply again
                    subprocess.run(['rm', '-rf', str(self.temp / f'{agent}-calls')], check=True)
                self.to_briefed(title=name)
                change()
                with mock.patch.object(tt_agents, 'run', impatient):
                    out = self.ok('propose')
                line = next(line for line in out.splitlines() if line.startswith('Grok is absent: '))
                self.assertIn(reason, line)
                self.assertNotIn('\x1b', line)
                self.assertEqual(self.state()['stage'], 'proposed')
                self.assertFalse((self.record() / 'proposal-grok.json').exists())
                self.adopt()
                self.ok('debate')
                text = self.report()
                self.assertRegex(text, rf'- Grok 缺席：.*{reason}')
                self.assertIn(f'外部呼叫 {calls + 1} 次。', text)
                self.assertNotIn('subagent', text)
                self.ok('close', '--decision', 'next')
                self.assertNothingLeft()

    def test_a_folder_that_cannot_be_named_makes_grok_absent(self):
        with mock.patch.dict(os.environ, {'GOAL_PREFLIGHT_GROK_HOME': '~no-such-account/grok'}):
            self.assertIn('NOTE: Grok cannot be called right now', self.ok('start', '--brief', self.brief(grok_model=MODEL)))
            self.ok('approve', 'brief', '--quote', 'ok')
            self.put('proposal-claude.md', 'mine')
            self.assertIn('Grok is absent: ', self.ok('propose'))
        self.assertEqual((self.state()['stage'], self.count('grok')), ('proposed', 0))

    def test_what_grok_leaves_behind_is_named_in_the_report(self):
        for outcome, behaviour in (('answered', {}), ('absent', {'exit': 1})):
            with self.subTest(outcome):
                self.grok(stray=[f'unknown-{outcome}'], **behaviour)
                subprocess.run(['rm', '-rf', str(self.temp / 'codex-calls'), str(self.temp / 'omp-calls')], check=True)
                self.to_briefed(title=outcome)
                self.ok('propose')
                self.assertEqual(self.state()['grok'], outcome)
                self.report()
                self.assertIn(f'unknown-{outcome}', self.report_part('需要你決定的事'))
                self.assertTrue((self.grok_home / f'sessions/unknown-{outcome}').exists())
                self.ok('close', '--decision', 'next')


class RetryTests(GrokCase):
    def retry(self):
        self.ok('allow-retry', '--stage', 'propose', '--quote', 'again')
        return self.ok('propose')

    def test_a_retry_of_codex_keeps_what_grok_said(self):
        for outcome, behaviour in (('answered', {'sleep': 1}), ('absent', {'exit': 1})):  # Codex fails first, and Grok may finish
            with self.subTest(outcome):
                self.grok(**behaviour)
                subprocess.run(f'rm -rf {self.temp}/*-calls', shell=True, check=True)
                self.codex({**flow.proposal('C'), 'exit': 1}, flow.proposal('C'))
                self.to_briefed(title=outcome)
                self.refused(5, 'propose')
                saved = {name: self.state()[name] for name in ('grok', 'grok_error')}
                self.assertEqual(saved['grok'], outcome)
                self.retry()
                self.assertEqual({name: self.state()[name] for name in saved}, saved)
                self.assertEqual((self.count('grok'), self.count('codex')), (1, 2))
                text = self.report()
                self.assertEqual('Grok 缺席' in text, outcome == 'absent')
                self.assertIn('外部呼叫 4 次', text)
                self.ok('close', '--decision', 'next')

    def test_an_attempt_that_was_lost_in_a_crash_counts_as_absent(self):
        self.to_briefed()
        for stage in ('propose', 'propose-grok'):
            self.task.reserve_call(self.record(), stage)
        self.assertIn('Grok is absent: its only attempt was used', self.retry())
        self.assertEqual((self.count('grok'), self.state()['grok'], self.state()['stage']), (0, 'absent', 'proposed'))

    def interrupt(self, number, others_first):
        """Stop a real command while Grok runs, alone or beside a Codex that runs too."""
        for name in ('codex', 'omp'):
            self.write(f'{name}.json', json.dumps([{**flow.proposal('C'), 'sleep': 0 if others_first else 60}] * 2), root=self.temp)
        self.grok(sleep=60)
        import tt_agents
        signature = tt_agents._signature(self.codex_home, 'gpt-6.2-sol', 'medium')
        self.write('isolation.json', json.dumps(signature), root=self.codex_home)
        self.shared.write_settings(self.grok_home)
        self.write('isolation.json', json.dumps(self.shared._signature(self.grok_home)), root=self.grok_home)
        # A shell starts programs in the background with Ctrl-C ignored, and ignored signals stay ignored.
        # The secret scan is replaced there too, because CI has a scanner only for pull requests.
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import team_task; team_task.scan = lambda folders: None; '
                'sys.exit(team_task.main(["propose"]))')
        process = subprocess.Popen([sys.executable, '-c', code, str(SCRIPTS)],
                                   env={**os.environ, 'TMPDIR': str(self.temp / 'scratch')}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))
        self.addCleanup(process.kill)
        pid, end = self.temp / 'grok-calls/1/PID', time.monotonic() + 40
        while time.monotonic() < end and not (pid.exists() and pid.read_text() and self.count('codex')):
            time.sleep(0.05)
        if others_first:
            time.sleep(2)  # until only Grok is left, and the command waits for its thread
        process.send_signal(number)
        self.assertNotEqual(process.wait(timeout=20), 0)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)
        self.assertNothingLeft()
        self.assertEqual((self.state()['grok'], self.state()['grok_error']), ('absent', 'the command was interrupted'))

    def test_an_interrupted_command_stops_grok_and_the_task_can_go_on(self):
        for number, others_first in ((signal.SIGINT, True), (signal.SIGTERM, True), (signal.SIGINT, False)):
            with self.subTest(number, others_first=others_first):
                subprocess.run(f'rm -rf {self.temp}/*-calls', shell=True, check=True)
                self.to_briefed(title=f'{number.name} {others_first}')
                self.interrupt(number, others_first)
                self.codex(flow.proposal('C'), flow.proposal('C'))
                self.retry()
                self.assertEqual((self.count('grok'), self.state()['stage']), (1, 'proposed'))
                self.ok('report')
                self.ok('close', '--decision', 'next')

    def test_an_interrupted_wait_for_subagents_stops_grok_too(self):
        self.uninstall('codex', 'omp')
        self.grok(sleep=60, during=f'kill -{int(signal.SIGTERM)} {os.getpid()}')
        self.to_briefed()
        with self.assertRaises(SystemExit):
            self.cli('propose')
        self.assertEqual(self.state()['grok_error'], 'the command was interrupted')
        self.assertIsNone(self.state()['pending'])
        self.assertNothingLeft()


class InterruptionTests(RepoCase):
    def setUp(self):
        super().setUp()
        import team_task
        self.task = team_task

    def test_a_call_that_has_not_begun_is_left_out(self):
        called, started, real = [], [], threading.Thread.start

        def start(thread):
            started.append(thread)
            real(thread)
            raise KeyboardInterrupt
        with mock.patch.object(threading.Thread, 'start', start), self.assertRaises(KeyboardInterrupt):
            self.task.run_beside(lambda: called.append('main'), [lambda: called.append('other')])
        for thread in started:
            thread.join()
        self.assertEqual((len(started), called), (1, []))

    def test_a_program_that_starts_during_the_interruption_is_stopped(self):
        """The first stop comes too early for it, so one is not enough."""
        import tt_agents
        ended, begun, interrupted = [], threading.Event(), threading.Event()

        def late():
            begun.set()
            interrupted.wait(10)
            time.sleep(0.3)
            ended.append(tt_agents.run(['sleep', '60'], None, self.temp, dict(os.environ))[0])

        def main():
            begun.wait(10)
            interrupted.set()
            raise KeyboardInterrupt
        start = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            self.task.run_beside(main, [late])
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(len(ended), 1)

    def test_a_failure_waits_for_the_others(self):
        ended = []

        def other():
            time.sleep(0.3)
            ended.append(1)

        def main():
            raise self.task.TeamTaskError('odd')
        with self.assertRaises(self.task.TeamTaskError):
            self.task.run_beside(main, [other])
        self.assertEqual(ended, [1])

    def test_a_second_signal_is_ignored_and_the_handlers_come_back(self):
        before = {number: signal.getsignal(number) for number in self.task.ENDING}
        self.addCleanup(lambda: [signal.signal(number, handler) for number, handler in before.items()])
        signal.signal(signal.SIGINT, signal.default_int_handler)
        set_here = {number: signal.getsignal(number) for number in self.task.ENDING}
        cleaned = []
        with self.assertRaises(SystemExit) as caught, self.task.one_interruption():
            try:
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(5)
            finally:
                for number in self.task.ENDING:
                    os.kill(os.getpid(), number)
                time.sleep(0.1)
                cleaned.append(1)
        self.assertEqual((caught.exception.code, cleaned), (128 + signal.SIGTERM, [1]))
        self.assertEqual({number: signal.getsignal(number) for number in self.task.ENDING}, set_here)


class OldTaskTests(GrokCase):
    def test_a_task_from_before_grok_can_be_finished(self):
        """Its brief and its record have no field for Grok."""
        self.start()
        self.assertNotIn('grok_model', json.loads((self.record() / 'brief.json').read_text()))
        self.ok('approve', 'brief', '--quote', 'ok')
        self.put('proposal-claude.md', 'mine')
        self.ok('propose')
        self.assertFalse([key for key in self.state() if key.startswith('grok')])
        self.adopt()
        self.ok('debate')
        self.ok('approve', 'plan', '--quote', 'go')
        self.write('app.py', 'print("IMPLEMENTED")\n')
        self.ok('review')
        self.ok('status')
        self.assertNotIn('Grok', self.report())
        self.ok('close', '--decision', 'fine')
        self.assertEqual(self.count('grok'), 0)


if __name__ == '__main__':
    unittest.main()
