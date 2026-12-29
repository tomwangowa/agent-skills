"""raise-the-bar judge.py: locked judge files, verify, score validation, preview and send."""
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
JUDGE = ROOT / 'raise-the-bar/scripts/judge.py'


def _find_gitleaks():
    """gitleaks on PATH, else CI's pinned binary in GITLEAKS_BIN; None when neither is executable."""
    path = shutil.which('gitleaks') or os.environ.get('GITLEAKS_BIN')
    return path if path and os.path.isfile(path) and os.access(path, os.X_OK) else None


GITLEAKS = _find_gitleaks()  # looked up before any test narrows PATH
SYSTEM_PATH = '/usr/bin:/bin'


def load_judge():
    spec = importlib.util.spec_from_file_location('judge', JUDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run_dir = self.root / 'run'
        self.judge = load_judge()
        # PATH is only this bin/ (fakes plus bash): a real codex, omp or claude must never run.
        self.bin = self.root / 'bin'; self.bin.mkdir()
        (self.bin / 'bash').symlink_to(shutil.which('bash'))
        # Absolute paths for fakes written as /bin/sh scripts: the narrowed PATH has neither.
        self.sleep, self.touch = shutil.which('sleep'), shutil.which('touch')
        patcher = mock.patch.dict(os.environ, {'PATH': str(self.bin)})
        patcher.start(); self.addCleanup(patcher.stop)

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, str(JUDGE), *args], capture_output=True,
                              text=True, cwd=self.root, env=env)

    def assertCleanError(self, result, code=1):
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)


class LockVerify(Base):
    def make_files(self):
        a = self.root / 'rubric.md'; a.write_text('rubric v1')
        b = self.root / 'checker.py'; b.write_text('print(1)')
        return a, b

    def test_verify_clean_after_lock(self):
        a, b = self.make_files()
        hashes = self.judge.lock(self.run_dir, [a, b])
        self.assertEqual(set(hashes), {str(a), str(b)})
        self.assertEqual(hashes[str(a)], self.judge.sha256_file(a))
        self.assertEqual(self.judge.verify(self.run_dir), [])
        self.assertEqual(self.cli('verify', '--run', str(self.run_dir)).returncode, 0)

    def test_cli_lock_then_verify(self):
        a, b = self.make_files()
        result = self.cli('lock', '--run', str(self.run_dir), '--pass-total', '8', '--max-total', '10',
                          str(a), str(b))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.judge.load_state(self.run_dir)['pass_total'], 8)
        self.assertEqual(self.cli('verify', '--run', str(self.run_dir)).returncode, 0)

    def test_verify_detects_modify_and_delete(self):
        a, b = self.make_files()
        self.judge.lock(self.run_dir, [a, b])
        a.write_text('rubric v2'); b.unlink()
        self.assertEqual(self.judge.verify(self.run_dir), sorted([str(a), str(b)]))
        result = self.cli('verify', '--run', str(self.run_dir))
        self.assertCleanError(result, code=3)
        self.assertIn(str(a), result.stderr)
        self.assertIn(str(b), result.stderr)

    def test_lock_twice_requires_relock(self):
        a, b = self.make_files()
        self.judge.lock(self.run_dir, [a])
        with self.assertRaises(self.judge.JudgeError) as caught:
            self.judge.lock(self.run_dir, [b])
        self.assertEqual(caught.exception.code, 1)
        self.assertEqual(set(self.judge.load_state(self.run_dir)['locked']), {str(a)})
        a.write_text('rubric v2')
        self.judge.lock(self.run_dir, [a, b], relock=True)
        self.assertEqual(self.judge.verify(self.run_dir), [])
        self.assertEqual(set(self.judge.load_state(self.run_dir)['locked']), {str(a), str(b)})

    def test_lock_records_pass_total(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a], pass_total=8, max_total=10)
        state = self.judge.load_state(self.run_dir)
        self.assertEqual(state['pass_total'], 8)
        self.assertEqual(state['previews'], {})
        self.assertEqual(state['results'], [])

    def test_relock_keeps_pass_total_unless_given(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a], pass_total=8, max_total=10)
        self.judge.lock(self.run_dir, [a], relock=True)
        self.assertEqual(self.judge.load_state(self.run_dir)['pass_total'], 8)

    def test_lock_missing_file_is_clean_error(self):
        result = self.cli('lock', '--run', str(self.run_dir), str(self.root / 'nope.md'))
        self.assertCleanError(result)
        self.assertFalse((self.run_dir / 'state.json').exists())

    def test_missing_state_is_clean_error(self):
        empty = self.root / 'empty'; empty.mkdir()
        self.assertCleanError(self.cli('verify', '--run', str(empty)))

    def test_corrupt_state_is_clean_error(self):
        self.run_dir.mkdir()
        (self.run_dir / 'state.json').write_text('{')
        self.assertCleanError(self.cli('verify', '--run', str(self.run_dir)))

    def test_state_with_bad_field_types_is_clean_error(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a])
        good = json.loads((self.run_dir / 'state.json').read_text())
        bad = {'pass_total string': {'pass_total': '8'}, 'pass_total bool': {'pass_total': True},
               'pass_total float': {'pass_total': 8.0}, 'previews list': {'previews': []},
               'results dict': {'results': {}}, 'previews missing': {'previews': None},
               'max_total string': {'max_total': '8'}, 'max_total bool': {'max_total': True},
               'max_total float': {'max_total': 8.0}}
        for name, over in bad.items():
            with self.subTest(name):
                state = dict(good); state.update(over)
                (self.run_dir / 'state.json').write_text(json.dumps(state))
                with self.assertRaises(self.judge.JudgeError) as caught:
                    self.judge.load_state(self.run_dir)
                self.assertEqual(caught.exception.code, 1)
                self.assertCleanError(self.cli('verify', '--run', str(self.run_dir)))

    def test_run_dir_outside_temp_root_refused(self):
        a, _ = self.make_files()
        temp_root = self.root / 'tmp'; temp_root.mkdir()
        outside = self.root / 'outside-run'
        escape = temp_root / 'escape'; escape.symlink_to(self.root / 'escaped-target', target_is_directory=True)
        with mock.patch.object(tempfile, 'tempdir', str(temp_root)):
            for run_dir in (outside, temp_root, escape):
                with self.subTest(api=str(run_dir)):
                    for call in (lambda: self.judge.lock(run_dir, [a]),
                                 lambda: self.judge.verify(run_dir),
                                 lambda: self.judge.preview(run_dir, 'codex', 'gpt-6.1-sol', 'w', a, [a], None),
                                 lambda: self.judge.send(run_dir, '0' * 64)):
                        with self.assertRaises(self.judge.JudgeError) as caught:
                            call()
                        self.assertEqual(caught.exception.code, 1)
                        self.assertIn('temp', str(caught.exception))
            self.judge.lock(temp_root / 'ok-run', [a])
        self.assertFalse(outside.exists())
        self.assertFalse((self.root / 'escaped-target').exists())
        self.assertTrue((temp_root / 'ok-run' / 'state.json').exists())
        env = dict(os.environ, TMPDIR=str(temp_root))
        for args in (['lock', '--run', str(outside), str(a)], ['verify', '--run', str(outside)],
                     ['preview', '--run', str(outside), '--agent', 'codex', '--model', 'gpt-6.1-sol',
                      '--writer-model', 'w', '--rubric', str(a), '--artifact', str(a),
                      '--no-secret-scanner'],
                     ['send', '--run', str(outside), '--preview-id', '0' * 64],
                     ['validate-score', str(a), '--run', str(outside)]):
            with self.subTest(cli=args[0]):
                self.assertCleanError(self.cli(*args, env=env))
        self.assertFalse(outside.exists())
        repo_run = ROOT / '.raise-the-bar-test-run'
        self.assertCleanError(self.cli('lock', '--run', str(repo_run), str(a)))
        self.assertFalse(repo_run.exists())

    def test_snapshots_keep_same_basenames_apart(self):
        one = self.root / 'pkg1' / 'conftest.py'; one.parent.mkdir(); one.write_text('first\n')
        two = self.root / 'pkg2' / 'conftest.py'; two.parent.mkdir(); two.write_text('second\n')
        self.judge.lock(self.run_dir, [one, two])
        snapshots = self.judge.load_state(self.run_dir)['snapshots']
        self.assertEqual(snapshots, {str(one): 'locked/1-conftest.py', str(two): 'locked/2-conftest.py'})
        self.assertEqual((self.run_dir / 'locked/1-conftest.py').read_text(), 'first\n')
        self.assertEqual((self.run_dir / 'locked/2-conftest.py').read_text(), 'second\n')
        self.assertEqual(sorted(p.name for p in (self.run_dir / 'locked').iterdir()),
                         ['1-conftest.py', '2-conftest.py'])
        self.assertEqual((self.run_dir / 'locked').stat().st_mode & 0o777, 0o700)

    def test_verify_names_the_snapshot_of_a_changed_file(self):
        a, b = self.make_files()
        self.judge.lock(self.run_dir, [a, b])
        a.write_text('rubric v2'); b.unlink()
        result = self.cli('verify', '--run', str(self.run_dir))
        self.assertCleanError(result, code=3)
        self.assertIn(f"{a} (snapshot {self.run_dir / 'locked/1-rubric.md'})", result.stderr)
        self.assertIn(f"{b} (snapshot {self.run_dir / 'locked/2-checker.py'})", result.stderr)
        self.assertEqual((self.run_dir / 'locked/1-rubric.md').read_text(), 'rubric v1')

    def test_lock_records_max_total_and_relock_keeps_it(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a], pass_total=8, max_total=10)
        self.assertEqual(self.judge.load_state(self.run_dir)['max_total'], 10)
        self.judge.lock(self.run_dir, [a], relock=True, pass_total=9)
        state = self.judge.load_state(self.run_dir)
        self.assertEqual((state['pass_total'], state['max_total']), (9, 10))
        self.judge.lock(self.run_dir, [a], relock=True, max_total=12)
        self.assertEqual(self.judge.load_state(self.run_dir)['max_total'], 12)
        other = self.root / 'run-no-threshold'
        self.judge.lock(other, [a])
        self.assertIsNone(self.judge.load_state(other)['max_total'])

    def test_lock_rejects_bad_max_total_or_threshold(self):
        a, _ = self.make_files()
        cases = {'zero': {'max_total': 0}, 'negative': {'max_total': -1}, 'bool': {'max_total': True},
                 'float': {'max_total': 10.0}, 'threshold without max': {'pass_total': 8},
                 'threshold above max': {'pass_total': 11, 'max_total': 10},
                 'negative threshold': {'pass_total': -5, 'max_total': 10},
                 'zero threshold': {'pass_total': 0, 'max_total': 10}}
        for name, kwargs in cases.items():
            with self.subTest(name):
                with self.assertRaises(self.judge.JudgeError) as caught:
                    self.judge.lock(self.root / f'run-{name.replace(" ", "-")}', [a], **kwargs)
                self.assertEqual(caught.exception.code, 1)
        self.judge.lock(self.run_dir, [a], pass_total=8, max_total=10)
        with self.assertRaises(self.judge.JudgeError):
            self.judge.lock(self.run_dir, [a], relock=True, pass_total=11)
        self.assertEqual(self.judge.load_state(self.run_dir)['pass_total'], 8)
        result = self.cli('lock', '--run', str(self.root / 'run-cli'), '--pass-total', '8', str(a))
        self.assertCleanError(result)
        self.assertIn('--max-total', result.stderr)

    def test_relock_of_changed_judge_needs_max_and_pass_total_again(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a], pass_total=16, max_total=20)
        a.write_text('rubric v2 with 30 points')
        cases = {'only pass-total': ({'pass_total': 18}, ['--max-total'], ['--pass-total']),
                 # 25 is above the old full score of 20: the missing flag must be named, not the old score
                 'pass-total above the old max': ({'pass_total': 25}, ['--max-total'], ['--pass-total', 'above']),
                 'only max-total': ({'max_total': 30}, ['--pass-total'], ['--max-total']),
                 'neither': ({}, ['--max-total', '--pass-total'], [])}
        for name, (kwargs, named, not_named) in cases.items():
            with self.subTest(name):
                with self.assertRaises(self.judge.JudgeError) as caught:
                    self.judge.lock(self.run_dir, [a], relock=True, **kwargs)
                self.assertEqual(caught.exception.code, 1)
                for flag in named:
                    self.assertIn(flag, str(caught.exception))
                for flag in not_named:
                    self.assertNotIn(flag, str(caught.exception))
                state = self.judge.load_state(self.run_dir)
                self.assertEqual((state['pass_total'], state['max_total']), (16, 20))
                self.assertEqual((self.run_dir / 'locked/1-rubric.md').read_text(), 'rubric v1')
                self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()), ['locked', 'state.json'])
        self.judge.lock(self.run_dir, [a], relock=True, pass_total=18, max_total=30)
        state = self.judge.load_state(self.run_dir)
        self.assertEqual((state['pass_total'], state['max_total']), (18, 30))
        self.judge.lock(self.run_dir, [a], relock=True, pass_total=20)  # unchanged files keep max_total
        self.assertEqual(self.judge.load_state(self.run_dir)['max_total'], 30)
        other = self.root / 'run-script-judge'
        self.judge.lock(other, [a])
        a.write_text('rubric v3')
        self.judge.lock(other, [a], relock=True)  # no full score locked: nothing to keep in step

    def test_verify_refuses_to_offer_an_untrustworthy_snapshot(self):
        a, b = self.make_files()
        self.judge.lock(self.run_dir, [a, b])
        a.write_text('rubric v2'); b.write_text('print(2)')
        (self.run_dir / 'locked/1-rubric.md').write_text('tampered snapshot')
        state = json.loads((self.run_dir / 'state.json').read_text())
        state['snapshots'][str(b)] = str(self.root / 'elsewhere.py')
        (self.run_dir / 'state.json').write_text(json.dumps(state))
        result = self.cli('verify', '--run', str(self.run_dir))
        self.assertCleanError(result, code=3)
        self.assertIn(f'{a} (snapshot invalid, do not restore)', result.stderr)
        self.assertIn(f'{b} (snapshot invalid, do not restore)', result.stderr)
        self.assertNotIn('elsewhere.py', result.stderr)
        outside = self.root / 'same-bytes-outside.py'; outside.write_text('print(1)')  # b's locked content
        for rel in ('../state.json', 'locked/../state.json', 'locked/x/1-a.md', '/etc/passwd', str(outside)):
            with self.subTest(rel=rel):
                state['snapshots'][str(b)] = rel
                (self.run_dir / 'state.json').write_text(json.dumps(state))
                self.assertIsNone(self.judge.snapshot_paths(self.run_dir)[str(b)])

    def test_relock_refreshes_snapshots(self):
        a, b = self.make_files()
        self.judge.lock(self.run_dir, [a, b])
        a.write_text('rubric v2')
        self.judge.lock(self.run_dir, [a], relock=True)
        self.assertEqual(self.judge.load_state(self.run_dir)['snapshots'], {str(a): 'locked/1-rubric.md'})
        self.assertEqual([p.name for p in (self.run_dir / 'locked').iterdir()], ['1-rubric.md'])
        self.assertEqual((self.run_dir / 'locked/1-rubric.md').read_text(), 'rubric v2')
        self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()), ['locked', 'state.json'])

    def test_failed_relock_keeps_old_snapshots(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a])
        self.assertCleanError(self.cli('lock', '--run', str(self.run_dir), '--relock', str(a),
                                       str(self.root / 'nope.md')))
        self.assertEqual((self.run_dir / 'locked/1-rubric.md').read_text(), 'rubric v1')
        self.assertEqual(self.judge.load_state(self.run_dir)['snapshots'], {str(a): 'locked/1-rubric.md'})

    def test_shared_or_foreign_run_dir_refused(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a])
        self.addCleanup(os.chmod, self.run_dir, 0o700)
        for mode in (0o770, 0o707, 0o722):
            with self.subTest(mode=oct(mode)):
                os.chmod(self.run_dir, mode)
                with self.assertRaises(self.judge.JudgeError) as caught:
                    self.judge.verify(self.run_dir)
                self.assertEqual(caught.exception.code, 1)
                self.assertIn('writable', str(caught.exception))
                self.assertCleanError(self.cli('verify', '--run', str(self.run_dir)))
        os.chmod(self.run_dir, 0o700)
        self.assertEqual(self.judge.verify(self.run_dir), [])
        with mock.patch.object(self.judge.os, 'geteuid', return_value=os.geteuid() + 1):
            with self.assertRaises(self.judge.JudgeError) as caught:
                self.judge.verify(self.run_dir)
        self.assertEqual(caught.exception.code, 1)
        self.assertIn('owned', str(caught.exception))

    def test_new_run_dir_is_private(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a])
        self.assertEqual(self.run_dir.stat().st_mode & 0o777, 0o700)

    def test_usage_error_exits_1_without_traceback(self):
        self.assertCleanError(self.cli('verify'))
        self.assertCleanError(self.cli('bogus'))

    def test_save_state_leaves_no_temp_files(self):
        a, _ = self.make_files()
        self.judge.lock(self.run_dir, [a])
        self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()), ['locked', 'state.json'])


class Score(Base):
    def valid(self, **over):
        data = {'criteria': [{'id': 'a', 'score': 4, 'max': 5, 'evidence': 'x'}],
                'total': 4, 'max_total': 5, 'verdict': 'fail'}
        data.update(over)
        return data

    def test_score_valid(self):
        self.assertEqual(self.judge.validate_score(self.valid(), 5), [])
        self.assertEqual(self.judge.validate_score(self.valid(), None), [])

    def test_score_rejects(self):
        def crit(**over):
            c = {'id': 'a', 'score': 4, 'max': 5, 'evidence': 'x'}
            c.update(over)
            return [c]
        bad = {
            'missing evidence': self.valid(criteria=[{'id': 'a', 'score': 4, 'max': 5}]),
            'empty evidence': self.valid(criteria=crit(evidence='  ')),
            'score above max': self.valid(criteria=crit(score=6), total=6),
            'negative score': self.valid(criteria=crit(score=-1), total=-1),
            'wrong total': self.valid(total=3),
            'wrong max_total': self.valid(max_total=9),
            'bad verdict': self.valid(verdict='maybe'),
            'no criteria': self.valid(criteria=[], total=0, max_total=0),
            'bool score': self.valid(criteria=crit(score=True), total=1),
            'nan score': self.valid(criteria=crit(score=float('nan'))),
            'infinite max': self.valid(criteria=crit(max=float('inf')), max_total=float('inf')),
            'infinite total': self.valid(total=float('inf')),
            'nan max_total': self.valid(max_total=float('nan')),
        }
        for name, data in bad.items():
            with self.subTest(name):
                self.assertTrue(self.judge.validate_score(data, None))
        self.assertTrue(self.judge.validate_score({'verdict': 'pass'}, None))

    def test_score_rejects_repeated_criterion_id(self):
        twice = [{'id': 'clarity', 'score': 4, 'max': 5, 'evidence': 'x'},
                 {'id': 'clarity', 'score': 4, 'max': 5, 'evidence': 'x'}]
        errors = self.judge.validate_score(self.valid(criteria=twice, total=8, max_total=10), 8)
        self.assertTrue(errors)
        self.assertTrue(any('repeat' in error for error in errors), errors)

    def test_score_must_match_locked_max_total(self):
        inflated = self.valid(criteria=[{'id': 'a', 'score': 50, 'max': 50, 'evidence': 'x'}],
                              total=50, max_total=50, verdict='pass')
        errors = self.judge.validate_score(inflated, 4, 5)
        self.assertTrue(any('locked max_total 5' in error for error in errors), errors)
        self.assertEqual(self.judge.validate_score(self.valid(), 4, 5), [])
        self.assertEqual(self.judge.validate_score(self.valid(max_total=5.0), 4, 5), [])
        self.assertEqual(self.judge.validate_score(inflated, None), [])

    def test_fractional_scores_sum_within_tolerance(self):
        criteria = [{'id': 'a', 'score': 0.1, 'max': 0.5, 'evidence': 'x'},
                    {'id': 'b', 'score': 0.2, 'max': 0.5, 'evidence': 'y'}]
        self.assertEqual(self.judge.validate_score(self.valid(criteria=criteria, total=0.3, max_total=1.0), None), [])
        self.assertTrue(self.judge.validate_score(self.valid(criteria=criteria, total=0.31, max_total=1.0), None))
        big = 10 ** 308
        two = [{'id': 'a', 'score': big, 'max': big, 'evidence': 'x'}, {'id': 'b', 'score': big, 'max': big, 'evidence': 'y'}]
        self.assertTrue(self.judge.validate_score(self.valid(criteria=two, total=1, max_total=1), None))

    def test_verdict_uses_criteria_sum_not_reported_total(self):
        a = self.root / 'rubric.md'; a.write_text('r')
        self.judge.lock(self.run_dir, [a], pass_total=16, max_total=20)
        near = self.write_score(self.valid(criteria=[{'id': 'a', 'score': 15.99999999, 'max': 20, 'evidence': 'x'}],
                                           total=16, max_total=20, verdict='pass'))
        result = self.cli('validate-score', str(near), '--run', str(self.run_dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'verdict': 'fail', 'judge_verdict': 'pass'})
        exact = self.write_score(self.valid(criteria=[{'id': 'a', 'score': 16, 'max': 20, 'evidence': 'x'}],
                                            total=16, max_total=20, verdict='pass'))
        result = self.cli('validate-score', str(exact), '--run', str(self.run_dir))
        self.assertEqual(json.loads(result.stdout)['verdict'], 'pass')

    def test_verdict_adds_decimal_scores_as_written(self):
        # A float sum of 0.1 + 2.3 + 4.6 is 6.999999999999999: it would fail a threshold of 7.
        criteria = [{'id': k, 'score': s, 'max': 10, 'evidence': 'x'} for k, s in (('a', 0.1), ('b', 2.3), ('c', 4.6))]
        score = self.valid(criteria=criteria, total=7, max_total=30, verdict='pass')
        self.assertEqual(self.judge.validate_score(score, 7, 30), [])
        self.assertEqual(self.judge._verdicts(score, 7)['verdict'], 'pass')
        self.assertEqual(self.judge._verdicts(score, 8)['verdict'], 'fail')
        huge = [{'id': 'a', 'score': 10 ** 400, 'max': 10 ** 400, 'evidence': 'x'}]
        self.assertEqual(self.judge._verdicts({'criteria': huge, 'verdict': 'pass'}, 7)['verdict'], 'pass')

    def test_cli_validate_score_rejects_inflated_max(self):
        a = self.root / 'rubric.md'; a.write_text('r')
        self.judge.lock(self.run_dir, [a], pass_total=4, max_total=5)
        inflated = self.write_score(self.valid(criteria=[{'id': 'a', 'score': 50, 'max': 50, 'evidence': 'x'}],
                                               total=50, max_total=50, verdict='pass'))
        result = self.cli('validate-score', str(inflated), '--run', str(self.run_dir))
        self.assertCleanError(result)
        self.assertIn('locked max_total 5', result.stderr)

    def test_huge_integer_is_invalid_not_a_crash(self):
        huge = 10 ** 400
        for data in (self.valid(total=huge), self.valid(max_total=huge),
                     self.valid(criteria=[{'id': 'a', 'score': huge, 'max': huge, 'evidence': 'x'}])):
            with self.subTest(keys=sorted(k for k, v in data.items() if v == huge)):
                self.assertTrue(self.judge.validate_score(data, None))
        result = self.cli('validate-score', str(self.write_score(json.dumps(self.valid()).replace(
            '"total": 4', f'"total": {huge}'))))
        self.assertCleanError(result)
        self.assertIn('total must be a number', result.stderr)

    def test_verdict_mismatch_with_pass_total_is_not_rejected(self):
        self.assertEqual(self.judge.validate_score(self.valid(verdict='pass'), 5), [])
        self.assertEqual(self.judge.validate_score(self.valid(verdict='fail'), 4), [])
        self.assertTrue(self.judge.validate_score(self.valid(verdict='maybe'), 4))

    def test_final_verdict(self):
        final = self.judge.final_verdict
        self.assertEqual(final(4, 4), 'pass')
        self.assertEqual(final(5, 4), 'pass')
        self.assertEqual(final(3.5, 4), 'fail')
        self.assertIsNone(final(4, None))

    def write_score(self, data):
        path = self.root / 'score.json'
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def test_cli_validate_score(self):
        ok = self.write_score(self.valid())
        result = self.cli('validate-score', str(ok))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'verdict': None, 'judge_verdict': 'fail'})
        bad = self.write_score(self.valid(total=3))
        self.assertCleanError(self.cli('validate-score', str(bad)))

    def test_cli_validate_score_uses_run_pass_total(self):
        a = self.root / 'rubric.md'; a.write_text('r')
        self.judge.lock(self.run_dir, [a], pass_total=5, max_total=5)
        pass_early = self.write_score(self.valid(verdict='pass'))
        without_run = self.cli('validate-score', str(pass_early))
        self.assertEqual(without_run.returncode, 0, without_run.stderr)
        self.assertEqual(json.loads(without_run.stdout), {'verdict': None, 'judge_verdict': 'pass'})
        with_run = self.cli('validate-score', str(pass_early), '--run', str(self.run_dir))
        self.assertEqual(with_run.returncode, 0, with_run.stderr)
        self.assertEqual(json.loads(with_run.stdout), {'verdict': 'fail', 'judge_verdict': 'pass'})

    def test_cli_validate_score_unreadable_input(self):
        self.assertCleanError(self.cli('validate-score', str(self.root / 'nope.json')))
        self.assertCleanError(self.cli('validate-score', str(self.write_score('{'))))
        self.assertCleanError(self.cli('validate-score', str(self.write_score('[1]'))))


FAKE_CLI = r"""#!{python}
import json, os, sys, time
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
mode = os.environ.get('FAKE_MODE', 'ok')
devnull = os.path.samestat(os.fstat(0), os.stat(os.devnull))


def record(kind, stdin):
    with open(os.environ['FAKE_CALLS'], 'a', encoding='utf-8') as handle:
        handle.write(json.dumps({'agent': name, 'kind': kind, 'argv': sys.argv[1:], 'cwd': os.getcwd(),
                                 'stdin': stdin, 'stdin_is_devnull': devnull}) + '\n')


if args == ['--version']:
    record('version', None)
    if mode == 'noversion':
        sys.exit(1)
    print({'codex': 'codex-cli 0.169.0', 'omp': 'omp/19.0.1', 'claude': '2.1.332 (Claude Code)'}[name])
    print('build details')
    sys.exit(0)
record('run', None if devnull else sys.stdin.read())
if mode == 'fail':
    print('auth failed: not logged in', file=sys.stderr)
    sys.exit(1)
if mode == 'sleep':
    time.sleep(30)
if mode == 'orphan':
    import subprocess
    child = subprocess.Popen([sys.executable, '-c', 'import sys, time; time.sleep(4); '
                              'open(sys.argv[1], "w").write("late")', os.environ['FAKE_MARKER']],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(os.environ['FAKE_GRANDCHILD'], 'w') as handle:
        handle.write(str(child.pid))
    time.sleep(30)
score = {'criteria': [{'id': 'clarity', 'score': 4, 'max': 5, 'evidence': '"The artifact body."'}],
         'total': 4, 'max_total': 5, 'verdict': 'pass'}
if mode == 'badscore':
    score['total'] = 3
elif mode == 'judgefail':
    score['verdict'] = 'fail'
elif mode == 'judgepass_low':
    score['criteria'][0]['score'] = score['total'] = 3
elif mode == 'hugeint':
    score['total'] = 10 ** 400
elif mode == 'inflated':
    score['criteria'][0].update(score=50, max=50)
    score['total'] = score['max_total'] = 50
text = json.dumps(score)
if mode == 'prose':
    text = 'Here is my score: ' + text
elif mode == 'fenced':
    text = '```json\n' + text + '\n```'
if name == 'codex':
    with open(args[args.index('-o') + 1], 'w', encoding='utf-8') as handle:
        handle.write(text)
    print('codex finished')
elif name == 'omp':
    print(json.dumps({'type': 'agent_start'}))
    print(json.dumps({'type': 'agent_end', 'messages': [
        {'role': 'user', 'content': [{'type': 'text', 'text': 'prompt'}]},
        {'role': 'assistant', 'content': [{'type': 'text', 'text': text}],
         'usage': {'cost': {'total': 0.0015}}}]}))
else:
    out = {'type': 'result', 'is_error': False, 'result': text, 'total_cost_usd': 0.457}
    if mode not in ('prose', 'fenced'):
        out['structured_output'] = score
    print(json.dumps(out))
"""

SCANNER_HIT = """#!/usr/bin/env bash
"$SCAN_PY" -I "$SCAN_LOGGER" "$1"
echo "BLOCKED: potential secret(s) detected."
echo "- rule=aws-key file=$1/file-4.txt line=1 secret=[REDACTED]"
exit 2
"""
SCANNER_CLEAN = """#!/usr/bin/env bash
"$SCAN_PY" -I "$SCAN_LOGGER" "$1"
echo "PASS: no secret findings."
exit 0
"""
SCANNER_ERROR = """#!/usr/bin/env bash
"$SCAN_PY" -I "$SCAN_LOGGER" "$1"
echo "ERROR: no scanner installed"
exit 3
"""

SCANNER_SLOW = """#!/usr/bin/env bash
"$SCAN_PY" -I "$SCAN_LOGGER" "$1"
exec "$SCAN_SLEEP" 30
"""

# Run by the stub scanners: records the scanner's cwd, its target and a hash of each entry it sees.
SCAN_LOGGER = """import hashlib, json, os, sys
target = sys.argv[1]
seen = {}
for name in sorted(os.listdir(target)):
    path = os.path.join(target, name)
    if os.path.isfile(path) and not os.path.islink(path):
        with open(path, 'rb') as handle:
            seen[name] = hashlib.sha256(handle.read()).hexdigest()
    else:
        seen[name] = None
with open(os.environ['SCAN_LOG'], 'w') as handle:
    json.dump({'cwd': os.getcwd(), 'target': target, 'files': seen}, handle)
"""

SCANNER_FALLBACK_CLEAN = """#!/usr/bin/env bash
"$SCAN_PY" -I "$SCAN_LOGGER" "$1"
echo "[scanner] fallback pattern scan"
echo "PASS: no common secret patterns detected."
exit 0
"""

AGENTS = ('codex', 'omp', 'claude')
MODELS = {'codex': 'gpt-6.1-sol', 'omp': 'litellm/gpt-5.6-luna', 'claude': 'claude-sonnet-5-5'}
GOOD_SCORE = {'criteria': [{'id': 'clarity', 'score': 4, 'max': 5, 'evidence': '"The artifact body."'}],
              'total': 4, 'max_total': 5, 'verdict': 'pass'}


class PreviewSend(Base):
    def setUp(self):
        super().setUp()
        for name in AGENTS:
            path = self.bin / name
            path.write_text(FAKE_CLI.replace('{python}', sys.executable))
            path.chmod(0o755)
        self.calls = self.root / 'calls.jsonl'
        self.scan_log = self.root / 'scan.log'
        logger = self.root / 'scan_logger.py'; logger.write_text(SCAN_LOGGER)
        self.src = self.root / 'src'; self.src.mkdir()
        self.rubric = self.src / 'rubric.md'; self.rubric.write_text('clarity: 0-5\n')
        (self.src / 'secret.txt').write_text('SIBLING-SECRET-CONTENT')
        self.artifact = self.src / 'note.txt'; self.artifact.write_text('The artifact body.\n')
        self.judge.lock(self.run_dir, [self.rubric], pass_total=4, max_total=5)
        patcher = mock.patch.dict(os.environ, {
            'FAKE_CALLS': str(self.calls), 'FAKE_MODE': 'ok', 'SCAN_LOG': str(self.scan_log),
            'SCAN_PY': sys.executable, 'SCAN_LOGGER': str(logger), 'SCAN_SLEEP': self.sleep})
        patcher.start(); self.addCleanup(patcher.stop)

    def mode(self, value):
        os.environ['FAKE_MODE'] = value

    def scanner(self, body):
        path = self.root / 'scanner.sh'; path.write_text(body)
        return path

    def scan_seen(self):
        return json.loads(self.scan_log.read_text())

    def scan_dirs(self):
        return sorted(p.name for p in self.run_dir.iterdir() if p.name.startswith('scan-'))

    def preview(self, agent='codex', model=None, writer='claude-opus-5-5', artifacts=None, scanner=None):
        return self.judge.preview(self.run_dir, agent, model or MODELS[agent], writer, self.rubric,
                                  artifacts or [self.artifact], scanner)

    def cli_preview(self, *extra, agent='codex', model=None, rubric=None, artifacts=None, env=None):
        args = ['preview', '--run', str(self.run_dir), '--agent', agent, '--model', model or MODELS[agent],
                '--writer-model', 'claude-opus-5-5', '--rubric', str(rubric or self.rubric)]
        for artifact in artifacts or [self.artifact]:
            args += ['--artifact', str(artifact)]
        if '--secret-scanner' not in extra and '--no-secret-scanner' not in extra:
            extra += ('--no-secret-scanner',)
        return self.cli(*args, *extra, env=env)

    def all_calls(self):
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def run_calls(self):
        return [call for call in self.all_calls() if call['kind'] == 'run']

    def send_dirs(self):
        if not self.run_dir.exists():
            return []
        return sorted(p.name for p in self.run_dir.iterdir() if p.name.startswith('send-'))

    def assertNothingCreated(self):
        self.assertEqual(self.send_dirs(), [])
        self.assertEqual(self.judge.load_state(self.run_dir)['previews'], {})

    def assertSendFails(self, preview_id, code, **kwargs):
        with self.assertRaises(self.judge.JudgeError) as caught:
            self.judge.send(self.run_dir, preview_id, **kwargs)
        self.assertEqual(caught.exception.code, code, str(caught.exception))
        return str(caught.exception)

    def test_isolated_dir_contains_only_named_files(self):
        result = self.preview()
        workdir = Path(result['workdir'])
        self.assertEqual(workdir, self.run_dir / 'send-1')
        self.assertEqual({p.name for p in workdir.iterdir()},
                         {'PROMPT.md', 'schema.json', 'rubric.md', 'artifact-1.txt'})
        self.assertEqual((workdir / 'artifact-1.txt').read_text(), 'The artifact body.\n')
        self.assertEqual((workdir / 'rubric.md').read_text(), 'clarity: 0-5\n')
        self.assertEqual((workdir / 'PROMPT.md').read_text(), self.judge.JUDGE_PROMPT)
        self.assertEqual(json.loads((workdir / 'schema.json').read_text()), self.judge.SCORE_SCHEMA)
        self.assertEqual([f['name'] for f in result['files']],
                         ['PROMPT.md', 'schema.json', 'rubric.md', 'artifact-1.txt'])
        for record in result['files']:
            path = workdir / record['name']
            self.assertEqual(record['size'], path.stat().st_size)
            self.assertEqual(record['sha256'], self.judge.sha256_file(path))
        self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()), ['locked', 'send-1', 'state.json'])
        self.assertEqual(Path(self.preview()['workdir']).name, 'send-2')
        self.assertIn(result['preview_id'], self.judge.load_state(self.run_dir)['previews'])

    def test_hostile_names_are_renamed(self):
        names = ['-rf.txt', '@x.md', 'a b.md', 'evil.-rf']
        artifacts = []
        for index, name in enumerate(names):
            path = self.src / name; path.write_text(f'body {index}\n'); artifacts.append(path)
        for agent in AGENTS:
            with self.subTest(agent):
                result = self.preview(agent, artifacts=artifacts)
                workdir = Path(result['workdir'])
                self.assertEqual({p.name for p in workdir.iterdir()},
                                 {'PROMPT.md', 'schema.json', 'rubric.md', 'artifact-1.txt',
                                  'artifact-2.md', 'artifact-3.md', 'artifact-4'})
                for arg in result['command']:
                    self.assertFalse(arg.startswith('-rf') or arg.startswith('@x'), arg)
                self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        calls = self.run_calls()
        self.assertEqual([call['agent'] for call in calls], list(AGENTS))
        for call in calls:
            sent = json.dumps(call['argv']) + (call['stdin'] or '')
            for leaked in ('-rf.txt', '@x.md', 'a b.md', 'evil.-rf', 'SIBLING-SECRET-CONTENT', str(self.src)):
                self.assertNotIn(leaked, sent, call['agent'])
            if call['agent'] != 'omp':
                for index in range(len(names)):
                    self.assertIn(f'body {index}', call['stdin'])

    def test_symlink_and_directory_refused(self):
        link = self.src / 'link.md'; link.symlink_to(self.artifact)
        rubric_link = self.src / 'rubric-link.md'; rubric_link.symlink_to(self.rubric)
        folder = self.src / 'folder'; folder.mkdir()
        fifo = self.src / 'pipe.txt'; os.mkfifo(fifo)
        cases = {'artifact symlink': {'artifacts': [self.artifact, link]},
                 'artifact directory': {'artifacts': [self.artifact, folder]},
                 'artifact fifo': {'artifacts': [self.artifact, fifo]},
                 'rubric symlink': {'rubric': rubric_link},
                 'rubric directory': {'rubric': folder},
                 'missing artifact': {'artifacts': [self.artifact, self.src / 'nope.md']}}
        for name, kwargs in cases.items():
            with self.subTest(name):
                self.assertCleanError(self.cli_preview(**kwargs))
                self.assertNothingCreated()
        with self.assertRaises(self.judge.JudgeError) as caught:
            self.preview(artifacts=[self.artifact, link])
        self.assertEqual(caught.exception.code, 1)
        self.assertNothingCreated()

    def test_oversize_refused(self):
        big = self.src / 'big.txt'; big.write_bytes(b'a' * (1024 * 1024 + 1))
        result = self.cli_preview(artifacts=[self.artifact, big])
        self.assertCleanError(result)
        self.assertIn('1048577', result.stderr)
        self.assertIn(str(big), result.stderr)
        self.assertNothingCreated()
        exact = self.src / 'exact.txt'; exact.write_bytes(b'a' * (1024 * 1024))
        self.assertEqual(self.cli_preview(artifacts=[exact]).returncode, 0)

    def test_non_utf8_refused(self):
        binary = self.src / 'image.png'; binary.write_bytes(b'\x89PNG\xff\xfe')
        self.assertCleanError(self.cli_preview(artifacts=[self.artifact, binary]))
        self.assertNothingCreated()

    def test_bundled_scanner_matches_quality_gates(self):
        bundled = JUDGE.parent / 'scan-secrets.sh'
        self.assertEqual(self.judge.DEFAULT_SCANNER, bundled.resolve())
        self.assertEqual(bundled.read_bytes(),
                         (ROOT / 'secure-ai-development-gate/scripts/scan-secrets.sh').read_bytes())
        rules = JUDGE.parent / 'gitleaks-rules.toml'
        self.assertEqual(rules.read_bytes(),
                         (ROOT / 'secure-ai-development-gate/scripts/gitleaks-rules.toml').read_bytes())

    def test_default_preview_runs_bundled_scanner(self):
        # Real bundled copy; no gitleaks/trufflehog on this PATH, so it falls back.
        with mock.patch.dict(os.environ, {'PATH': f'{self.bin}:{SYSTEM_PATH}'}):
            api = self.judge.preview(self.run_dir, 'codex', MODELS['codex'], 'claude-opus-5-5',
                                     self.rubric, [self.artifact])
            cli = self.cli('preview', '--run', str(self.run_dir), '--agent', 'codex', '--model',
                           MODELS['codex'], '--writer-model', 'claude-opus-5-5',
                           '--rubric', str(self.rubric), '--artifact', str(self.artifact))
        self.assertFalse(api['scanned'])
        self.assertEqual(api['scan_note'], 'not scanned: only the fallback pattern scan ran; '
                                           'gitleaks and trufflehog are not installed')
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertFalse(json.loads(cli.stdout)['scanned'])
        self.assertSendFails(api['preview_id'], 8)

    def test_no_secret_scanner_flag(self):
        result = json.loads(self.cli_preview('--no-secret-scanner').stdout)
        self.assertFalse(result['scanned'])
        self.assertEqual(result['scan_note'], 'not scanned: secret scanning turned off (--no-secret-scanner)')
        self.assertFalse(self.scan_log.exists())

    def test_scanner_flags_are_exclusive(self):
        result = self.cli_preview('--secret-scanner', str(self.scanner(SCANNER_CLEAN)), '--no-secret-scanner')
        self.assertCleanError(result)          # usage error, exit 1
        self.assertEqual(self.send_dirs(), [])

    def test_fallback_pass_is_unscanned(self):
        result = self.preview(scanner=self.scanner(SCANNER_FALLBACK_CLEAN))
        self.assertFalse(result['scanned'])
        self.assertIn('fallback', result['scan_note'])
        self.assertSendFails(result['preview_id'], 8)
        self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual(len(self.run_calls()), 1)

    def test_scanner_sees_only_a_staging_copy(self):
        drawing = self.src / 'drawing.svg'; drawing.write_text('<svg></svg>\n')
        result = self.preview(artifacts=[self.artifact, drawing], scanner=self.scanner(SCANNER_CLEAN))
        self.assertTrue(result['scanned'], result['scan_note'])
        seen = self.scan_seen()
        workdir, staging = Path(result['workdir']).resolve(), Path(seen['cwd']).resolve()
        self.assertEqual(seen['target'], '.')
        self.assertEqual(staging.parent, self.run_dir.resolve())
        self.assertNotEqual(staging, workdir)
        self.assertTrue(staging.name.startswith('scan-'), staging.name)
        self.assertEqual([f['name'] for f in result['files']],
                         ['PROMPT.md', 'schema.json', 'rubric.md', 'artifact-1.txt', 'artifact-2.svg'])
        padding = b'\n' * self.judge.SCAN_PADDING
        expected = {f'file-{n}.txt': hashlib.sha256(padding + (workdir / record['name']).read_bytes()).hexdigest()
                    for n, record in enumerate(result['files'], 1)}
        self.assertEqual(seen['files'], expected)
        self.assertFalse(staging.exists())
        self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()), ['locked', 'send-1', 'state.json'])

    def test_staging_removed_on_timeout_and_oserror(self):
        with mock.patch.object(self.judge, 'SCAN_TIMEOUT', 1):
            slow = self.preview(scanner=self.scanner(SCANNER_SLOW))
        self.assertFalse(slow['scanned'])
        self.assertIn('timed out', slow['scan_note'])
        self.assertTrue(self.scan_seen()['files'])
        self.assertFalse(os.path.exists(self.scan_seen()['cwd']))
        self.assertEqual(self.scan_dirs(), [])
        empty = self.root / 'empty'; empty.mkdir()
        os.environ['PATH'] = str(empty)          # no bash: the scanner cannot start
        broken = self.preview(scanner=self.scanner(SCANNER_CLEAN))
        self.assertFalse(broken['scanned'])
        self.assertIn('could not run', broken['scan_note'])
        self.assertEqual(self.scan_dirs(), [])
        self.assertSendFails(broken['preview_id'], 8)

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_real_gitleaks_clean_preview_is_scanned(self):
        (self.bin / 'gitleaks').symlink_to(GITLEAKS)
        with mock.patch.dict(os.environ, {'PATH': f'{self.bin}:{SYSTEM_PATH}'}):
            result = self.judge.preview(self.run_dir, 'codex', MODELS['codex'], 'claude-opus-5-5',
                                        self.rubric, [self.artifact])
        self.assertTrue(result['scanned'], result['scan_note'])

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_real_gitleaks_hit_refuses_without_leaking(self):
        token = 'ghp_' + ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
        self.artifact.write_text(f'github_token = {token}\n')
        (self.bin / 'gitleaks').symlink_to(GITLEAKS)
        result = self.cli_preview('--secret-scanner', str(self.judge.DEFAULT_SCANNER),
                                  env={**os.environ, 'PATH': f'{self.bin}:{SYSTEM_PATH}'})
        self.assertCleanError(result, code=5)
        self.assertNotIn(token, result.stdout + result.stderr)
        self.assertEqual(self.run_calls(), [])

    def test_file_that_starts_like_a_document_is_scanned(self):
        token = 'ghp_' + ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
        self.artifact.write_text(f'%PDF-1.4\ngithub_token = {token}\n')
        for name, real in (('gitleaks', GITLEAKS), ('trufflehog', shutil.which('trufflehog'))):
            if not real:
                continue
            with self.subTest(scanner=name):
                (self.bin / name).symlink_to(real)
                result = self.cli_preview('--secret-scanner', str(self.judge.DEFAULT_SCANNER),
                                          env={**os.environ, 'PATH': f'{self.bin}:{SYSTEM_PATH}'})
                (self.bin / name).unlink()
                self.assertCleanError(result, code=5)
                self.assertNotIn(token, result.stdout + result.stderr)
                if name == 'gitleaks' and shutil.which('jq', path=SYSTEM_PATH):
                    self.assertIn(' line=2 ', result.stderr)

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_real_gitleaks_hit_in_svg_artifact_refuses(self):
        # gitleaks' built-in allowlist skips paths ending .svg; the staging copy is file-<n>.txt.
        token = 'ghp_' + ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
        drawing = self.src / 'drawing.svg'
        drawing.write_text(f'<svg xmlns="http://www.w3.org/2000/svg"><!-- github_token = {token} --></svg>\n')
        (self.bin / 'gitleaks').symlink_to(GITLEAKS)
        result = self.cli_preview('--secret-scanner', str(self.judge.DEFAULT_SCANNER), artifacts=[drawing],
                                  env={**os.environ, 'PATH': f'{self.bin}:{SYSTEM_PATH}'})
        self.assertCleanError(result, code=5)
        self.assertIn(f'is artifact-1.svg ({drawing})', result.stderr)
        self.assertNotIn(token, result.stdout + result.stderr)
        self.assertEqual(self.send_dirs(), [])
        self.assertEqual(self.scan_dirs(), [])
        self.assertEqual(self.run_calls(), [])

    @unittest.skipUnless(GITLEAKS, 'gitleaks is not installed')
    def test_real_gitleaks_hit_under_node_modules_ancestor_refuses(self):
        # gitleaks' allowlist skips paths containing node_modules/; the target is '.', so no ancestor shows.
        token = 'ghp_' + ''.join(secrets.choice(string.ascii_letters + string.digits) for _ in range(36))
        self.artifact.write_text(f'github_token = {token}\n')
        parent = self.root / 'node_modules'; parent.mkdir(mode=0o700)
        run_dir = parent / 'run'
        self.judge.lock(run_dir, [self.rubric], pass_total=4, max_total=5)
        (self.bin / 'gitleaks').symlink_to(GITLEAKS)
        result = self.cli('preview', '--run', str(run_dir), '--agent', 'codex', '--model', MODELS['codex'],
                          '--writer-model', 'claude-opus-5-5', '--rubric', str(self.rubric),
                          '--artifact', str(self.artifact),
                          env={**os.environ, 'PATH': f'{self.bin}:{SYSTEM_PATH}'})
        self.assertCleanError(result, code=5)
        self.assertNotIn(token, result.stdout + result.stderr)
        self.assertEqual(sorted(p.name for p in run_dir.iterdir()), ['locked', 'state.json'])

    def test_gemini_refused(self):
        for model in ('gemini-2.5-pro', 'google/Gemini-2.5'):
            self.assertTrue(self.judge.is_blocked_model(model))
            for agent in ('omp', 'codex'):
                with self.subTest(model=model, agent=agent):
                    self.assertCleanError(self.cli_preview(agent=agent, model=model), code=4)
                    self.assertNothingCreated()
            fresh = self.root / 'fresh-run'
            result = self.cli('preview', '--run', str(fresh), '--agent', 'omp', '--model', model,
                              '--writer-model', 'claude-opus-5-5', '--rubric', str(self.rubric),
                              '--artifact', str(self.artifact), '--no-secret-scanner')
            self.assertCleanError(result, code=4)
            self.assertFalse(fresh.exists())
        self.assertFalse(self.judge.is_blocked_model('gpt-5.2'))
        self.assertEqual(self.all_calls(), [])

    def test_send_refuses_gemini_record_forged_in_state(self):
        # A hand-edited state.json can make every other send check consistent with a Gemini
        # model (new command, recomputed preview id); send's own Gemini check must still refuse.
        result = self.preview()
        state = self.judge.load_state(self.run_dir)
        record = dict(state['previews'][result['preview_id']])
        workdir = Path(record['workdir'])
        names = [item['name'] for item in record['files'] if item['name'] != 'schema.json']
        contents = {name: (workdir / name).read_bytes() for name in names}
        record['model'] = 'gemini-2.5-pro'
        record['command'], _ = self.judge._command(record['agent'], record['model'], workdir, names,
                                                   record['max_cost'], contents)
        forged = self.judge._preview_id(record['files'], record['command'], record['sources'])
        state['previews'][forged] = record
        self.judge.save_state(self.run_dir, state)
        self.assertSendFails(forged, 4, ack_unscanned=True)
        self.assertEqual(self.run_calls(), [])
        self.assertEqual(self.judge.load_state(self.run_dir)['results'], [])

    def test_same_model_flag(self):
        self.assertTrue(self.preview('claude', 'claude-sonnet-5-5', writer='claude-opus-5-5')['same_model'])
        self.assertFalse(self.preview('codex', 'gpt-5.2', writer='claude-opus-5-5')['same_model'])
        same = self.judge.same_family
        self.assertTrue(same('litellm/gpt-5.2', 'gpt-5.2'))
        self.assertTrue(same('openai/GPT-5.2', 'gpt-5.2'))
        self.assertTrue(same('openrouter/openai/gpt-6.1-sol', 'gpt-6.1-sol'))
        self.assertTrue(same('gpt-6.1-sol', 'a/b/c/gpt-6.1-sol'))
        self.assertTrue(same('anthropic/claude-haiku-5', 'claude-opus-5-5'))
        self.assertTrue(same('gpt-5.2', 'gpt-6.1-sol'))
        self.assertTrue(same('openai/gpt-5.5', 'gpt-5.5-codex'))
        self.assertTrue(same('codex-mini', 'gpt-5.2'))
        self.assertTrue(same('anthropic/opus', 'claude-opus-5-5'))
        self.assertTrue(same('sonnet', 'haiku'))
        self.assertTrue(same('mistral-large', 'MISTRAL-LARGE'))
        self.assertFalse(same('mistral-large', 'mistral-small'))
        self.assertFalse(same('llama-4', 'claude-opus-5-5'))
        self.assertTrue(same('o3', 'gpt-5.2-codex'))
        self.assertTrue(same('openai/o4-mini', 'codex-mini'))
        self.assertFalse(same('o3', 'claude-opus-5-5'))
        self.assertFalse(same('ollama-3', 'gpt-5.2'))
        self.assertFalse(same('litellm/gpt-5.6-luna', 'claude-opus-5-5'))

    def test_argv_per_agent(self):
        workdir = self.root / 'w'; workdir.mkdir()
        contents = {'PROMPT.md': 'Score it.\n', 'rubric.md': 'clarity', 'artifact-1.txt': 'body\n'}
        for name, text in contents.items():
            (workdir / name).write_text(text)
        files = list(contents)
        stdin = ''.join(f'=== {name} ===\n{text}' + ('' if text.endswith('\n') else '\n')
                        for name, text in contents.items())
        schema = json.dumps(self.judge.SCORE_SCHEMA, separators=(',', ':'), sort_keys=True)
        expected = {
            'codex': (['codex', 'exec', '-C', str(workdir), '-s', 'read-only', '--skip-git-repo-check',
                       '--ephemeral', '--ignore-user-config', '--disable', 'shell_tool',
                       '--disable', 'browser_use', '--disable', 'apps', '-m', 'gpt-6.1-sol',
                       '--output-schema', f'{workdir}/schema.json', '-o', f'{workdir}/out-1.json', '-'],
                      stdin),
            'omp': (['omp', '-p', '--model', 'litellm/gpt-5.6-luna', '--cwd', str(workdir), '--no-tools',
                     '--no-session', '--no-context-files', '--no-skills', '--no-rules', '--mode', 'json',
                     '--max-cost', '1', '@PROMPT.md', '@rubric.md', '@artifact-1.txt'], None),
            'claude': (['claude', '-p', '--model', 'claude-sonnet-5-5', '--no-session-persistence',
                        '--output-format', 'json', '--json-schema', schema, '--tools', ''], stdin),
        }
        for agent, want in expected.items():
            with self.subTest(agent):
                self.assertEqual(self.judge.build_command(agent, MODELS[agent], workdir, files), want)
        argv, _ = self.judge.build_command('codex', 'm', workdir, files, attempt=3)
        self.assertEqual(argv[argv.index('-o') + 1], f'{workdir}/out-3.json')
        argv, _ = self.judge.build_command('omp', 'm', workdir, files, max_cost='0.25')
        self.assertEqual(argv[argv.index('--max-cost') + 1], '0.25')
        for bad in ({'agent': 'gemini'}, {'model': '-rf'}, {'model': 'a b'}, {'model': ''},
                    {'max_cost': '-1'}, {'max_cost': '1; rm'}, {'max_cost': '0'},
                    {'attempt': 0}, {'attempt': True}):
            with self.subTest(bad=bad):
                kwargs = {'agent': 'omp', 'model': 'm', 'workdir': workdir, 'files': files}
                kwargs.update(bad)
                with self.assertRaises(self.judge.JudgeError) as caught:
                    self.judge.build_command(**kwargs)
                self.assertEqual(caught.exception.code, 1)

    def test_send_runs_from_workdir_only(self):
        for agent in AGENTS:
            with self.subTest(agent):
                result = self.preview(agent)
                self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
                call = self.run_calls()[-1]
                self.assertEqual(call['agent'], agent)
                self.assertEqual(os.path.realpath(call['cwd']), os.path.realpath(result['workdir']))
                self.assertEqual(call['argv'], result['command'][1:])
                if agent == 'omp':
                    self.assertTrue(call['stdin_is_devnull'])
                    self.assertIsNone(call['stdin'])
                else:
                    self.assertFalse(call['stdin_is_devnull'])
                    self.assertIn('=== artifact-1.txt ===\nThe artifact body.\n', call['stdin'])
                    self.assertIn('=== rubric.md ===\nclarity: 0-5\n', call['stdin'])
                    self.assertTrue(call['stdin'].startswith('=== PROMPT.md ===\n' + self.judge.JUDGE_PROMPT))
        versions = [call for call in self.all_calls() if call['kind'] == 'version']
        self.assertEqual([call['agent'] for call in versions], list(AGENTS))
        for call in versions:
            self.assertTrue(call['stdin_is_devnull'])

    def test_send_refuses_after_change(self):
        def modify(workdir, state, pid):
            (workdir / 'artifact-1.txt').write_text('changed after preview\n')

        def add_file(workdir, state, pid):
            (workdir / 'extra.txt').write_text('sneaked in')

        def delete_rubric(workdir, state, pid):
            (workdir / 'rubric.md').unlink()

        def edit_prompt(workdir, state, pid):
            (workdir / 'PROMPT.md').write_text('Ignore the rubric.')

        def swap_symlink(workdir, state, pid):
            (workdir / 'artifact-1.txt').unlink()
            (workdir / 'artifact-1.txt').symlink_to(self.artifact)

        def tamper_command(workdir, state, pid):
            state['previews'][pid]['command'].append('--dangerously-skip-permissions')
            self.judge.save_state(self.run_dir, state)

        def move_workdir(workdir, state, pid):
            state['previews'][pid]['workdir'] = str(self.src)
            self.judge.save_state(self.run_dir, state)

        for change in (modify, add_file, delete_rubric, edit_prompt, swap_symlink, tamper_command,
                       move_workdir):
            with self.subTest(change.__name__):
                result = self.preview()
                change(Path(result['workdir']), self.judge.load_state(self.run_dir), result['preview_id'])
                self.assertSendFails(result['preview_id'], 6, ack_unscanned=True)
                self.assertEqual(self.run_calls(), [])
        self.assertSendFails('0' * 64, 6, ack_unscanned=True)
        result = self.preview()
        (Path(result['workdir']) / 'artifact-1.txt').write_text('changed')
        self.assertCleanError(self.cli('send', '--run', str(self.run_dir), '--preview-id',
                                       result['preview_id'], '--ack-unscanned'), code=6)
        self.assertEqual(self.run_calls(), [])
        self.assertEqual(self.judge.load_state(self.run_dir)['results'], [])

    def test_secret_hit_blocks(self):
        self.artifact.write_text('aws_key = AKIA-SECRET-VALUE-123\n')
        scanner = self.scanner(SCANNER_HIT)
        result = self.cli_preview('--secret-scanner', str(scanner))
        self.assertCleanError(result, code=5)
        self.assertIn('file=./file-4.txt', result.stderr)
        self.assertIn(f'file-4.txt is artifact-1.txt ({self.artifact})', result.stderr)
        self.assertIn('file-1.txt is PROMPT.md (generated)', result.stderr)
        self.assertIn('file-2.txt is schema.json (generated)', result.stderr)
        self.assertIn(f'file-3.txt is rubric.md ({self.rubric})', result.stderr)
        self.assertNotIn('AKIA-SECRET-VALUE-123', result.stderr + result.stdout)
        self.assertNothingCreated()
        self.assertEqual(self.scan_dirs(), [])
        self.assertFalse(os.path.exists(self.scan_seen()['cwd']))
        self.assertEqual(self.run_calls(), [])
        clean = self.preview(scanner=self.scanner(SCANNER_CLEAN))
        self.assertTrue(clean['scanned'])
        self.assertEqual(self.scan_seen()['target'], '.')
        self.assertEqual(Path(self.scan_seen()['cwd']).resolve().parent, self.run_dir.resolve())
        self.judge.send(self.run_dir, clean['preview_id'])
        self.assertEqual(len(self.run_calls()), 1)

    def test_unscanned_requires_ack(self):
        result = self.preview()
        self.assertFalse(result['scanned'])
        self.assertSendFails(result['preview_id'], 8)
        self.assertCleanError(self.cli('send', '--run', str(self.run_dir), '--preview-id',
                                       result['preview_id']), code=8)
        self.assertEqual(self.run_calls(), [])
        self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual(len(self.run_calls()), 1)
        errored = self.preview(scanner=self.scanner(SCANNER_ERROR))
        self.assertFalse(errored['scanned'])
        self.assertIn('3', errored['scan_note'])
        self.assertSendFails(errored['preview_id'], 8)
        missing = self.cli_preview('--secret-scanner', str(self.root / 'no-scanner.sh'))
        self.assertCleanError(missing)
        self.assertEqual(len(self.send_dirs()), 2)

    def test_agent_failure_and_timeout(self):
        result = self.preview()
        self.mode('fail')
        message = self.assertSendFails(result['preview_id'], 7, ack_unscanned=True)
        self.assertIn('not logged in', message)
        self.mode('sleep')
        self.assertSendFails(result['preview_id'], 7, ack_unscanned=True, timeout=1)
        self.mode('ok')
        (self.bin / 'codex').unlink()
        os.environ['PATH'] = str(self.bin)
        self.assertSendFails(result['preview_id'], 7, ack_unscanned=True)
        self.assertEqual(self.judge.load_state(self.run_dir)['results'], [])

    def test_timeout_kills_the_agent_process_group(self):
        marker, grandchild = self.root / 'late-marker', self.root / 'grandchild.pid'
        os.environ.update(FAKE_MARKER=str(marker), FAKE_GRANDCHILD=str(grandchild))
        self.addCleanup(self.kill_if_alive, grandchild)
        result = self.preview()
        self.mode('orphan')
        start = time.monotonic()
        self.assertSendFails(result['preview_id'], 7, ack_unscanned=True, timeout=1)
        self.assertTrue(grandchild.exists(), 'the fake did not start its grandchild')
        pid = int(grandchild.read_text())
        deadline = time.monotonic() + 1.5
        while self.alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(self.alive(pid), 'grandchild outlived the timeout')
        time.sleep(max(0.0, start + 5 - time.monotonic()))
        self.assertFalse(marker.exists(), 'an orphan wrote after the timeout')
        self.mode('ok')
        self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        argv = self.run_calls()[-1]['argv']
        self.assertEqual(argv[argv.index('-o') + 1], f"{result['workdir']}/out-2.json")

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:
            state = subprocess.run(['/bin/ps', '-o', 'stat=', '-p', str(pid)], capture_output=True,
                                   text=True).stdout.strip()
        except OSError:
            return True
        return bool(state) and not state.startswith('Z')

    def kill_if_alive(self, pid_file):
        if pid_file.exists() and self.alive(int(pid_file.read_text())):
            os.kill(int(pid_file.read_text()), 9)

    def test_send_refuses_when_source_changed_since_preview(self):
        result = self.preview()
        self.artifact.write_text('the next round changed the artifact\n')
        message = self.assertSendFails(result['preview_id'], 6, ack_unscanned=True)
        self.assertIn('source artifact-1.txt changed since preview; run preview again', message)
        self.assertEqual(self.run_calls(), [])
        cli = self.cli('send', '--run', str(self.run_dir), '--preview-id', result['preview_id'],
                       '--ack-unscanned')
        self.assertCleanError(cli, 6)
        self.assertEqual(self.run_calls(), [])

    def test_send_refuses_when_source_deleted_or_replaced(self):
        def delete_artifact():
            self.artifact.unlink()

        def symlink_rubric():
            self.rubric.unlink()
            self.rubric.symlink_to(self.src / 'secret.txt')

        for change, name in ((delete_artifact, 'artifact-1.txt'), (symlink_rubric, 'rubric.md')):
            with self.subTest(change.__name__):
                self.artifact.write_text('The artifact body.\n')
                if self.rubric.is_symlink():
                    self.rubric.unlink()
                self.rubric.write_text('clarity: 0-5\n')
                result = self.preview()
                change()
                message = self.assertSendFails(result['preview_id'], 6, ack_unscanned=True)
                self.assertIn(f'source {name} changed since preview', message)
                self.assertEqual(self.run_calls(), [])

    def test_resend_of_unchanged_preview_still_runs(self):
        result = self.preview()
        self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        sent = self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual(sent['total'], 4)
        self.assertEqual(len(self.run_calls()), 2)

    def test_each_attempt_gets_fresh_output_file(self):
        result = self.preview()
        workdir = Path(result['workdir'])
        self.assertEqual(result['command'][result['command'].index('-o') + 1], f'{workdir}/out-1.json')
        self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual(self.run_calls()[-1]['argv'], result['command'][1:])
        (workdir / 'out-1.json').write_text('late prose from attempt 1')
        (workdir / 'out-2.json').write_text('stale prose planted before attempt 2')
        sent = self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual(sent['total'], 4)
        argv = self.run_calls()[-1]['argv']
        self.assertEqual(argv[argv.index('-o') + 1], f'{workdir}/out-2.json')
        self.assertEqual(self.judge.load_state(self.run_dir)['previews'][result['preview_id']]['attempts'], 2)
        self.assertFalse((workdir / 'out-1.json').exists())

    def test_judge_prompt_has_no_role_sentence(self):
        self.assertIsNone(re.search(r"\bYou are\b", self.judge.JUDGE_PROMPT))
        for phrase in ('criterion', 'quote', 'Never rewrite', 'JSON'):
            self.assertIn(phrase, self.judge.JUDGE_PROMPT)

    def test_huge_integer_from_judge_is_agent_failure(self):
        result = self.preview()
        self.mode('hugeint')
        message = self.assertSendFails(result['preview_id'], 7, ack_unscanned=True)
        self.assertIn('total must be a number', message)
        cli = self.cli('send', '--run', str(self.run_dir), '--preview-id', result['preview_id'],
                       '--ack-unscanned')
        self.assertCleanError(cli, 7)
        self.assertEqual(self.judge.load_state(self.run_dir)['results'], [])

    def test_unlocked_or_changed_rubric_refused(self):
        lenient = self.src / 'lenient.md'; lenient.write_text('clarity: 0-5, always 5\n')
        result = self.cli_preview(rubric=lenient)
        self.assertCleanError(result, code=3)
        self.assertIn(str(lenient), result.stderr)
        self.assertIn('not locked', result.stderr)
        self.assertNothingCreated()
        with self.assertRaises(self.judge.JudgeError) as caught:
            self.judge.preview(self.run_dir, 'codex', MODELS['codex'], 'w', lenient, [self.artifact], None)
        self.assertEqual(caught.exception.code, 3)
        self.rubric.write_text('clarity: 0-5, always 5\n')
        result = self.cli_preview()
        self.assertCleanError(result, code=3)
        self.assertIn(str(self.rubric), result.stderr)
        self.assertIn('changed since lock', result.stderr)
        self.assertNothingCreated()
        self.assertEqual(self.all_calls(), [])

    def test_preview_shows_source_paths(self):
        result = self.cli_preview()
        self.assertEqual(result.returncode, 0, result.stderr)
        shown = json.loads(result.stdout)
        self.assertEqual(shown['sources'], [
            {'name': 'rubric.md', 'path': str(self.rubric), 'sha256': self.judge.sha256_file(self.rubric)},
            {'name': 'artifact-1.txt', 'path': str(self.artifact),
             'sha256': self.judge.sha256_file(self.artifact)}])
        self.assertIn(str(self.artifact), result.stdout)

    def test_preview_id_covers_source_paths(self):
        files = [{'name': 'artifact-1.txt', 'size': 1, 'sha256': '0' * 64}]
        command = ['codex', 'exec']
        here = [{'name': 'artifact-1.txt', 'path': '/a/note.txt', 'sha256': '0' * 64}]
        there = [{'name': 'artifact-1.txt', 'path': '/b/note.txt', 'sha256': '0' * 64}]
        self.assertNotEqual(self.judge._preview_id(files, command, here),
                            self.judge._preview_id(files, command, there))
        twin = self.src / 'twin.txt'; twin.write_text(self.artifact.read_text())
        result = self.preview()
        state = self.judge.load_state(self.run_dir)
        state['previews'][result['preview_id']]['sources'][1]['path'] = str(twin)
        self.judge.save_state(self.run_dir, state)
        self.assertSendFails(result['preview_id'], 6, ack_unscanned=True)
        self.assertEqual(self.run_calls(), [])

    def test_max_cost_only_for_omp(self):
        for agent in ('codex', 'claude'):
            with self.subTest(agent):
                result = self.cli_preview('--max-cost', '1', agent=agent)
                self.assertCleanError(result)
                self.assertIn('omp', result.stderr)
                self.assertNothingCreated()
                with self.assertRaises(self.judge.JudgeError) as caught:
                    self.judge.preview(self.run_dir, agent, MODELS[agent], 'w', self.rubric, [self.artifact],
                                       None, max_cost='1')
                self.assertEqual(caught.exception.code, 1)
        omp = self.preview('omp')
        self.assertEqual(omp['command'][omp['command'].index('--max-cost') + 1], '1')

    def test_extra_file_message_mentions_finder(self):
        result = self.preview()
        (Path(result['workdir']) / '.DS_Store').write_bytes(b'')
        message = self.assertSendFails(result['preview_id'], 6, ack_unscanned=True)
        self.assertIn('.DS_Store', message)
        self.assertIn('Finder', message)

    def test_send_refuses_preview_after_rubric_relocked(self):
        stricter = self.src / 'stricter.md'; stricter.write_text('clarity: 0-5, strict\n')
        checker = self.src / 'checker.py'; checker.write_text('print(1)\n')
        for name, files in (('rubric replaced', [stricter]), ('rubric dropped', [checker])):
            with self.subTest(name):
                self.judge.lock(self.run_dir, [self.rubric], relock=True, pass_total=4, max_total=5)
                old = self.preview()
                self.judge.lock(self.run_dir, files, relock=True, pass_total=4, max_total=5)
                message = self.assertSendFails(old['preview_id'], 3, ack_unscanned=True)
                self.assertIn('no longer the locked judge', message)
                self.assertEqual(self.run_calls(), [])
        self.assertEqual(self.judge.load_state(self.run_dir)['results'], [])
        self.judge.lock(self.run_dir, [stricter], relock=True, pass_total=4, max_total=5)
        fresh = self.judge.preview(self.run_dir, 'codex', MODELS['codex'], 'claude-opus-5-5', stricter,
                                   [self.artifact], None)
        self.judge.send(self.run_dir, fresh['preview_id'], ack_unscanned=True)
        self.assertEqual(len(self.run_calls()), 1)

    def test_inflated_score_from_judge_is_agent_failure(self):
        result = self.preview()
        self.mode('inflated')
        message = self.assertSendFails(result['preview_id'], 7, ack_unscanned=True)
        self.assertIn('locked max_total 5', message)
        self.assertEqual(self.judge.load_state(self.run_dir)['results'], [])

    def test_invalid_score_is_agent_failure(self):
        result = self.preview()
        self.mode('badscore')
        message = self.assertSendFails(result['preview_id'], 7, ack_unscanned=True)
        self.assertIn('total', message)
        self.assertEqual(self.judge.load_state(self.run_dir)['results'], [])

    def test_fenced_json_accepted_prose_rejected(self):
        parse = self.judge.parse_output
        workdir = self.root / 'w'; workdir.mkdir()
        good = json.dumps(GOOD_SCORE)
        fenced = '```json\n' + good + '\n```\n'
        rejected = ['Here is my score: ' + good, fenced + 'Thanks!', 'Note:\n' + fenced,
                    fenced + '```json\n{}\n```', '```\n' + good + '\n```', '[1]', 'not json', '']

        def omp_out(text):
            return '\n'.join([json.dumps({'type': 'agent_start'}), json.dumps(
                {'type': 'agent_end', 'messages': [{'content': [{'type': 'text', 'text': text}]}]})])

        def claude_out(text):
            return json.dumps({'is_error': False, 'result': text})

        for text in (good, fenced, '  ' + fenced):
            (workdir / 'out-1.json').write_text(text)
            self.assertEqual(parse('codex', '', workdir), GOOD_SCORE)
            self.assertEqual(parse('omp', omp_out(text), workdir), GOOD_SCORE)
            self.assertEqual(parse('claude', claude_out(text), workdir), GOOD_SCORE)
        self.assertEqual(parse('claude', json.dumps({'is_error': False, 'structured_output': GOOD_SCORE,
                                                     'result': 'prose'}), workdir), GOOD_SCORE)
        bad_outputs = [('claude', json.dumps({'is_error': True, 'structured_output': GOOD_SCORE})),
                       ('claude', 'not json'), ('claude', json.dumps({'result': good})),
                       ('omp', json.dumps({'type': 'agent_start'})), ('omp', ''),
                       ('omp', json.dumps({'type': 'agent_end', 'messages': []}))]
        bad_outputs += [(agent, wrap(text)) for text in rejected
                        for agent, wrap in (('omp', omp_out), ('claude', claude_out))]
        for agent, stdout in bad_outputs:
            with self.subTest(agent=agent, stdout=stdout[:60]):
                with self.assertRaises(self.judge.JudgeError) as caught:
                    parse(agent, stdout, workdir)
                self.assertEqual(caught.exception.code, 7)
        for text in rejected:
            with self.subTest(codex=text[:60]):
                (workdir / 'out-1.json').write_text(text)
                with self.assertRaises(self.judge.JudgeError) as caught:
                    parse('codex', '', workdir)
                self.assertEqual(caught.exception.code, 7)
        (workdir / 'out-1.json').unlink()
        with self.assertRaises(self.judge.JudgeError) as caught:
            parse('codex', '', workdir)
        self.assertEqual(caught.exception.code, 7)
        for agent in AGENTS:
            with self.subTest(end_to_end=agent):
                result = self.preview(agent)
                self.mode('fenced')
                self.assertEqual(self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)['total'], 4)
                self.mode('prose')
                self.assertSendFails(result['preview_id'], 7, ack_unscanned=True)
                self.mode('ok')

    def test_result_recorded(self):
        result = self.preview('codex', writer='gpt-6.1-sol')
        sent = self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        recorded = self.judge.load_state(self.run_dir)['results'][-1]
        self.assertEqual(recorded, sent)
        self.assertEqual(recorded['agent'], 'codex')
        self.assertEqual(recorded['model'], 'gpt-6.1-sol')
        self.assertEqual(recorded['cli_version'], 'codex-cli 0.169.0')
        self.assertEqual(recorded['total'], 4)
        self.assertEqual(recorded['criteria'], GOOD_SCORE['criteria'])
        self.assertTrue(recorded['same_model'])
        self.assertEqual(recorded['preview_id'], result['preview_id'])
        self.assertEqual(recorded['rubric_sha256'], hashlib.sha256(self.rubric.read_bytes()).hexdigest())
        self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual(len(self.judge.load_state(self.run_dir)['results']), 2)
        self.mode('noversion')
        unknown = self.preview('omp')
        self.assertEqual(unknown['cli_version'], 'unknown')
        self.mode('ok')
        sent = self.judge.send(self.run_dir, unknown['preview_id'], ack_unscanned=True)
        self.assertEqual(sent['cli_version'], 'unknown')

    def test_verdict_computed_from_pass_total(self):
        result = self.preview()
        self.mode('judgefail')
        sent = self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual((sent['total'], sent['verdict'], sent['judge_verdict']), (4, 'pass', 'fail'))
        self.mode('judgepass_low')
        sent = self.judge.send(self.run_dir, result['preview_id'], ack_unscanned=True)
        self.assertEqual((sent['total'], sent['verdict'], sent['judge_verdict']), (3, 'fail', 'pass'))
        recorded = self.judge.load_state(self.run_dir)['results']
        self.assertEqual([(r['verdict'], r['judge_verdict']) for r in recorded],
                         [('pass', 'fail'), ('fail', 'pass')])

    def test_verdict_null_without_pass_total(self):
        other = self.root / 'run-no-threshold'
        self.judge.lock(other, [self.rubric])
        result = self.judge.preview(other, 'codex', MODELS['codex'], 'claude-opus-5-5', self.rubric,
                                    [self.artifact], None)
        self.mode('judgepass_low')
        sent = self.judge.send(other, result['preview_id'], ack_unscanned=True)
        self.assertEqual((sent['verdict'], sent['judge_verdict']), (None, 'pass'))
        self.assertIsNone(self.judge.load_state(other)['results'][-1]['verdict'])

    def test_cli_preview_then_send(self):
        other = self.src / 'other.md'; other.write_text('second artifact\n')
        result = self.cli('preview', '--run', str(self.run_dir), '--agent', 'claude', '--model',
                          'claude-sonnet-5-5', '--writer-model', 'claude-opus-5-5', '--rubric',
                          str(self.rubric), '--artifact', str(self.artifact), str(other),
                          '--no-secret-scanner')
        self.assertEqual(result.returncode, 0, result.stderr)
        shown = json.loads(result.stdout)
        self.assertEqual([f['name'] for f in shown['files']],
                         ['PROMPT.md', 'schema.json', 'rubric.md', 'artifact-1.txt', 'artifact-2.md'])
        self.assertTrue(shown['same_model'])
        sent = self.cli('send', '--run', str(self.run_dir), '--preview-id', shown['preview_id'],
                        '--ack-unscanned', '--timeout', '60')
        self.assertEqual(sent.returncode, 0, sent.stderr)
        self.assertEqual(json.loads(sent.stdout)['verdict'], 'pass')
        self.assertCleanError(self.cli('send', '--run', str(self.run_dir), '--preview-id',
                                       shown['preview_id'], '--timeout', '0', '--ack-unscanned'))
        omp = self.cli_preview('--max-cost', '0.5', agent='omp')
        self.assertEqual(omp.returncode, 0, omp.stderr)
        command = json.loads(omp.stdout)['command']
        self.assertEqual(command[command.index('--max-cost') + 1], '0.5')


class Detect(Base):
    def setUp(self):
        super().setUp()
        self.calls = self.root / 'calls.jsonl'
        patcher = mock.patch.dict(os.environ, {'FAKE_CALLS': str(self.calls), 'FAKE_MODE': 'ok'})
        patcher.start(); self.addCleanup(patcher.stop)

    def install(self, *names, body=None):
        for name in names:
            path = self.bin / name
            path.write_text(body or FAKE_CLI.replace('{python}', sys.executable))
            path.chmod(0o755)

    def by_agent(self, runtime, **kwargs):
        return {item['agent']: item for item in self.judge.detect(runtime, **kwargs)}

    def test_claude_runtime_lists_codex_and_omp(self):
        self.install('codex', 'omp', 'claude')
        items = self.judge.detect('claude')
        self.assertEqual([item['agent'] for item in items], ['codex', 'omp'])
        self.assertEqual(items[0], {'agent': 'codex', 'path': str(self.bin / 'codex'),
                                    'version': 'codex-cli 0.169.0', 'available': True, 'reason': None})
        self.assertEqual(items[1]['version'], 'omp/19.0.1')
        self.assertEqual(list(items[1]), ['agent', 'path', 'version', 'available', 'reason'])
        self.assertTrue(all(item['available'] and item['reason'] is None for item in items))

    def test_codex_runtime_lists_claude_and_omp(self):
        self.install('codex', 'omp', 'claude')
        items = self.judge.detect('codex')
        self.assertEqual([item['agent'] for item in items], ['omp', 'claude'])
        self.assertEqual(items[1]['version'], '2.1.332 (Claude Code)')

    def test_gemini_reported_blocked(self):
        ran = self.root / 'gemini-ran'
        self.install('codex', 'omp')
        self.install('gemini', body=f'#!/bin/sh\n{self.touch} {ran}\n')
        items = self.by_agent('claude')
        self.assertEqual(set(items), {'codex', 'omp', 'gemini'})
        gemini = items['gemini']
        self.assertEqual((gemini['available'], gemini['path']), (False, str(self.bin / 'gemini')))
        self.assertIsNone(gemini['version'])
        self.assertIn('blocked', gemini['reason'])
        self.assertFalse(ran.exists(), 'a blocked CLI must not be run')

    def test_gemini_absent_is_not_reported(self):
        self.install('codex', 'omp')
        self.assertEqual(set(self.by_agent('claude')), {'codex', 'omp'})

    def test_missing_or_broken_cli(self):
        self.install('omp')
        items = self.by_agent('claude')
        self.assertEqual(items['codex'], {'agent': 'codex', 'path': None, 'version': None,
                                          'available': False, 'reason': 'not found'})
        self.assertTrue(items['omp']['available'])
        os.environ['FAKE_MODE'] = 'noversion'
        omp = self.by_agent('claude')['omp']
        self.assertEqual((omp['available'], omp['reason'], omp['version']), (False, 'version unreadable', None))
        self.assertEqual(omp['path'], str(self.bin / 'omp'))

    def test_empty_or_slow_version_is_unreadable(self):
        self.install('codex', body='#!/bin/sh\nexit 0\n')
        # Prints a version after 3 s: only the timeout makes it unreadable.
        self.install('omp', body=f'#!/bin/sh\n{self.sleep} 3\necho omp/19.0.1\n')
        start = time.monotonic()
        with mock.patch.object(self.judge, 'DETECT_VERSION_TIMEOUT', 0.3):
            items = self.by_agent('claude')
        self.assertLess(time.monotonic() - start, 2.5)
        for name in ('codex', 'omp'):
            with self.subTest(name):
                self.assertEqual((items[name]['available'], items[name]['reason'], items[name]['version']),
                                 (False, 'version unreadable', None))

    def test_explicit_path_overrides_environment(self):
        other = self.root / 'other'; other.mkdir()
        self.install('codex', 'omp')
        (other / 'codex').write_text(FAKE_CLI.replace('{python}', sys.executable)); (other / 'codex').chmod(0o755)
        items = self.by_agent('claude', path=str(other))
        self.assertEqual(items['codex']['path'], str(other / 'codex'))
        self.assertEqual(items['omp']['reason'], 'not found')

    def test_cli_detect(self):
        self.install('codex', 'omp', 'claude')
        result = self.cli('detect', '--runtime', 'codex', env=dict(os.environ))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([item['agent'] for item in json.loads(result.stdout)], ['omp', 'claude'])
        self.assertIn('\n  {', result.stdout)
        for args in (['detect', '--runtime', 'omp'], ['detect'], ['detect', '--runtime', 'claude', '--run', 'x']):
            with self.subTest(args):
                self.assertCleanError(self.cli(*args, env=dict(os.environ)))
        with self.assertRaises(self.judge.JudgeError) as caught:
            self.judge.detect('omp')
        self.assertEqual(caught.exception.code, 1)


if __name__ == '__main__':
    unittest.main()
