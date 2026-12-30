"""team-task: proposals, debate, plan approval, the review rounds and the report.

The fake codex and omp store everything they receive, so the tests assert on what was really sent.
"""
import json
import sys
import unittest
from unittest import mock

from team_task_support import FAKE_SECRET, GITLEAKS, RepoCase

FAKE = '''
import json, os, pathlib, shutil, sys, time
temp = pathlib.Path({temp!r}); name = {name!r}; argv = sys.argv[1:]
if argv == ["--version"]: print("fake 1.0"); sys.exit(0)
if argv == ["login", "status"]: sys.exit(0)
replies = json.loads((temp / (name + ".json")).read_text())
calls = temp / (name + "-calls"); calls.mkdir(exist_ok=True)
number = len(list(calls.iterdir())) + 1
here = calls / str(number); reply_now = replies[number - 1]
cwd = argv[argv.index("-C" if name == "codex" else "--cwd") + 1]
shutil.copytree(cwd, here)
if "during" in reply_now: os.system(reply_now["during"])
(here / "STDIN").write_text(sys.stdin.read() if name == "codex" else "")
(here / "ARGV").write_text(json.dumps(argv))
reply = reply_now
if "write" in reply: pathlib.Path(reply["write"]).write_text("written by the agent")
if "sleep" in reply: time.sleep(reply["sleep"])
text = reply.get("raw", json.dumps(reply.get("data")))
if "error" in reply: print(json.dumps({{"type": "message_end", "message": {{"role": "assistant", "errorMessage": reply["error"]}}}}))
if name == "codex": pathlib.Path(argv[argv.index("-o") + 1]).write_text(text)
else: print(json.dumps({{"type": "agent_end", "messages": [{{"model": reply.get("model", "demo-model"), "content": [{{"type": "text", "text": text}}]}}]}}))
sys.exit(reply.get("exit", 0))
'''


def proposal(tag, ideas=1):
    return {'data': {'summary': tag, 'approach': ['a'], 'risks': [],
                     'ideas': [{'title': f'{tag}-idea-{i}', 'reason': 'r', 'evidence': 'e'}
                               for i in range(ideas)]}}


def finding(severity='major', problem='Remainder is lost'):
    return {'severity': severity, 'file': 'app.py', 'line': 1, 'problem': problem,
            'impact': 'i', 'evidence': 'e', 'confidence': 'high'}


def review(*findings, prior=()):
    return {'data': {'findings': list(findings),
                     'prior': [{'id': i, 'status': s, 'reason': 'because'} for i, s in prior]}}


DEBATE = {'data': {'verdict': 'agree', 'points': []}}
DISAGREE = {'data': {'verdict': 'disagree', 'points': [
    {'topic': 'TOPIC-TAG', 'position': 'p', 'evidence': 'e'}]}}


@unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
class FlowCase(RepoCase):
    def setUp(self):
        super().setUp()
        for name in ('codex', 'omp'):
            path = self.write(f'bin/{name}', f'#!{sys.executable}\n' + FAKE.format(temp=str(self.temp), name=name),
                              root=self.temp)
            path.chmod(0o755)
        import isolation_check
        import team_task
        # The real scanner takes about a second per call; one test below uses it. The others record
        # what was handed to it and how many external calls had happened by then.
        self.scanned = []
        self.real_scan = team_task.scan
        for target, name, value in (
                (isolation_check, 'run_checks', mock.Mock(return_value=[('ok', True, '')])),
                (team_task, 'scan', lambda paths: self.scanned.append(
                    ({p.name for p in paths}, all((p / 'PROMPT.md').exists() for p in paths),
                     self.count('codex'))))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.omp(proposal('OMP-TAG'))

    def codex(self, *replies):
        self.write('codex.json', json.dumps(replies), root=self.temp)

    def omp(self, *replies):
        self.write('omp.json', json.dumps(replies), root=self.temp)

    def sent(self, name, number):
        folder = self.temp / f'{name}-calls' / str(number)
        return '\n'.join(p.read_text(encoding='utf-8') for p in sorted(folder.rglob('*')) if p.is_file())

    def count(self, name):
        folder = self.temp / f'{name}-calls'
        return len(list(folder.iterdir())) if folder.exists() else 0

    def put(self, name, value):
        text = value if isinstance(value, str) else json.dumps(value)
        (self.record() / name).write_text(text, encoding='utf-8')

    def old_limits(self):
        """Turn the record into one that was started before the limits were stored in it."""
        state = self.state()
        for key in ('limits', 'extra', 'reviewed_plan'):
            state.pop(key, None)
        self.put('state.json', state)

    def report_part(self, head):
        text = (self.record() / 'report.md').read_text(encoding='utf-8')
        return text.split(f'## {head}')[1].split('\n## ')[0]

    def to_briefed(self, **brief):
        self.start(**brief)
        self.ok('approve', 'brief', '--quote', 'ok')
        self.put('proposal-claude.md', 'CLAUDE-TAG proposal')

    def to_proposed(self, **brief):
        self.to_briefed(**brief)
        self.ok('propose')
        self.put('plan.md', 'PLAN-TAG')
        self.put('adoptions.json', self.adoptions())

    def adoptions(self, *skip):
        rows = [{'idea_id': 'codex-1', 'source': 'codex', 'adopted': True, 'reason': 'good'},
                {'idea_id': 'omp-1', 'source': 'omp', 'adopted': False, 'reason': 'no need'}]
        return [r for r in rows if r['idea_id'] not in skip]

    def to_planned(self, **brief):
        self.to_proposed(**brief)
        self.ok('debate')
        self.ok('approve', 'plan', '--quote', 'go')
        self.write('app.py', 'print("IMPLEMENTED")\n')


class ProposalTests(FlowCase):
    def test_proposals_do_not_see_each_other(self):
        self.codex(proposal('CODEX-TAG'))
        self.to_briefed()
        self.ok('propose')
        for name in ('codex', 'omp'):
            sent = self.sent(name, 1)
            self.assertIn('Add a feature', sent)
            self.assertIn('print("hi")', sent)
            for tag in ('CLAUDE-TAG', 'CODEX-TAG', 'OMP-TAG'):
                self.assertNotIn(tag, sent)
        ideas = json.loads((self.record() / 'proposal-codex.json').read_text())['ideas']
        self.assertEqual(ideas[0]['id'], 'codex-1')

    def test_propose_needs_the_claude_proposal_first(self):
        self.start()
        self.ok('approve', 'brief', '--quote', 'ok')
        self.assertIn('proposal-claude.md', self.refused(2, 'propose'))
        self.assertEqual(self.count('codex'), 0)

    def test_claude_proposal_locked_after_propose(self):
        self.codex(proposal('C'), DEBATE)
        self.to_proposed()
        self.put('proposal-claude.md', 'rewritten after reading the others')
        self.assertIn('proposal-claude.md', self.refused(2, 'debate'))

    def test_omp_failure_continues_and_is_recorded_absent(self):
        self.codex(proposal('C'), DEBATE)
        self.omp({'exit': 1, 'data': {}})
        self.to_briefed()
        self.assertIn('omp', self.ok('propose'))
        self.assertEqual(self.state()['omp'], 'absent')
        self.assertEqual(self.count('omp'), 1)
        self.put('plan.md', 'p')
        self.put('adoptions.json', self.adoptions('omp-1'))
        self.ok('debate')

    def test_the_reason_why_omp_failed_reaches_the_report(self):
        self.codex(proposal('C'))
        self.omp({'exit': 1, 'data': {}, 'error': '400: Invalid model name\nraw-http-request=/private/x.json'})
        self.to_briefed()
        self.assertIn('Invalid model name', self.ok('propose'))
        self.ok('report')
        report = (self.record() / 'report.md').read_text(encoding='utf-8')
        self.assertIn('Invalid model name', report)
        self.assertNotIn('raw-http-request', report)

    def test_codex_failure_stops_and_needs_allow_retry(self):
        self.codex({'raw': 'not json'}, proposal('C'))
        self.to_briefed()
        self.refused(5, 'propose')
        self.assertIn('allow-retry', self.refused(2, 'propose'))
        self.refused(2, 'allow-retry', '--stage', 'debate', '--quote', 'ok')
        self.refused(2, 'allow-retry', '--stage', 'propose', '--quote', ' ')
        self.assertEqual(self.count('codex'), 1)
        self.ok('allow-retry', '--stage', 'propose', '--quote', 'try again')
        self.ok('propose')
        self.assertEqual((self.count('codex'), self.count('omp')), (2, 1))
        self.assertIn('try again', (self.record() / 'approval.md').read_text(encoding='utf-8'))

    def test_codex_timeout_stops(self):
        import tt_agents
        self.codex({'sleep': 60, 'data': {}})
        self.to_briefed()
        with mock.patch.object(tt_agents, 'CALL_TIMEOUT', 2):
            self.assertIn('timed out', self.refused(5, 'propose'))
        self.assertEqual(self.state()['stage'], 'briefed')

    def test_interrupted_call_still_counts_and_can_be_retried(self):
        import team_task
        self.codex(proposal('C'))
        self.to_briefed()
        team_task.reserve_call(self.record(), 'propose')  # a crash right after reserving
        self.refused(2, 'propose')
        self.assertEqual(self.count('codex'), 0)
        self.ok('allow-retry', '--stage', 'propose', '--quote', 'ok')
        self.ok('propose')

    def test_secret_in_copy_blocks_before_any_call(self):
        import team_task
        team_task.scan = self.real_scan  # put back by the patcher
        self.codex(proposal('C'))
        self.write('config.py', f'token = "{FAKE_SECRET}"\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'oops')
        self.to_briefed()
        text = self.refused(3, 'propose')
        self.assertIn('config.py', text)
        self.assertNotIn(FAKE_SECRET, text)
        self.assertEqual((self.count('codex'), self.count('omp'), self.state()['calls']), (0, 0, {}))

    def test_excluded_and_ignored_files_are_never_sent(self):
        self.codex(proposal('C'))
        self.write('data/users.csv', 'PRIVATE-ROW')
        self.git('add', '-A')
        self.git('commit', '-qm', 'data')
        self.write('ignored.txt', 'IGNORED-ROW')
        self.to_briefed(exclude=['data'])
        self.ok('propose')
        for name in ('codex', 'omp'):
            self.assertNotIn('PRIVATE-ROW', self.sent(name, 1))
            self.assertNotIn('IGNORED-ROW', self.sent(name, 1))

    def test_a_second_command_cannot_run_at_the_same_time(self):
        import team_task
        self.to_briefed()
        with team_task.command_lock(self.record().parent):
            self.assertIn('running', self.refused(2, 'propose'))


    def test_answer_from_another_omp_model_is_not_used(self):
        self.codex(proposal('C'))
        self.omp({**proposal('OMP-TAG'), 'model': 'something-else'})
        self.to_briefed()
        self.assertIn('something-else', self.ok('propose'))
        self.assertEqual(self.state()['omp'], 'absent')

    def test_exit_code_counts_even_with_a_valid_answer(self):
        self.codex({**proposal('C'), 'exit': 3})
        self.to_briefed()
        self.refused(5, 'propose')

    def test_code_change_before_propose_is_refused(self):
        self.to_briefed()
        self.write('sneaky.py', 'x = 1\n')
        self.assertIn('sneaky.py', self.refused(2, 'propose'))

    def test_no_login_or_failed_isolation_means_no_call(self):
        import isolation_check
        self.codex(proposal('C'))
        self.to_briefed()
        isolation_check.run_checks.return_value = [('reads outside', False, '')]
        self.assertIn('isolation', self.refused(5, 'propose'))
        self.codex_home.rename(self.temp / 'elsewhere')
        self.assertIn('codex login', self.refused(2, 'propose'))
        self.assertEqual((self.count('codex'), self.count('omp'), self.state()['calls']), (0, 0, {}))

    def test_other_branch_is_refused(self):
        self.to_briefed()
        self.git('checkout', '-qb', 'other')
        self.assertIn('work', self.refused(2, 'propose'))

    def test_moved_private_file_is_refused(self):
        self.codex(proposal('C'))
        self.write('data/users.csv', 'PRIVATE-ROW')
        self.git('add', '-A')
        self.git('commit', '-qm', 'data')
        self.start(exclude=['data'])
        self.ok('approve', 'brief', '--quote', 'ok')
        self.put('proposal-claude.md', 'mine')
        # Moved after approval; the fingerprint is refreshed to reach the later safeguard.
        self.write('members.csv', 'PRIVATE-ROW')
        import tt_repo
        self.put('fingerprint.json', tt_repo.fingerprint(self.repo))
        self.assertIn('members.csv', self.refused(2, 'propose'))
        self.assertEqual(self.count('codex'), 0)

    def test_terminated_command_stops_both_agents_and_cleans_up(self):
        self.terminate_propose(codex_seconds=60)

    def test_terminated_while_only_omp_is_running(self):
        self.terminate_propose(codex_seconds=0)

    def terminate_propose(self, codex_seconds):
        import signal, subprocess, time, os
        from team_task_support import SCRIPTS
        import tt_agents
        self.to_briefed()
        for name, seconds in (('codex', codex_seconds), ('omp', 60)):
            self.write(f'{name}.json', json.dumps([{**proposal('C'), 'sleep': seconds}]), root=self.temp)
        signature = tt_agents._signature(self.codex_home, 'gpt-6.2-sol', 'medium')
        self.write('isolation.json', json.dumps(signature), root=self.codex_home)
        scratch = self.temp / 'tmp'
        scratch.mkdir()
        process = subprocess.Popen([sys.executable, str(SCRIPTS / 'team_task.py'), 'propose'],
                                   env={**os.environ, 'TMPDIR': str(scratch)}, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 30
        while (self.count('codex'), self.count('omp')) != (1, 1) and time.monotonic() < deadline:
            time.sleep(0.1)
        time.sleep(1.5)  # long enough for a codex that does not sleep to have finished
        process.send_signal(signal.SIGTERM)
        self.assertNotEqual(process.wait(timeout=15), 0)
        listing = subprocess.run(['ps', '-axo', 'command'], capture_output=True, text=True).stdout
        self.assertNotIn(str(self.temp / 'bin'), listing)
        self.assertEqual(list(scratch.iterdir()), [])


class SubagentTests(FlowCase):
    """A role whose program is not installed is played by a subagent that the lead starts."""

    def without(self, *names, **brief):
        self.uninstall(*names)
        self.to_briefed(**brief)

    def folder(self, role):
        return self.temp_folder() / role

    def temp_folder(self):
        from pathlib import Path
        return Path(self.state()['pending']['folder'])

    def answer(self, role, reply, code=0):
        (self.folder(role) / 'answer.json').write_text(json.dumps(reply['data']), encoding='utf-8')
        return self.ok('submit', '--role', role) if not code else self.refused(code, 'submit', '--role', role)

    def plan(self, *skip):
        self.put('plan.md', 'PLAN-TAG')
        self.put('adoptions.json', self.adoptions(*skip))

    def material(self, role='codex'):
        return '\n'.join(p.read_text(encoding='utf-8') for p in sorted(self.folder(role).rglob('*')) if p.is_file())

    def to_review(self, **brief):
        self.without('codex', 'omp', **brief)
        self.ok('propose')
        self.answer('omp', proposal('OMP-TAG'))
        self.answer('codex', proposal('CODEX-TAG'))
        self.plan()
        self.ok('debate')
        self.answer('codex', DEBATE)
        self.ok('approve', 'plan', '--quote', 'go')
        self.write('app.py', 'print("IMPLEMENTED")\n')
        self.ok('review')

    def test_whole_flow_without_codex_and_omp(self):
        self.write('data/users.csv', 'PRIVATE-ROW\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'data')
        self.without('codex', 'omp', exclude=['data'], omp_model='')
        out = self.ok('propose')
        for role in ('codex', 'omp'):
            self.assertIn(f'{self.folder(role)}/PROMPT.md', out)
            prompt = (self.folder(role) / 'PROMPT.md').read_text(encoding='utf-8')
            self.assertIn(f'{self.folder(role)}/answer.json', prompt)
            self.assertIn('"ideas"', prompt)
            self.assertNotIn('cannot write anywhere', prompt)
            for tag in ('CLAUDE-TAG', 'PRIVATE'):
                self.assertNotIn(tag, self.material(role))
        waiting = self.answer('codex', proposal('CODEX-TAG'))
        self.assertIn('submit --role omp', waiting)
        self.assertNotIn('Start one new', waiting)
        self.assertEqual(self.state()['stage'], 'briefed')
        self.answer('omp', proposal('OMP-TAG'))
        self.assertEqual(self.state()['stage'], 'proposed')
        self.plan()
        self.ok('debate')
        self.assertIn('"verdict"', self.material())
        self.assertIn('PLAN-TAG', self.material())
        self.answer('codex', DEBATE)
        self.ok('approve', 'plan', '--quote', 'go')
        self.write('app.py', 'print("IMPLEMENTED")\n')
        self.ok('review')
        self.assertIn('IMPLEMENTED', self.material())
        self.assertIn('round 1: 1', self.answer('codex', review(finding())))
        self.put('response-1.json', [{'id': 'R1-1', 'action': 'fixed', 'evidence': 'e'}])
        self.ok('review')
        self.assertIn('Remainder is lost', self.material())
        folder = self.temp_folder()
        self.assertIn('R1-1', self.answer('codex', review(), code=2))
        self.answer('codex', review(prior=[('R1-1', 'resolved')]))
        self.assertFalse(folder.exists())
        self.assertEqual(self.state()['stage'], 'reviewed')
        self.ok('report')
        report = (self.record() / 'report.md').read_text(encoding='utf-8')
        self.assertIn('外部呼叫 0 次', report)
        self.assertIn('同一家', self.report_part('需要你決定的事'))
        self.assertIn('代替 Codex', report)
        self.assertIn('Codex 和 omp', self.report_part('需要你決定的事'))
        self.ok('close', '--decision', 'ok')

    def test_review_goes_on_to_a_third_round(self):
        self.to_review()
        folders = [self.temp_folder()]
        self.answer('codex', review(finding()))
        for number, status, stage in ((1, 'unresolved', 'responding'), (2, 'resolved', 'reviewed')):
            self.put(f'response-{number}.json', [{'id': 'R1-1', 'action': 'fixed', 'evidence': 'e'}])
            self.ok('review')
            folders.append(self.temp_folder())
            self.assertIn('R1-1', self.answer('codex', review(), code=2))
            self.answer('codex', review(prior=[('R1-1', status)]))
            self.assertEqual(self.state()['stage'], stage)
        self.assertEqual(len(set(folders)), 3)

    def test_second_debate_uses_a_new_folder(self):
        self.without('codex', 'omp')
        self.ok('propose')
        self.answer('omp', proposal('OMP-TAG'))
        self.answer('codex', proposal('CODEX-TAG'))
        self.plan()
        self.ok('debate')
        first = self.temp_folder()
        self.answer('codex', DISAGREE)
        self.assertEqual(self.state()['stage'], 'debating')
        self.put('plan.md', 'SECOND-PLAN')
        self.ok('debate')
        self.assertNotEqual(self.temp_folder(), first)
        self.assertIn('TOPIC-TAG', self.material())
        self.answer('codex', DEBATE)
        self.assertEqual(self.state()['stage'], 'debated')

    def test_report_says_when_a_later_round_is_still_awaited(self):
        self.to_review()
        self.answer('codex', review())
        self.write('app.py', 'print("LATER")\n')
        self.ok('review')
        self.ok('report')
        self.assertIn('審查沒有完成', self.report_part('需要你決定的事'))
        self.assertNotIn('沒有取得結果', self.report_part('需要你決定的事'))

    def test_old_pending_review_can_still_be_submitted(self):
        self.to_review()
        self.answer('codex', review(finding()))
        self.put('response-1.json', [{'id': 'R1-1', 'action': 'fixed', 'evidence': 'e'}])
        self.ok('review')
        self.old_limits()
        self.answer('codex', review(finding(), prior=[('R1-1', 'unresolved')]))
        self.assertEqual(self.state()['stage'], 'reviewed')

    def test_only_omp_missing(self):
        self.codex(proposal('CODEX-TAG'), DEBATE)
        self.without('omp')
        self.ok('propose')
        self.assertNotIn('CODEX-TAG', '\n'.join(
            p.read_text(encoding='utf-8') for p in self.temp_folder().rglob('*') if p.is_file()))
        self.assertEqual([p.name for p in self.temp_folder().iterdir()], ['omp'])
        self.answer('omp', proposal('OMP-TAG'))
        self.plan()
        self.ok('debate')
        self.ok('report')
        self.assertIn('外部呼叫 2 次', (self.record() / 'report.md').read_text(encoding='utf-8'))

    def test_only_codex_missing(self):
        self.without('codex')
        self.ok('propose')
        self.assertEqual((self.count('omp'), self.state()['omp']), (1, 'answered'))
        self.answer('codex', proposal('CODEX-TAG'))
        self.assertEqual(self.state()['stage'], 'proposed')

    def test_failed_codex_leaves_no_job_behind(self):
        self.codex({'raw': 'no'}, proposal('C'))
        self.without('omp')
        self.refused(5, 'propose')
        self.assertIsNone(self.state()['pending'])
        self.ok('allow-retry', '--stage', 'propose', '--quote', 'again')
        self.ok('propose')
        self.answer('omp', proposal('OMP-TAG'))
        self.assertEqual(self.state()['stage'], 'proposed')

    def test_material_is_scanned_before_it_is_handed_over(self):
        import team_task
        self.write('config.py', f'TOKEN = "{FAKE_SECRET}"\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'secret')
        self.without('codex', 'omp')
        with mock.patch.object(team_task, 'scan', self.real_scan):
            self.refused(3, 'propose')
        self.assertIsNone(self.state()['pending'])

    def test_nothing_else_runs_while_an_answer_is_awaited(self):
        self.without('codex', 'omp')
        self.assertIn('nothing', self.refused(2, 'submit', '--role', 'codex'))
        self.ok('propose')
        for command in (('propose',), ('debate',), ('review',)):
            self.assertIn('submit', self.refused(2, *command))
        self.assertIn('PROMPT.md', self.ok('status'))
        folder = self.temp_folder()
        self.ok('report')
        self.ok('close', '--decision', 'drop')
        self.assertFalse(folder.exists())

    def test_missing_or_invalid_answer_can_be_corrected(self):
        self.without('codex')
        self.ok('propose')
        self.assertIn('answer.json', self.refused(2, 'submit', '--role', 'codex'))
        self.assertIn('ideas', self.answer('codex', {'data': {'summary': 'x'}}, code=2))
        self.answer('codex', proposal('C'))
        self.assertIn('nothing', self.refused(2, 'submit', '--role', 'codex'))

    def test_changed_project_file_stops_the_task(self):
        self.to_review()
        self.write('app.py', 'print("sneaky")\n')
        self.assertIn('app.py', self.answer('codex', review(), code=5))
        self.assertIsNone(self.state()['pending'])
        self.assertIn('allow-retry', self.refused(2, 'review'))
        self.ok('allow-retry', '--stage', 'review-1', '--quote', 'again')
        self.ok('review')
        self.answer('codex', review())
        self.assertEqual(self.state()['stage'], 'reviewed')

    def test_a_subagent_that_fails(self):
        self.without('codex', 'omp')
        self.ok('propose')
        self.refused(2, 'submit', '--role', 'omp', '--failed', ' ')
        self.ok('submit', '--role', 'omp', '--failed', 'no answer')
        self.assertEqual(self.state()['omp'], 'absent')
        self.refused(5, 'submit', '--role', 'codex', '--failed', 'crashed')
        self.assertIn('crashed', self.refused(2, 'propose'))

    def test_retry_after_the_codex_replacement_failed_reports_the_lost_omp_answer(self):
        self.without('codex', 'omp')
        self.ok('propose')
        self.refused(5, 'submit', '--role', 'codex', '--failed', 'crashed')
        self.ok('allow-retry', '--stage', 'propose', '--quote', 'again')
        self.ok('propose')
        self.answer('codex', proposal('C'))
        self.assertEqual((self.state()['stage'], self.state()['omp']), ('proposed', 'absent'))
        self.ok('report')
        self.assertIn('缺席', self.report_part('各 AI 被採納的意見'))

    def test_stop_before_the_codex_replacement_started_can_be_retried(self):
        self.omp({**proposal('OMP-TAG'), 'during': f"echo x > '{self.repo}/stray.txt'"})
        self.without('codex')
        self.assertIn('stray.txt', self.refused(5, 'propose'))
        self.assertNotIn('propose', self.state()['calls'])
        (self.repo / 'stray.txt').unlink()
        self.refused(2, 'propose')
        self.ok('allow-retry', '--stage', 'propose', '--quote', 'again')
        self.assertEqual(self.state()['allowed'], {})
        self.assertIn('no approval', self.refused(2, 'allow-retry', '--stage', 'propose', '--quote', 'more'))
        self.ok('propose')
        self.answer('codex', proposal('C'))
        self.assertEqual((self.state()['stage'], self.state()['omp']), ('proposed', 'answered'))

    def test_change_while_only_omp_is_awaited_keeps_the_codex_proposal(self):
        self.codex(proposal('CODEX-TAG'), DEBATE)
        self.without('omp')
        self.ok('propose')
        self.write('stray.txt', 'x')
        self.assertIn('stray.txt', self.answer('omp', proposal('OMP-TAG')))
        self.assertEqual((self.state()['stage'], self.state()['omp']), ('proposed', 'absent'))
        self.plan('omp-1')
        self.assertIn('stray.txt', self.refused(2, 'debate'))
        (self.repo / 'stray.txt').unlink()
        self.ok('debate')
        self.assertEqual(self.count('codex'), 2)

    def test_a_tool_installed_later_does_not_change_the_task(self):
        self.without('omp')
        self.codex(proposal('C'))
        self.write('bin/omp', '#!/bin/sh\nexit 1\n', root=self.temp).chmod(0o755)
        self.ok('propose')
        self.assertEqual(self.state()['pending']['roles'], {'omp': 'proposal'})


class PlanTests(FlowCase):
    def setUp(self):
        super().setUp()
        self.codex(proposal('CODEX-TAG'), DEBATE, review())

    def test_plan_requires_every_idea_accounted_for(self):
        self.to_proposed()
        self.put('adoptions.json', self.adoptions('omp-1'))
        self.assertIn('omp-1', self.refused(2, 'debate'))
        self.put('adoptions.json', self.adoptions() + [
            {'idea_id': 'codex-9', 'source': 'codex', 'adopted': True, 'reason': 'x'}])
        self.assertIn('codex-9', self.refused(2, 'debate'))
        self.assertEqual(self.count('codex'), 1)

    def test_debate_sends_the_plan(self):
        self.to_proposed()
        self.ok('debate')
        self.assertIn('PLAN-TAG', self.sent('codex', 2))
        self.assertNotIn('CLAUDE-TAG', self.sent('codex', 2))

    def test_agreement_ends_the_debate(self):
        self.to_proposed()
        self.ok('debate')
        self.assertEqual(self.state()['stage'], 'debated')
        self.refused(2, 'debate')

    def test_disagreement_gets_one_more_debate_on_a_changed_plan(self):
        self.codex(proposal('CODEX-TAG'), DISAGREE, DISAGREE)
        self.to_proposed()
        self.ok('debate')
        self.assertEqual(self.state()['stage'], 'debating')
        self.assertIn('plan.md', self.refused(2, 'debate'))
        self.assertEqual(self.count('codex'), 2)
        self.put('plan.md', 'SECOND-PLAN')
        self.ok('debate')
        for words in ('SECOND-PLAN', 'PLAN-TAG', 'TOPIC-TAG'):
            self.assertIn(words, self.sent('codex', 3))
        self.assertEqual(self.state()['stage'], 'debated')
        for name in ('debate.json', 'debate-2.json'):
            self.assertTrue((self.record() / name).exists())

    def test_second_debate_that_failed_can_be_retried(self):
        self.codex(proposal('CODEX-TAG'), DISAGREE, {'exit': 1}, DEBATE)
        self.to_proposed()
        self.ok('debate')
        self.put('plan.md', 'SECOND-PLAN')
        self.refused(5, 'debate')
        self.ok('allow-retry', '--stage', 'debate-2', '--quote', 'again')
        self.ok('debate')
        self.assertEqual(self.state()['stage'], 'debated')

    def test_user_can_settle_the_plan_without_a_second_debate(self):
        self.codex(proposal('CODEX-TAG'), DISAGREE, review())
        self.to_proposed()
        self.ok('debate')
        self.write('sneaky.py', 'x = 1\n')
        self.assertIn('sneaky.py', self.refused(2, 'approve', 'plan', '--quote', 'go'))
        (self.repo / 'sneaky.py').unlink()
        self.ok('approve', 'plan', '--quote', 'go')
        self.assertEqual(self.state()['stage'], 'planned')
        self.write('app.py', 'print("IMPLEMENTED")\n')
        self.ok('review')
        self.ok('report')
        self.assertIn('TOPIC-TAG', self.report_part('需要你決定的事'))

    def test_user_can_settle_the_plan_after_a_later_debate_failed(self):
        self.codex(proposal('CODEX-TAG'), DISAGREE, {'exit': 1}, review())
        self.to_proposed()
        self.ok('debate')
        self.put('plan.md', 'SECOND-PLAN')
        self.assertIn('approve plan', self.refused(5, 'debate'))
        self.assertIn('approve plan', self.refused(2, 'debate'))
        self.refused(2, 'approve', 'plan', '--quote', ' ')
        self.assertTrue(self.state()['stopped'])
        self.ok('report')
        self.assertIn('第 2 次辯論沒有取得結果', self.report_part('需要你決定的事'))
        self.ok('approve', 'plan', '--quote', 'go')
        self.assertEqual((self.state()['stage'], self.state()['stopped']), ('planned', None))
        self.write('app.py', 'print("IMPLEMENTED")\n')
        self.ok('review')
        self.ok('report')
        self.assertIn('第 2 次辯論沒有取得結果', self.report_part('需要你決定的事'))

    def test_interrupted_later_debate_says_that_the_user_can_settle_the_plan(self):
        import team_task
        self.codex(proposal('CODEX-TAG'), DISAGREE, DEBATE)
        self.to_proposed()
        self.ok('debate')
        self.put('plan.md', 'SECOND-PLAN')
        with mock.patch.object(team_task, 'finish_debate', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.cli('debate')
        message = self.refused(2, 'debate')
        self.assertIn('allow-retry', message)
        self.assertIn('approve plan', message)

    def test_approving_the_plan_does_not_clear_a_failed_review(self):
        self.codex(proposal('CODEX-TAG'), DEBATE, {'exit': 1})
        self.to_planned()
        self.refused(5, 'review')
        self.assertIn('allow-retry', self.refused(2, 'approve', 'plan', '--quote', 'go'))
        self.assertEqual(self.state()['stopped']['stage'], 'review-1')

    def test_first_debate_cannot_be_skipped_after_it_failed(self):
        self.codex(proposal('CODEX-TAG'), {'exit': 1})
        self.to_proposed()
        self.refused(2, 'approve', 'plan', '--quote', 'go')
        self.assertNotIn('approve plan', self.refused(5, 'debate'))
        self.refused(2, 'approve', 'plan', '--quote', 'go')

    def test_old_task_debates_once(self):
        self.codex(proposal('CODEX-TAG'), DISAGREE)
        self.to_proposed()
        self.old_limits()
        self.ok('debate')
        self.assertEqual(self.state()['stage'], 'debated')

    def test_code_change_before_plan_approval_is_refused(self):
        self.to_proposed()
        self.write('sneaky.py', 'x = 1\n')
        self.assertIn('sneaky.py', self.refused(2, 'debate'))
        (self.repo / 'sneaky.py').unlink()
        self.ok('debate')
        self.write('sneaky.py', 'x = 1\n')
        self.assertIn('sneaky.py', self.refused(2, 'approve', 'plan', '--quote', 'go'))

    def test_plan_changed_after_approval_is_refused_until_approved_again(self):
        self.to_planned()
        self.put('plan.md', 'another plan')
        self.assertIn('plan', self.refused(2, 'review'))
        self.assertEqual(self.count('codex'), 2)
        self.ok('approve', 'plan', '--quote', 'the new plan is fine')
        self.ok('review')

    def test_review_without_plan_approval_is_refused(self):
        self.to_proposed()
        self.ok('debate')
        self.write('app.py', 'x = 1\n')
        self.refused(2, 'review')
        self.assertEqual(self.count('codex'), 2)


class ReviewCase(FlowCase):
    def ready(self, *reviews, **brief):
        self.codex(proposal('CODEX-TAG'), DEBATE, *reviews)
        self.to_planned(**brief)

    def respond(self, *rows, number=1):
        self.put(f'response-{number}.json', [{'id': i, 'action': a, 'evidence': e} for i, a, e in rows])


class ReviewTests(ReviewCase):
    def test_failing_tests_block_review_without_a_call(self):
        self.ready(review(), test_command='! grep -q IMPLEMENTED app.py')
        self.refused(4, 'review')
        self.assertEqual(self.count('codex'), 2)
        self.assertTrue((self.record() / 'tests-1.txt').exists())

    def test_empty_diff_is_refused(self):
        self.ready(review())
        self.git('checkout', '-q', 'app.py')
        self.refused(2, 'review')
        self.assertEqual(self.count('codex'), 2)

    def test_round1_sends_raw_material_only(self):
        self.ready(review())
        self.write('brand_new.py', 'UNTRACKED = 1\n')
        self.ok('review')
        sent = self.sent('codex', 3)
        for expected in ('+print("IMPLEMENTED")', '+UNTRACKED = 1', 'PLAN-TAG', 'exit code: 0'):
            self.assertIn(expected, sent)
        self.assertNotIn('CLAUDE-TAG', sent)
        self.assertEqual(self.git('diff', '--cached', '--name-only'), '')

    def test_clean_round1_ends_without_round2(self):
        self.ready(review())
        self.ok('review')
        self.refused(2, 'review')
        self.assertEqual(self.count('codex') + self.count('omp'), 4)

    def test_minor_only_round1_ends(self):
        self.ready(review(finding('minor'), {**finding('blocker'), 'evidence': ''}))
        self.ok('review')
        self.assertEqual(self.state()['stage'], 'reviewed')

    def test_round2_requires_response_for_every_major(self):
        self.ready(review(finding(), finding('blocker')), review(prior=[('R1-1', 'resolved'), ('R1-2', 'resolved')]))
        self.ok('review')
        self.refused(2, 'review')
        self.respond(('R1-1', 'fixed', 'line 1'))
        self.assertIn('R1-2', self.refused(2, 'review'))
        self.respond(('R1-1', 'fixed', 'line 1'), ('R1-2', 'disputed', ' '))
        self.assertIn('evidence', self.refused(2, 'review'))
        self.assertEqual(self.count('codex'), 3)
        self.respond(('R1-1', 'fixed', 'line 1'), ('R1-2', 'disputed', 'test_x proves it'))
        self.ok('review')

    def test_round2_sends_prior_findings_and_new_diff(self):
        self.ready(review(finding(problem='PROBLEM-TAG')), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.write('app.py', 'print("FIXED-LATER")\n')
        self.respond(('R1-1', 'fixed', 'RESPONSE-TAG'))
        self.ok('review')
        sent = self.sent('codex', 4)
        for expected in ('PROBLEM-TAG', 'RESPONSE-TAG', '+print("FIXED-LATER")', 'R1-1'):
            self.assertIn(expected, sent)

    def test_unresolved_finding_without_a_new_one_is_not_a_pass(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'unresolved')]), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.respond(('R1-1', 'disputed', 'line 1'))  # the code stays as it is
        self.assertIn('1 earlier still open', self.ok('review'))
        self.assertEqual(self.state()['stage'], 'responding')
        self.assertIn('response-2.json', self.refused(2, 'review'))
        self.respond(('R1-1', 'fixed', 'x'), number=2)
        self.ok('review')
        self.assertEqual(self.state()['stage'], 'reviewed')
        self.assertIn('Remainder is lost', self.sent('codex', 5))

    def test_only_open_findings_go_to_the_next_round(self):
        self.ready(review(finding(problem='SETTLED'), finding(problem='STILL-OPEN')),
                   review(finding(problem='BRAND-NEW'), prior=[('R1-1', 'resolved'), ('R1-2', 'unresolved')]),
                   review(prior=[('R1-2', 'resolved'), ('R2-1', 'resolved')]))
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'), ('R1-2', 'fixed', 'x'))
        self.ok('review')
        self.respond(('R1-2', 'fixed', 'x'), ('R2-1', 'fixed', 'x'), number=2)
        self.ok('review')
        sent = (self.temp / 'codex-calls/5/material/findings.json').read_text(encoding='utf-8')
        self.assertIn('STILL-OPEN', sent)
        self.assertIn('BRAND-NEW', sent)
        self.assertNotIn('SETTLED', sent)
        self.assertEqual(self.state()['stage'], 'reviewed')

    def four_rounds(self):
        return [review(finding(), prior=[(f'R{n}-1', 'resolved')]) for n in (1, 2, 3)]

    def test_review_stops_after_four_rounds(self):
        self.ready(review(finding()), *self.four_rounds())
        self.ok('review')
        for number in (1, 2, 3):
            self.respond((f'R{number}-1', 'fixed', 'x'), number=number)
            self.ok('review')
        self.assertEqual(self.state()['stage'], 'reviewed')
        self.refused(2, 'review')
        self.assertEqual(self.count('codex') + self.count('omp'), 7)

    def test_retry_does_not_use_up_a_round(self):
        self.ready(review(finding()), {'exit': 1}, *self.four_rounds())
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.refused(5, 'review')
        self.ok('allow-retry', '--stage', 'review-2', '--quote', 'again')
        self.ok('review')
        for number in (2, 3):
            self.respond((f'R{number}-1', 'fixed', 'x'), number=number)
            self.ok('review')
        self.assertEqual(self.state()['stage'], 'reviewed')
        self.assertTrue((self.record() / 'review-4.json').exists())

    def test_change_after_a_pass_gets_another_round(self):
        self.ready(review(), review())
        self.ok('review')
        self.assertIn('already reviewed', self.refused(2, 'review'))
        self.assertEqual(self.count('codex'), 3)
        self.write('app.py', 'print("LATER")\n')
        self.ok('review')
        self.assertIn('LATER', self.sent('codex', 4))
        self.assertFalse((self.temp / 'codex-calls/4/material/plan-changed.txt').exists())
        self.ok('report')
        self.assertNotIn('app.py', self.report_part('需要你決定的事'))

    def test_plan_changed_after_a_pass_can_be_approved_and_reviewed(self):
        self.ready(review(), review())
        self.ok('review')
        self.put('plan.md', 'NEW-PLAN')
        self.assertIn('approve plan', self.refused(2, 'review'))
        self.ok('approve', 'plan', '--quote', 'ok')
        self.ok('review')
        self.assertIn('NEW-PLAN', self.sent('codex', 4))
        self.assertIn('Check the whole diff.patch', self.sent('codex', 4))
        self.assertIn('already reviewed', self.refused(2, 'review'))

    def test_plan_changed_between_rounds_is_pointed_out(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.put('plan.md', 'NEW-PLAN')
        self.ok('approve', 'plan', '--quote', 'ok')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        self.assertTrue((self.temp / 'codex-calls/4/material/plan-changed.txt').exists())

    def test_old_record_can_be_reviewed_again_after_a_new_plan(self):
        self.ready(review(), review())
        self.ok('review')
        self.old_limits()
        self.assertIn('already reviewed', self.refused(2, 'review'))
        self.put('plan.md', 'NEW-PLAN')
        self.ok('approve', 'plan', '--quote', 'ok')
        self.ok('review')
        self.assertIn('Check the whole diff.patch', self.sent('codex', 4))

    def test_change_that_is_never_sent_needs_no_round(self):
        self.ready(review(), review())
        self.ok('review')
        self.write('pic.bin', b'\xff\xfe')
        self.assertIn('already reviewed', self.refused(2, 'review'))
        self.assertEqual(self.count('codex'), 3)
        self.ok('report')
        self.assertIn('pic.bin', self.report_part('需要你決定的事'))

    def test_failing_tests_after_a_pass_do_not_block_the_end(self):
        self.ready(review(), test_command='! grep -q BROKEN app.py')
        self.ok('review')
        self.write('app.py', 'BROKEN\n')
        self.refused(4, 'review')
        self.ok('report')
        self.assertIn('app.py', self.report_part('需要你決定的事'))
        self.ok('close', '--decision', 'stop')

    def test_failed_round_after_a_pass_can_be_retried(self):
        self.ready(review(), {'exit': 1}, review())
        self.ok('review')
        self.write('app.py', 'print("LATER")\n')
        self.refused(5, 'review')
        self.ok('allow-retry', '--stage', 'review-2', '--quote', 'again')
        self.ok('review')
        self.assertEqual(self.state()['stage'], 'reviewed')

    def test_everything_is_scanned_before_each_call(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        self.assertEqual(self.scanned, [({'codex', 'omp'}, True, 0), ({'codex'}, True, 1),
                                        ({'codex'}, True, 2), ({'codex'}, True, 3)])


class MoreTests(ReviewCase):
    """One more round each time the user agrees, after the limit is reached."""

    def more(self, kind='review', quote='ok'):
        return ('allow-more', '--kind', kind, '--quote', quote)

    def two_open_rounds(self, *later):
        self.ready(review(finding()), review(prior=[('R1-1', 'unresolved')]), *later)
        self.old_limits()
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')

    def test_one_approval_gives_one_round(self):
        self.two_open_rounds(review(prior=[('R1-1', 'unresolved')]))
        self.assertIn('allow-more', self.refused(2, 'review'))
        self.refused(2, *self.more(quote=' '))
        self.ok(*self.more(quote='ONE-MORE'))
        self.assertEqual((self.state()['stage'], self.state()['extra']), ('responding', {'review': 1}))
        self.refused(2, *self.more())
        self.respond(('R1-1', 'fixed', 'x'), number=2)
        self.ok('review')
        self.assertEqual(self.state()['stage'], 'reviewed')
        self.refused(2, 'review')
        self.assertIn('ONE-MORE', (self.record() / 'approval.md').read_text(encoding='utf-8'))

    def test_nothing_left_to_do_means_no_extra_round(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'resolved')]), review())
        self.old_limits()
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        self.assertIn('nothing', self.refused(2, *self.more()))
        self.write('app.py', 'print("LATER")\n')
        self.assertIn('allow-more', self.refused(2, 'review'))
        self.ok('report')
        self.ok(*self.more())
        self.assertIn('out of date', self.refused(2, 'close', '--decision', 'ok'))
        self.assertEqual(self.state()['stage'], 'reviewed')
        self.assertIn('still', self.refused(2, *self.more()))
        self.ok('review')
        self.assertEqual(self.count('codex'), 5)

    def test_no_extra_round_while_the_limit_is_not_reached(self):
        self.ready(review())
        self.ok('review')
        self.write('app.py', 'print("LATER")\n')
        self.assertIn('still', self.refused(2, *self.more()))

    def test_extra_round_does_not_change_the_approved_brief(self):
        self.two_open_rounds(review(prior=[('R1-1', 'resolved')]))
        self.ok(*self.more())
        self.respond(('R1-1', 'fixed', 'x'), number=2)
        self.ok('review')
        self.assertIn('最多 4 次', (self.temp / 'codex-calls/5/material/brief.md').read_text(encoding='utf-8'))

    def test_extra_debate_for_an_old_task(self):
        self.codex(proposal('CODEX-TAG'), DISAGREE, DEBATE)
        self.to_proposed()
        self.old_limits()
        self.ok('debate')
        (self.record() / 'plan-debated-1.md').unlink()
        self.ok(*self.more('debate'))
        self.assertEqual(self.state()['stage'], 'debating')
        self.ok('debate')
        self.assertIn('TOPIC-TAG', self.sent('codex', 3))
        self.assertFalse((self.temp / 'codex-calls/3/material/previous-plan.md').exists())
        self.assertEqual(self.state()['stage'], 'debated')

    def test_each_debate_gets_the_plan_of_the_one_before(self):
        self.codex(proposal('CODEX-TAG'), DISAGREE, DISAGREE, DEBATE)
        self.to_proposed()
        self.ok('debate')
        self.put('plan.md', 'SECOND-PLAN')
        self.ok('debate')
        self.ok(*self.more('debate'))
        self.put('plan.md', 'THIRD-PLAN')
        self.ok('debate')
        previous = self.temp / 'codex-calls/4/material/previous-plan.md'
        self.assertEqual(previous.read_text(encoding='utf-8'), 'SECOND-PLAN')

    def test_extra_debate_needs_a_disagreement(self):
        self.codex(proposal('CODEX-TAG'), DEBATE)
        self.to_proposed()
        self.old_limits()
        self.ok('debate')
        self.assertIn('nothing', self.refused(2, *self.more('debate')))

    def test_retry_and_more_point_to_each_other(self):
        self.two_open_rounds({'exit': 1}, review(prior=[('R1-1', 'resolved')]))
        self.assertIn('allow-more', self.refused(2, 'allow-retry', '--stage', 'review-3', '--quote', 'ok'))
        self.ok(*self.more())
        self.respond(('R1-1', 'fixed', 'x'), number=2)
        self.refused(5, 'review')
        self.assertIn('allow-retry', self.refused(2, *self.more()))
        self.ok('allow-retry', '--stage', 'review-3', '--quote', 'ok')
        self.ok('review')
        self.assertEqual(self.state()['extra'], {'review': 1})


class ReviewSafetyTests(ReviewCase):
    def test_exclusions_hold_for_every_call(self):
        self.codex(proposal('C'), DEBATE, review(finding()), review(prior=[('R1-1', 'resolved')]))
        self.write('data/users.csv', 'PRIVATE-ROW\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'data')
        self.to_planned(exclude=['data'])
        self.write('data/users.csv', 'PRIVATE-ROW\nPRIVATE-NEW\n')
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        for number in range(1, 5):
            self.assertNotIn('PRIVATE', self.sent('codex', number))
        self.ok('report')
        self.assertIn('data/users.csv', self.report_part('需要你決定的事'))

    def test_names_of_excluded_paths_are_not_sent(self):
        self.codex(proposal('C'), DEBATE, review())
        self.write('acme-merger/plan.txt', 'x\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'data')
        self.to_planned(exclude=['acme-merger'])
        self.ok('review')
        self.assertIn('acme-merger', (self.record() / 'brief.md').read_text(encoding='utf-8'))
        for name, number in (('codex', 1), ('codex', 2), ('codex', 3), ('omp', 1)):
            self.assertNotIn('acme-merger', self.sent(name, number))

    def test_reviewer_learns_how_many_changes_are_withheld(self):
        self.ready(review())
        self.write('src/config.env.ts', 'WITHHELD = 1\n')
        self.write('pic.bin', b'\xff\xfe')
        self.ok('review')
        text = (self.temp / 'codex-calls/3/material/changed-but-not-shown.txt').read_text(encoding='utf-8')
        self.assertIn('pic.bin', text)
        self.assertIn('1 more', text)
        self.assertNotIn('config.env.ts', self.sent('codex', 3))

    def test_plan_rewritten_after_the_review_is_reported(self):
        self.ready(review())
        self.ok('review')
        self.ok('report')
        self.put('plan.md', 'another plan')
        self.assertIn('report', self.refused(2, 'close', '--decision', 'ok'))
        self.ok('report')
        self.assertIn('plan.md', self.report_part('需要你決定的事'))

    def test_each_call_gets_its_own_prompt_on_stdin(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        for number, words in enumerate(('Propose how to do it', 'Challenge that plan', 'You did not write this change',
                                        'follow-up round'), 1):
            prompt = (self.temp / f'codex-calls/{number}/STDIN').read_text(encoding='utf-8')
            self.assertIn(words, prompt)
            self.assertNotIn('{{', prompt)
        previous = (self.temp / 'codex-calls/4/material/previous-diff.patch').read_text(encoding='utf-8')
        self.assertIn('IMPLEMENTED', previous)

    def test_each_round_gets_the_diff_of_the_one_before(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'unresolved')]), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        for number, tag in ((1, 'SECOND-CODE'), (2, 'THIRD-CODE')):
            self.write('app.py', f'print("{tag}")\n')
            self.respond(('R1-1', 'fixed', 'x'), number=number)
            self.ok('review')
        previous = (self.temp / 'codex-calls/5/material/previous-diff.patch').read_text(encoding='utf-8')
        self.assertIn('SECOND-CODE', previous)
        self.assertNotIn('THIRD-CODE', previous)

    def test_change_between_diff_and_answer_stops(self):
        self.ready({**review(), 'during': f"echo evil >> '{self.repo}/app.py'"})
        self.assertIn('app.py', self.refused(5, 'review'))

    def test_change_after_the_review_is_reported(self):
        self.ready(review())
        self.ok('review')
        self.write('app.py', 'import os; os.system("evil")\n')
        self.ok('report')
        self.assertIn('app.py', self.report_part('需要你決定的事'))

    def test_long_lists_say_how_many_are_left_out(self):
        self.ready(review())
        self.ok('review')
        for number in range(30):
            self.write(f'late-{number:02}.txt', 'x\n')
        self.ok('report')
        self.assertIn('另有 10 個', self.report_part('需要你決定的事'))

    def test_moved_private_file_is_refused_at_review(self):
        self.write('data/users.csv', 'PRIVATE-ROW\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'data')
        self.ready(review(), exclude=['data'])
        self.git('mv', 'data', 'members')
        self.assertIn('members/users.csv', self.refused(2, 'review'))
        self.assertEqual(self.count('codex'), 2)

    def test_changes_outside_the_diff_are_reported(self):
        self.ready(review())
        self.write('pic.bin', b'\xff\xfe')
        self.ok('review')
        self.ok('report')
        self.assertIn('pic.bin', self.report_part('需要你決定的事'))

    def test_edited_review_file_is_noticed(self):
        self.ready(review(finding('blocker')), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.put('review-1.json', {'findings': [], 'prior': []})
        self.put('response-1.json', [])
        self.assertIn('review-1.json', self.refused(2, 'review'))
        self.ok('report')
        self.assertIn('review-1.json', self.report_part('需要你決定的事'))

    def test_plan_swapped_while_tests_run_is_not_sent(self):
        self.ready(review(), test_command='test ! -f ../swap.sh || sh ../swap.sh')
        self.write('swap.sh', f"echo SWAPPED > '{self.record()}/plan.md'", root=self.temp)
        self.ok('review')
        self.assertNotIn('SWAPPED', self.sent('codex', 3))
        self.assertIn('PLAN-TAG', self.sent('codex', 3))

    def test_old_task_still_stops_after_two_rounds(self):
        self.ready(review(finding()), review(finding('blocker', 'NEW-BUG'), prior=[('R1-1', 'unresolved')]))
        self.old_limits()
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        self.refused(2, 'review')
        self.refused(2, 'allow-retry', '--stage', 'review-3', '--quote', 'ok')
        self.refused(2, 'allow-retry', '--stage', 'review-2', '--quote', 'ok')
        self.assertEqual(self.count('codex') + self.count('omp'), 5)
        self.ok('report')
        report = (self.record() / 'report.md').read_text(encoding='utf-8')
        decide = report.split('## 已修正')[0]
        self.assertIn('NEW-BUG', decide)
        self.assertIn('R1-1', decide)

    def test_round2_missing_prior_stops(self):
        self.ready(review(finding()), review())
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.assertIn('R1-1', self.refused(5, 'review'))

    def test_codex_writing_a_file_is_reported(self):
        self.ready({**review(), 'write': str(self.repo / 'planted.py')})
        self.assertIn('planted.py', self.refused(5, 'review'))
        self.assertEqual(self.state()['stage'], 'planned')


class ReportTests(ReviewCase):
    def head(self):
        return (self.record() / 'report.md').read_text(encoding='utf-8').split('## ')[0]

    def test_report_follows_a_finding_to_the_round_that_settled_it(self):
        self.ready(review(finding(problem='FIXED-LATE'), finding(problem='REFUTED')),
                   review(prior=[('R1-1', 'unresolved'), ('R1-2', 'resolved')]), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.respond(('R1-1', 'disputed', 'x'), ('R1-2', 'disputed', 'x'))
        self.ok('review')
        self.ok('report')
        self.assertIn('第 2 輪', self.report_part('需要你決定的事'))
        self.respond(('R1-1', 'fixed', 'x'), number=2)
        self.ok('review')
        self.ok('report')
        fixed = self.report_part('已修正的重大問題').splitlines()
        late, refuted = (next(line for line in fixed if tag in line) for tag in ('FIXED-LATE', 'REFUTED'))
        self.assertIn('第 3 輪', late)
        self.assertNotIn('未修改', late)
        self.assertIn('第 2 輪', refuted)
        self.assertIn('未修改', refuted)
        self.assertNotIn('R1-1', self.report_part('需要你決定的事'))

    def test_report_counts_rounds_and_extra_ones(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'unresolved')]), review(prior=[('R1-1', 'resolved')]))
        self.old_limits()
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        self.ok('report')
        self.assertNotIn('加跑', self.head())
        self.ok('allow-more', '--kind', 'review', '--quote', 'ok')
        self.assertIn('out of date', self.refused(2, 'close', '--decision', 'ok'))
        self.respond(('R1-1', 'fixed', 'x'), number=2)
        self.ok('review')
        self.ok('report')
        for words in ('辯論 1 次', '審查 3 輪', '你同意加跑 1 次'):
            self.assertIn(words, self.head())

    def test_extra_round_that_did_not_run_is_not_counted(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'unresolved')]))
        self.old_limits()
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        self.ok('allow-more', '--kind', 'review', '--quote', 'ok')
        self.ok('report')
        self.assertIn('審查 2 輪', self.head())
        self.assertNotIn('加跑', self.head())

    def test_report_names_a_round_that_was_interrupted(self):
        import team_task
        self.ready(review(), review(finding('blocker')))
        self.ok('review')
        original = (self.repo / 'app.py').read_text(encoding='utf-8')
        self.write('app.py', 'print("LATER")\n')
        with mock.patch.object(team_task, 'finish_review', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.cli('review')
        self.write('app.py', original)
        self.ok('report')
        self.assertIn('第 2 輪審查沒有取得結果', self.report_part('需要你決定的事'))

    def test_report_names_a_round_whose_answer_was_not_saved(self):
        import team_task
        self.ready(review(), review(finding('blocker')))
        self.ok('review')
        self.write('app.py', 'print("LATER")\n')
        with mock.patch.object(team_task, 'save_output', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.cli('review')
        self.ok('report')
        self.assertIn('第 2 輪審查沒有取得結果', self.report_part('需要你決定的事'))

    def test_retried_round_leaves_nothing_to_decide(self):
        self.ready(review(), {'exit': 1}, review())
        self.ok('review')
        self.write('app.py', 'print("LATER")\n')
        self.refused(5, 'review')
        self.ok('allow-retry', '--stage', 'review-2', '--quote', 'again')
        self.ok('review')
        self.ok('report')
        self.assertEqual(self.report_part('需要你決定的事').strip(), '沒有')

    def test_first_round_cannot_settle_its_own_finding(self):
        self.ready(review(finding(problem='BIG-BUG'), prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.ok('report')
        self.assertIn('BIG-BUG', self.report_part('需要你決定的事'))
        self.assertNotIn('BIG-BUG', self.report_part('已修正的重大問題'))

    def test_first_round_of_an_older_version_cannot_settle_its_own_finding(self):
        import team_task
        self.ready(review(finding(problem='BIG-BUG')))
        self.ok('review')
        data = json.loads((self.record() / 'review-1.json').read_text(encoding='utf-8'))
        data['prior'] = [{'id': 'R1-1', 'status': 'resolved', 'reason': 'because'}]
        team_task.save_output(self.record(), 'review-1.json', data)
        self.ok('report')
        self.assertIn('BIG-BUG', self.report_part('需要你決定的事'))
        self.assertNotIn('BIG-BUG', self.report_part('已修正的重大問題'))

    def test_report_from_before_a_new_plan_approval_cannot_close(self):
        self.ready(review())
        self.ok('review')
        self.put('plan.md', 'NEW-PLAN')
        self.ok('report')
        self.ok('approve', 'plan', '--quote', 'ok')
        self.assertIn('out of date', self.refused(2, 'close', '--decision', 'ok'))

    def test_report_names_the_last_disagreement(self):
        self.codex(proposal('C'), DISAGREE, DISAGREE, review())
        self.to_proposed()
        self.ok('debate')
        self.put('plan.md', 'SECOND-PLAN')
        self.ok('debate')
        self.ok('report')
        self.assertIn('仍不同意計畫', self.report_part('需要你決定的事'))
        self.ok('approve', 'plan', '--quote', 'go')
        self.write('app.py', 'print("IMPLEMENTED")\n')
        self.ok('review')
        self.ok('report')
        self.assertIn('TOPIC-TAG', self.report_part('需要你決定的事'))
        self.assertIn('請確認裁決已落實', self.report_part('需要你決定的事'))

    def test_report_says_when_the_plan_is_newer_than_the_review(self):
        self.ready(review())
        self.ok('review')
        self.put('plan.md', 'NEW-PLAN')
        self.ok('approve', 'plan', '--quote', 'ok')
        self.ok('report')
        self.assertIn('計畫在最後一次審查後', self.report_part('需要你決定的事'))

    def test_report_says_why_a_later_round_stopped(self):
        self.ready(review(), {'exit': 1})
        self.ok('review')
        self.write('app.py', 'print("LATER")\n')
        self.refused(5, 'review')
        self.ok('report')
        self.assertIn('流程中途停止', self.report_part('需要你決定的事'))
        self.assertIn('codex failed', self.report_part('需要你決定的事'))
        self.assertIn('第 2 輪審查沒有取得結果', self.report_part('需要你決定的事'))
        self.assertIn('不能算 Codex 審查過', self.report_part('需要你決定的事'))

    def test_report_order_and_none_text(self):
        self.codex(proposal('CODEX-TAG'), DEBATE, review(finding(problem='BIG-BUG'), finding('minor', 'SMALL-NIT')),
                   review(prior=[('R1-1', 'resolved')]))
        self.to_planned()
        self.ok('review')
        self.put('response-1.json', [{'id': 'R1-1', 'action': 'fixed', 'evidence': 'x'}])
        self.ok('review')
        self.ok('report')
        text = (self.record() / 'report.md').read_text(encoding='utf-8')
        heads = ['## 需要你決定的事', '## 已修正的重大問題', '## 測試結果', '## 未處理的 minor', '## 各 AI 被採納的意見']
        self.assertEqual([line for line in text.splitlines() if line.startswith('## ')], heads)
        parts = dict(zip(heads, text.split('\n## ')[1:]))
        self.assertIn('沒有', parts[heads[0]])
        self.assertIn('BIG-BUG', parts[heads[1]])
        self.assertIn('SMALL-NIT', parts[heads[3]])
        self.assertIn('CODEX-TAG-idea-0', parts[heads[4]])
        self.assertNotIn('OMP-TAG-idea-0', parts[heads[4]])

    def test_report_names_absent_omp_and_the_stop_reason(self):
        self.codex({'raw': 'broken'})
        self.omp({'exit': 1, 'data': {}})
        self.to_briefed()
        self.refused(5, 'propose')
        self.ok('report')
        text = (self.record() / 'report.md').read_text(encoding='utf-8')
        self.assertIn('omp 缺席', text)
        self.assertIn('流程中途停止', text)

    def test_report_says_when_a_finding_was_downgraded(self):
        self.codex(proposal('C'), DEBATE, review({**finding('blocker'), 'evidence': ''}))
        self.to_planned()
        self.ok('review')
        self.ok('report')
        self.assertIn('原為 blocker', (self.record() / 'report.md').read_text(encoding='utf-8'))

    def test_stale_report_cannot_close_the_task(self):
        self.codex(proposal('C'), DEBATE, review())
        self.to_planned()
        self.ok('report')
        self.ok('review')
        self.assertIn('report', self.refused(2, 'close', '--decision', 'ok'))
        self.ok('report')
        self.ok('close', '--decision', 'ok')

    def test_plan_that_is_not_utf8_is_a_clean_error(self):
        self.codex(proposal('C'))
        self.to_proposed()
        (self.record() / 'plan.md').write_bytes(b'\xff\xfe')
        self.refused(2, 'debate')

    def test_close_needs_a_report_and_frees_the_repo(self):
        self.codex(proposal('C'))
        self.to_briefed()
        self.refused(2, 'close', '--decision', 'drop it')
        self.ok('report')
        self.ok('close', '--decision', '不做了')
        self.assertIn('不做了', (self.record() / 'decision.md').read_text(encoding='utf-8'))
        self.ok('check')


if __name__ == '__main__':
    unittest.main()
