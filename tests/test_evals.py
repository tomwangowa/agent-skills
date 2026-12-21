"""Static checks for evals/: case layout, grader types and the runner's guards.

These tests never call `claude plugin eval`; a real run costs money.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / 'evals'
RUNNER = EVALS / 'run.sh'
GRADER_TYPES = {'regex', 'tool_used', 'tool_order', 'file_exists', 'llm', 'baseline'}


def frontmatter(path: Path) -> dict:
    text = path.read_text(encoding='utf-8')
    match = re.match(r'---\n(.*?)\n---\n', text, re.S)
    if not match:
        raise AssertionError(f'{path}: no frontmatter')
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(':')
        fields[key.strip()] = value.strip()
    return fields


def case_dirs():
    return sorted(p.parent for p in EVALS.glob('*/*/prompt.md'))


class EvalCaseLayoutTest(unittest.TestCase):
    def test_suites_have_cases(self):
        self.assertTrue(case_dirs(), 'no eval cases found')

    def test_each_case_has_prompt_and_graders(self):
        for case in case_dirs():
            with self.subTest(case=case.name):
                fields = frontmatter(case / 'prompt.md')
                self.assertIn('max_turns', fields)
                graders = sorted((case / 'graders').glob('*.md'))
                self.assertTrue(graders, 'no graders')
                scored = [g for g in graders if frontmatter(g)['type'] != 'tool_used'
                          or 'Skill' not in frontmatter(g).get('tool', '')]
                self.assertTrue(scored, 'only skill-trigger graders, which ablation does not score')

    def test_grader_types_and_patterns(self):
        for grader in EVALS.glob('*/*/graders/*.md'):
            with self.subTest(grader=str(grader.relative_to(EVALS))):
                fields = frontmatter(grader)
                self.assertIn(fields['type'], GRADER_TYPES)
                pattern = fields.get('pattern') or fields.get('input_match')
                if pattern:
                    # Graders run JavaScript regexes; inline flags such as (?s) are rejected there.
                    self.assertFalse(re.search(r'\(\?[a-z]', pattern.strip("'")), 'inline regex flag')
                    re.compile(pattern.strip("'"))

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_patterns_compile_as_javascript(self):
        # The eval tool evaluates these patterns with JavaScript's RegExp.
        patterns = []
        for grader in sorted(EVALS.glob('*/*/graders/*.md')):
            fields = frontmatter(grader)
            raw = fields.get('pattern') or fields.get('input_match')
            if raw:
                patterns.append(raw[1:-1].replace("''", "'") if raw.startswith("'") else raw)
        script = 'for (const p of JSON.parse(process.argv[1])) new RegExp(p);'
        subprocess.run(['node', '-e', script, json.dumps(patterns)], check=True,
                       capture_output=True, text=True)

    def test_scaffold_is_declared_and_executable(self):
        for case in case_dirs():
            scaffold = case / 'scaffold.sh'
            case_yaml = case / 'case.yaml'
            with self.subTest(case=case.name):
                self.assertEqual(scaffold.exists(), case_yaml.exists())
                if scaffold.exists():
                    self.assertIn('scaffold_script: scaffold.sh', case_yaml.read_text(encoding='utf-8'))
                    self.assertTrue(os.access(scaffold, os.X_OK))

    def test_scaffolds_build_a_project(self):
        for scaffold in EVALS.glob('*/*/scaffold.sh'):
            with self.subTest(case=scaffold.parent.name), tempfile.TemporaryDirectory() as tmp:
                env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
                subprocess.run(['bash', str(scaffold)], cwd=tmp, check=True, env=env,
                               capture_output=True)
                self.assertTrue((Path(tmp) / 'calc' / 'ops.py').exists())
                log = subprocess.run(['git', 'log', '--oneline'], cwd=tmp, env=env,
                                     capture_output=True, text=True, check=True)
                self.assertEqual(len(log.stdout.splitlines()), 1)


REFUSED = 64
STUB_EXIT = 97
PLUGIN = 'plugins/claude/quality-gates'


class RunnerGuardTest(unittest.TestCase):
    def setUp(self):
        # A stub `claude` first on PATH: if a guard ever breaks, the test fails
        # instead of starting a billed eval run. The stub lists the cases that
        # run.sh copied next to the plugin, so the happy path can be checked.
        self.bin = tempfile.TemporaryDirectory()
        self.addCleanup(self.bin.cleanup)
        stub = Path(self.bin.name) / 'claude'
        stub.write_text('#!/bin/sh\n'
                        'echo "stub claude called: $*" >&2\n'
                        'if [ "$1" = plugin ]; then ls "$3/evals" >&2; fi\n'
                        f'exit {STUB_EXIT}\n')
        stub.chmod(0o755)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = f'{self.tmp.name}/out'

    def run_runner(self, *args):
        env = {**os.environ, 'PATH': f'{self.bin.name}{os.pathsep}{os.environ["PATH"]}'}
        return subprocess.run(['bash', str(RUNNER), *args], cwd=ROOT, env=env,
                              capture_output=True, text=True)

    def assert_refused(self, result, message):
        self.assertEqual(result.returncode, REFUSED, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertNotIn('stub claude called', result.stderr)
        self.assertFalse(Path(self.out).exists())

    def test_usage_without_arguments(self):
        result = self.run_runner()
        self.assertEqual(result.returncode, REFUSED)
        self.assertIn('Usage', result.stderr)

    def test_unknown_suite(self):
        result = self.run_runner('no-such-suite', PLUGIN, self.out, '--max-cost-usd', '0', '--no-publish')
        self.assert_refused(result, 'no suite')

    def test_not_a_plugin(self):
        result = self.run_runner('quality-gates', self.tmp.name, self.out, '--max-cost-usd', '0', '--no-publish')
        self.assert_refused(result, 'not a plugin')

    def test_refuses_existing_output(self):
        result = self.run_runner('quality-gates', PLUGIN, self.tmp.name, '--max-cost-usd', '0', '--no-publish')
        self.assertEqual(result.returncode, REFUSED)
        self.assertIn('already exists', result.stderr)
        self.assertNotIn('stub claude called', result.stderr)

    def test_requires_cost_ceiling(self):
        for args in ([], ['--max-cost-usd'], ['--max-cost-usd='], ['--max-cost-usd', '--runs', '3'],
                     ['--max-cost-usd', 'abc'], ['--tag', 'x --max-cost-usd 5']):
            with self.subTest(args=args):
                result = self.run_runner('quality-gates', PLUGIN, self.out, '--no-publish', *args)
                self.assert_refused(result, '--max-cost-usd')

    def test_requires_publish_choice(self):
        result = self.run_runner('quality-gates', PLUGIN, self.out, '--max-cost-usd', '1')
        self.assert_refused(result, '--no-publish')

    def test_valid_arguments_reach_the_eval(self):
        for ceiling in (['--max-cost-usd', '0'], ['--max-cost-usd=1.5']):
            with self.subTest(ceiling=ceiling):
                out = f'{self.tmp.name}/run-{len(ceiling)}'
                result = self.run_runner('quality-gates', PLUGIN, out, '--no-publish', *ceiling)
                self.assertEqual(result.returncode, STUB_EXIT, result.stderr)
                self.assertIn('stub claude called: plugin eval', result.stderr)
                self.assertIn('review-clean-change', result.stderr)
                conditions = Path(out, 'conditions.txt').read_text()
                self.assertIn('plugin_commit:', conditions)
                self.assertIn('plugin_version:', conditions)


if __name__ == '__main__':
    unittest.main()
