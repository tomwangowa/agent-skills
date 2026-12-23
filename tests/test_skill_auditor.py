"""skill-auditor audit_skill.sh: score ceilings, context-cost checks and removed requirements."""
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / 'skill-auditor/scripts/audit_skill.sh'

BODY = """
# Demo

## Workflow

1. Read the input file.
2. Write the summary to the output file.
3. Report the output path.
"""


def frontmatter(name, description, extra=''):
    return f"---\nname: {name}\ndescription: {description}\n{extra}---\n"


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make_skill(self, text, name='demo-skill', script=None, readme=False):
        skill = self.root / name
        skill.mkdir()
        (skill / 'SKILL.md').write_text(text, encoding='utf-8')
        if script is not None:
            (skill / 'scripts').mkdir()
            path = skill / 'scripts/run.sh'
            path.write_text(script, encoding='utf-8')
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        if readme:
            (skill / 'README.md').write_text('# Demo\n', encoding='utf-8')
        return skill

    def audit(self, skill):
        report = self.root / f'{skill.name}-report.md'
        env = dict(os.environ, HOME=str(self.root))
        result = subprocess.run(['bash', str(AUDIT), str(skill), '--output', str(report)],
                                capture_output=True, text=True, env=env, timeout=60)
        summary = dict(re.findall(r'^\s+(Score|Critical|Important|Suggestions|Readiness): (.+?)\s*$',
                                  result.stdout, re.M))
        return result.returncode, summary, report.read_text(encoding='utf-8')

    def pure(self, description='Use when the demo input needs a summary.', body=BODY, extra=''):
        return self.make_skill(frontmatter('demo-skill', description, extra) + body)

    def test_clean_pure_instruction_skill_scores_100_without_examples_or_security(self):
        code, summary, report = self.audit(self.pure())
        self.assertEqual((code, summary['Score'], summary['Readiness']), (0, '100/100', 'Ready'))
        self.assertEqual(summary['Suggestions'], '0')
        self.assertNotIn('example', report.lower().split('## 6. documentation')[1])

    def test_clean_script_skill_scores_100_and_counts_script_quality(self):
        skill = self.make_skill(frontmatter('demo-skill', 'Use when the demo input needs a summary.')
                                + BODY + '\n## Getting started\n\nRun `scripts/run.sh <file>`.\n',
                                script='#!/usr/bin/env bash\nset -euo pipefail\necho ok\n', readme=True)
        code, summary, report = self.audit(skill)
        self.assertEqual((code, summary['Score'], summary['Readiness']), (0, '100/100', 'Ready'))
        # Missing Security / Error Handling sections are suggestions, not issues.
        self.assertEqual(summary['Suggestions'], '2')
        self.assertIn('No **Security** section', report)

    def test_script_problems_reach_the_parent_shell(self):
        skill = self.make_skill(frontmatter('demo-skill', 'Use when the demo input needs a summary.') + BODY,
                                script='echo no shebang\n', readme=True)
        code, summary, _ = self.audit(skill)
        self.assertEqual(code, 0)
        self.assertEqual(summary['Important'], '2')  # shebang + set -e
        self.assertEqual(summary['Readiness'], 'Conditional')

    def test_output_without_a_value_fails_before_auditing(self):
        skill = self.pure()
        env = dict(os.environ, HOME=str(self.root))
        for flag in ('-o', '--output'):
            with self.subTest(flag=flag):
                result = subprocess.run(['bash', str(AUDIT), str(skill), flag],
                                        capture_output=True, text=True, env=env, timeout=60)
                # bash 3.2 exited 0 here; newer bash exits 1 by itself, so check the message too.
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f'{flag} requires a file path', result.stdout)
                self.assertNotIn('Report saved to:', result.stdout)

    def test_listing_text_over_500_characters_is_important(self):
        skill = self.pure(description='Use when ' + 'x' * 300 + '.', extra='when_to_use: ' + 'y' * 200 + '\n')
        _, summary, report = self.audit(skill)
        self.assertEqual((summary['Important'], summary['Readiness']), ('1', 'Conditional'))
        self.assertIn('description + when_to_use is 511 characters', report)

    def test_multibyte_description_counts_characters_not_bytes(self):
        skill = self.pure(description='Use when 摘要' + '摘' * 400)
        _, summary, report = self.audit(skill)
        self.assertEqual(summary['Readiness'], 'Ready')
        self.assertIn('Listing text is 411 characters', report)

    def test_block_scalar_description_is_joined(self):
        skill = self.pure(description='>\n  Use when the demo\n  input needs a summary.')
        _, _, report = self.audit(skill)
        self.assertIn('Listing text is 40 characters', report)

    def test_description_over_1024_characters_is_critical(self):
        code, summary, _ = self.audit(self.pure(description='Use when ' + 'x' * 1020))
        self.assertEqual((code, summary['Critical'], summary['Readiness']), (1, '1', 'Not ready'))

    def test_body_over_500_lines_is_important(self):
        filler = ''.join(f'- Step {i} writes line {i} of the output.\n' for i in range(495))
        _, summary, report = self.audit(self.pure(body=BODY + filler))
        self.assertEqual(summary['Important'], '1')
        self.assertIn('SKILL.md body is 503 lines (limit 500)', report)

    def test_body_over_200_lines_without_references_is_a_suggestion(self):
        filler = ''.join(f'- Step {i} writes line {i} of the output.\n' for i in range(220))
        _, summary, report = self.audit(self.pure(body=BODY + filler))
        self.assertEqual((summary['Important'], summary['Suggestions'], summary['Readiness']),
                         ('0', '1', 'Ready'))
        self.assertIn('no `references/` directory', report)

    def test_repeated_block_and_heading_are_suggestions(self):
        block = ('The reviewer reads the full diff first.\n'
                 'The reviewer lists every assumption it made.\n'
                 'The reviewer reports findings by severity.\n'
                 'The reviewer ends with the list of open risks.\n')  # 4 lines: one report, not two
        body = BODY + '\n## Output\n\n' + block + '\nA different paragraph sits here.\n\n## Output\n\n' + block
        _, summary, report = self.audit(self.pure(body=body))
        self.assertEqual((summary['Suggestions'], summary['Readiness']), ('1', 'Ready'))
        self.assertIn('heading "## Output" at lines', report)
        self.assertEqual(len(re.findall(r'block at line \d+ repeats line \d+', report)), 1)

    def test_emphatic_words_count_outside_code_blocks_only(self):
        inside = '```\n' + 'MUST NEVER ALWAYS\n' * 5 + '```\n'
        _, summary, report = self.audit(self.pure(body=BODY + inside + 'MUST NEVER ALWAYS CRITICAL\n' * 2))
        self.assertEqual(summary['Suggestions'], '0')
        self.assertIn('Emphatic words outside code blocks: 8', report)
        _, summary, report = self.audit(self.make_skill(
            frontmatter('loud-skill', 'Use when the demo input needs a summary.')
            + BODY + 'MUST NEVER ALWAYS CRITICAL ABSOLUTELY\n' * 2, name='loud-skill'))
        self.assertEqual(summary['Suggestions'], '1')
        self.assertIn('10 emphatic words', report)

    def test_tilde_fences_and_inline_code_are_not_emphasis(self):
        body = BODY + '~~~\n' + 'MUST NEVER ALWAYS\n' * 5 + '~~~\n' + 'Quote `MUST` and `NEVER` from RFC 2119.\n' * 5
        _, _, report = self.audit(self.pure(body=body))
        self.assertIn('Emphatic words outside code blocks: 0', report)

    def test_many_repeats_do_not_abort_and_listing_is_capped(self):
        code, summary, report = self.audit(self.pure(body=BODY + '## Example\n\nText.\n\n' * 3000))
        self.assertEqual(code, 0)
        self.assertEqual(summary['Readiness'], 'Conditional')  # body over 500 lines
        self.assertEqual(len(re.findall(r'heading "## Example" at lines', report)), 5)

    def test_character_count_does_not_need_a_utf8_locale(self):
        skill = self.pure(description='Use when 摘要' + '摘' * 400)
        report = self.root / 'locale-report.md'
        env = dict(os.environ, HOME=str(self.root), LC_ALL='xx_BOGUS.UTF-8', LANG='xx_BOGUS.UTF-8')
        subprocess.run(['bash', str(AUDIT), str(skill), '--output', str(report)],
                       capture_output=True, text=True, env=env, timeout=60, check=True)
        self.assertIn('Listing text is 411 characters', report.read_text(encoding='utf-8'))

    def test_multiline_quoted_and_indented_block_scalars(self):
        _, _, report = self.audit(self.pure(description='"Use when the demo\n  input needs a summary."'))
        self.assertIn('Listing text is 40 characters', report)
        other = self.make_skill(frontmatter('block-skill', '|2\n  Use when the demo\n  input needs a summary.'),
                                name='block-skill')
        _, _, report = self.audit(other)
        self.assertIn('Listing text is 40 characters', report)

    def test_missing_frontmatter_still_writes_a_not_ready_report(self):
        skill = self.make_skill('\n' + frontmatter('demo-skill', 'Use when ' + 'x' * 1100) + BODY)
        code, summary, report = self.audit(skill)
        self.assertEqual((code, summary['Critical'], summary['Readiness']), (1, '1', 'Not ready'))
        self.assertIn('No YAML frontmatter on line 1', report)
        self.assertIn('Remaining checks skipped', report)

    def test_crlf_skill_is_reported_not_aborted(self):
        text = (frontmatter('demo-skill', 'Use when the demo input needs a summary.') + BODY).replace('\n', '\r\n')
        code, summary, report = self.audit(self.make_skill(text))
        self.assertEqual((code, summary['Readiness']), (1, 'Not ready'))
        self.assertIn('CRLF line endings', report)

    def test_script_bearing_skill_without_shell_scripts_can_score_100(self):
        skill = self.make_skill(frontmatter('demo-skill', 'Use when the demo input needs a summary.')
                                + BODY + '\n## Getting started\n\nRun `scripts/run.sh <file>`.\n', readme=True)
        (skill / 'scripts').mkdir()
        (skill / 'scripts/run.py').write_text('print("ok")\n', encoding='utf-8')
        _, summary, report = self.audit(skill)
        self.assertEqual((summary['Score'], summary['Readiness']), ('100/100', 'Ready'))
        self.assertIn('Script Quality not scored', report)

    def test_scripts_dir_without_visible_files_stays_pure_and_capped_at_100(self):
        for name, files in (('empty-skill', []), ('keep-skill', ['.gitkeep']), ('hidden-skill', ['.x.sh'])):
            skill = self.make_skill(frontmatter(name, 'Use when the demo input needs a summary.') + BODY, name=name)
            (skill / 'scripts').mkdir()
            for f in files:
                (skill / 'scripts' / f).write_text('echo hidden\n', encoding='utf-8')
            _, summary, report = self.audit(skill)
            self.assertEqual((name, summary['Score'], summary['Readiness']), (name, '100/100', 'Ready'))
            self.assertIn('`pure-instruction`', report)

    def test_description_voice_handles_block_indicators(self):
        for i, marker in enumerate(('>-', '|-', '|2')):
            name = f'voice-skill-{i}'
            skill = self.make_skill(frontmatter(name, f'{marker}\n  Use when the demo\n  input needs a summary.')
                                    + BODY, name=name)
            _, summary, report = self.audit(skill)
            self.assertEqual((marker, summary['Readiness']), (marker, 'Ready'))
            self.assertIn('correct third-person voice', report)

    def test_frontmatter_example_in_body_is_not_read_as_frontmatter(self):
        body = BODY + '\nExample:\n\n---\nname: other-skill\ndescription: Something else.\n---\n'
        code, summary, report = self.audit(self.pure(body=body))
        self.assertEqual((code, summary['Critical'], summary['Readiness']), (0, '0', 'Ready'))
        self.assertIn('valid ("demo-skill")', report)

    def test_unclosed_frontmatter_is_critical(self):
        skill = self.make_skill('---\nname: demo-skill\ndescription: Use when the demo input needs a summary.\n' + BODY)
        code, summary, report = self.audit(skill)
        self.assertEqual((code, summary['Readiness']), (1, 'Not ready'))
        self.assertIn('Frontmatter is not closed', report)

    def test_fence_closes_only_on_its_own_marker(self):
        body = BODY + '```markdown\n~~~\n' + 'MUST NEVER ALWAYS\n' * 4 + '~~~\n```\n'
        _, _, report = self.audit(self.pure(body=body))
        self.assertIn('Emphatic words outside code blocks: 0', report)

    def test_large_ambiguous_match_output_does_not_abort(self):
        body = BODY + ''.join(f'- Line {i} is a good line with padding text here.\n' for i in range(3000))
        code, summary, report = self.audit(self.pure(body=body))
        self.assertEqual(code, 0)
        self.assertIn('Ambiguous terms detected', report)
        self.assertEqual(summary['Readiness'], 'Conditional')

    def test_long_ambiguous_lines_do_not_abort(self):
        body = BODY + ''.join(f'- Line {i} is good {"x" * 40000}\n' for i in range(5))
        code, _, report = self.audit(self.pure(body=body))
        self.assertEqual(code, 0)
        self.assertIn('Ambiguous terms detected', report)

    def test_invalid_utf8_byte_does_not_abort(self):
        skill = self.root / 'demo-skill'
        skill.mkdir()
        text = frontmatter('demo-skill', 'Use when the demo input needs a summary.') + BODY + 'MUST caf\xe9 word\n'
        (skill / 'SKILL.md').write_bytes(text.encode('latin-1'))
        env = dict(os.environ, HOME=str(self.root), LC_ALL='en_US.UTF-8')
        report = self.root / 'utf8-report.md'
        result = subprocess.run(['bash', str(AUDIT), str(skill), '--output', str(report)],
                                capture_output=True, env=env, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'Emphatic words outside code blocks: 1', report.read_bytes())

    def test_hidden_subdirectory_in_scripts_does_not_count(self):
        skill = self.make_skill(frontmatter('demo-skill', 'Use when the demo input needs a summary.') + BODY)
        (skill / 'scripts/.cache').mkdir(parents=True)
        (skill / 'scripts/.cache/blob').write_text('x\n', encoding='utf-8')
        _, summary, report = self.audit(skill)
        self.assertIn('`pure-instruction`', report)
        self.assertEqual(summary['Score'], '100/100')

    def test_block_indicator_with_trailing_comment(self):
        skill = self.pure(description='>- # trigger text\n  Use when the demo\n  input needs a summary.')
        _, summary, report = self.audit(skill)
        self.assertEqual(summary['Readiness'], 'Ready')
        self.assertIn('Listing text is 40 characters', report)

    def test_longer_fence_is_not_closed_by_shorter_one(self):
        body = BODY + '````md\n```\n' + 'MUST NEVER ALWAYS\n' * 4 + '```\n````\n'
        _, _, report = self.audit(self.pure(body=body))
        self.assertIn('Emphatic words outside code blocks: 0', report)


if __name__ == '__main__':
    unittest.main()
