"""team-task: proposals, debate, plan approval, the two review rounds and the report.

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

    def respond(self, *rows):
        self.put('response-1.json', [{'id': i, 'action': a, 'evidence': e} for i, a, e in rows])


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

    def test_everything_is_scanned_before_each_call(self):
        self.ready(review(finding()), review(prior=[('R1-1', 'resolved')]))
        self.ok('review')
        self.respond(('R1-1', 'fixed', 'x'))
        self.ok('review')
        self.assertEqual(self.scanned, [({'codex', 'omp'}, True, 0), ({'codex'}, True, 1),
                                        ({'codex'}, True, 2), ({'codex'}, True, 3)])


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
                                        'second and last round'), 1):
            prompt = (self.temp / f'codex-calls/{number}/STDIN').read_text(encoding='utf-8')
            self.assertIn(words, prompt)
            self.assertNotIn('{{', prompt)
        previous = (self.temp / 'codex-calls/4/material/previous-diff.patch').read_text(encoding='utf-8')
        self.assertIn('IMPLEMENTED', previous)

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

    def test_third_round_is_refused(self):
        self.ready(review(finding()), review(finding('blocker', 'NEW-BUG'), prior=[('R1-1', 'unresolved')]))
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


class ReportTests(FlowCase):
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
