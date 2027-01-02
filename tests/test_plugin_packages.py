"""Approved package membership and fail-closed resource selection."""
import copy
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.plugin_packaging.catalog import load_packages, validate_packages, surface_skills
from scripts.plugin_packaging.resources import collect_resources

ROOT = Path(__file__).resolve().parents[1]
APPROVED = {
    'quality-gates': 'code-review-claude code-review-codex completion-gate codebase-audit pr-review-assistant secure-ai-development-gate review-convergence-gate team-task goal-preflight',
    'technical-decisions': 'brainstorming assumption-extractor critical-research deep-reading micro-poc-validator narrative-auditor raise-the-bar research-cross-validator research-synthesis tech-feasibility tech-research-pipeline role-orchestrator role-pm role-rd spec-gap-finder technical-proposal-review ui-design-analyzer',
    'repo-workflow': 'code-story-teller repo-sync handoff session-start task-bootstrap understand-file understand-function understand-repo git-status-tui',
    'content-tools': 'presentation-planner interactive-presentation-generator sepia md-translate pptx-to-md newsletter-digest qa-to-notes arxiv-digest',
    'work-journal': 'activity-logger work-log-analyzer report-generator lesson',
    'session-preferences': 'session-preferences control-return',
    'skill-toolbox': 'skill-auditor skill-router skill-sync claude-workflow-designer',
}
APPROVED_VERSIONS = {
    'quality-gates': '0.5.1',
    'technical-decisions': '0.2.9',
    'repo-workflow': '0.4.0',
    'content-tools': '0.2.2',
    'work-journal': '0.3.2',
    'session-preferences': '0.1.9',
    'skill-toolbox': '0.1.10',
}


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.packages = load_packages(ROOT)
        self.catalog = json.loads((ROOT / 'skills-catalog.json').read_text())['skills']

    def test_exact_approved_membership(self):
        self.assertEqual({p['name']: p['skills'] for p in self.packages},
                         {name: skills.split() for name, skills in APPROVED.items()})
        members = [s for p in self.packages for s in p['skills']]
        self.assertEqual((len(members), len(set(members))), (53, 53))
        self.assertEqual(validate_packages(self.packages, self.catalog), [])
        self.assertEqual({p['name']: p['version'] for p in self.packages}, APPROVED_VERSIONS)
        lifecycles = {s['id']: s['lifecycle'] for s in self.catalog}
        self.assertEqual(lifecycles['code-review-codex'], 'personal')
        self.assertEqual(lifecycles['work-log-analyzer'], 'personal')
        self.assertEqual(lifecycles['session-preferences'], 'experimental')
        self.assertEqual(lifecycles['control-return'], 'experimental')

    def test_packaged_skills_use_portable_script_paths(self):
        # Plugin installs live in a versioned cache, not under ~/.claude/skills.
        pattern = re.compile(r'~/\.claude/skills/[a-z0-9-]+/(scripts|templates|references)/')
        texts = {s: (ROOT / s / 'SKILL.md').read_text(encoding='utf-8')
                 for p in self.packages for s in p['skills']}
        offenders = [s for s, text in texts.items()
                     if pattern.search(text)
                     or s in {'newsletter-digest', 'report-generator'} and '~/.claude/skills/' in text]
        self.assertEqual(offenders, [])

    def test_cross_package_dependency_must_be_offered(self):
        packages = copy.deepcopy(self.packages)
        journal = next(p for p in packages if p['name'] == 'work-journal')
        journal['skills'].remove('report-generator')
        self.assertTrue(any('absent from work-journal' in e
                            for e in validate_packages(packages, self.catalog)))

    def test_optional_report_and_writing_integrations_are_declared(self):
        expected = {
            'repo-workflow': {'content-tools': {'sepia'}},
            'work-journal': {
                'content-tools': {'interactive-presentation-generator'},
                'repo-workflow': {'code-story-teller'},
                'document-skills': {'docx'},
            },
            'content-tools': {'technical-decisions': {'narrative-auditor'}},
        }
        by_name = {p['name']: p for p in self.packages}
        for name, providers in expected.items():
            for provider, skills in providers.items():
                with self.subTest(package=name, provider=provider):
                    declared = {skill for dep in by_name[name]['dependencies']
                                if dep['provider'] == provider and dep['kind'] == 'optional'
                                for skill in dep['skills']}
                    self.assertTrue(skills <= declared, f'{name} is missing optional {provider}: {skills - declared}')

    def test_new_integrations_reject_missing_provider_skills(self):
        for consumer, provider, skill in [
            ('repo-workflow', 'content-tools', 'sepia'),
            ('work-journal', 'content-tools', 'interactive-presentation-generator'),
            ('work-journal', 'repo-workflow', 'code-story-teller'),
            ('content-tools', 'technical-decisions', 'narrative-auditor'),
        ]:
            with self.subTest(consumer=consumer, provider=provider):
                packages = copy.deepcopy(self.packages)
                next(p for p in packages if p['name'] == provider)['skills'].remove(skill)
                self.assertIn(f'{consumer}: dependency skill is absent from {provider}',
                              validate_packages(packages, self.catalog))

    def test_unknown_duplicate_retired_and_bad_dependencies_rejected(self):
        for field, value in [('skills', ['missing-skill']), ('skills', ['code-review-gemini']),
                             ('version', 'latest'), ('platforms', ['desktop']),
                             ('dependencies', [{'kind': 'mandatory', 'provider': 'superpowers',
                                                'skills': [], 'condition': '', 'tested_versions': []}]),
                             ('dependencies', [{'kind': 'optional', 'provider': 'quality-gates',
                                                'skills': ['code-review-gemini'], 'condition': '', 'tested_versions': []}])]:
            with self.subTest(field=field, value=value):
                packages = copy.deepcopy(self.packages)
                packages[0][field] = value
                self.assertTrue(validate_packages(packages, self.catalog))
        packages = copy.deepcopy(self.packages)
        packages[1]['skills'].append(packages[0]['skills'][0])
        self.assertTrue(validate_packages(packages, self.catalog))

    def test_display_names_require_towa_prefix_and_uniqueness(self):
        for value in ['Quality Gates', 'Towa: ', 'Towa: Quality Gates ', None]:
            packages = copy.deepcopy(self.packages)
            packages[0]['display_name'] = value
            with self.subTest(value=value):
                errors = validate_packages(packages, self.catalog)
                self.assertIn('quality-gates: display_name must start with "Towa: "', errors)
        packages = copy.deepcopy(self.packages)
        packages[1]['display_name'] = packages[0]['display_name']
        self.assertIn('Package display names must be unique', validate_packages(packages, self.catalog))

    def test_dependency_contract_not_just_any_nonempty_object(self):
        for dep in [None, {'kind': 'conditional', 'provider': 'superpowers', 'skills': ['writing-plans'],
                           'condition': '', 'tested_versions': []},
                    {'kind': 'required', 'provider': '', 'skills': ['writing-plans'],
                     'condition': '', 'tested_versions': []},
                    {'kind': 'optional', 'provider': 'superpowers', 'skills': ['writing-plans'],
                     'condition': 'Only when selected', 'tested_versions': '7.0.0'}]:
            packages = copy.deepcopy(self.packages)
            packages[0]['dependencies'] = [dep]
            self.assertTrue(validate_packages(packages, self.catalog))

    def test_malformed_dependency_types_report_errors_instead_of_crashing(self):
        for field, value in [('kind', []), ('provider', {}), ('condition', []),
                             ('skills', {}), ('tested_versions', None)]:
            packages = copy.deepcopy(self.packages)
            packages[0]['dependencies'] = [{'kind': 'optional', 'provider': 'superpowers',
                                            'skills': ['writing-plans'], 'condition': '', 'tested_versions': []}]
            packages[0]['dependencies'][0][field] = value
            with self.subTest(field=field):
                self.assertTrue(validate_packages(packages, self.catalog))

    def test_surface_selection_preserves_source_and_manual_intent(self):
        quality = self.packages[0]
        self.assertNotIn('code-review-claude', surface_skills(quality, 'codex'))
        self.assertNotIn('code-review-codex', surface_skills(quality, 'claude'))
        self.assertNotIn('team-task', surface_skills(quality, 'codex'))
        self.assertIn('team-task', surface_skills(quality, 'claude'))
        self.assertNotIn('goal-preflight', surface_skills(quality, 'codex'))
        self.assertIn('goal-preflight', surface_skills(quality, 'claude'))
        workflow = next(p for p in self.packages if p['name'] == 'repo-workflow')
        for platform in ('claude', 'codex'):
            self.assertIn('git-status-tui', surface_skills(workflow, platform))
        toolbox = next(p for p in self.packages if p['name'] == 'skill-toolbox')
        self.assertNotIn('claude-workflow-designer', surface_skills(toolbox, 'codex'))
        self.assertIn('claude-workflow-designer', surface_skills(toolbox, 'claude'))
        with self.assertRaises(ValueError):
            surface_skills(toolbox, 'desktop')

    def test_skills_with_scripts_ship_every_file_they_load(self):
        # A file missing from the whitelist would only fail on a colleague's machine.
        for skill, package in (('team-task', 'quality-gates'), ('goal-preflight', 'quality-gates'),
                               ('git-status-tui', 'repo-workflow')):
            with self.subTest(skill):
                tracked = subprocess.run(['git', 'ls-files', skill], cwd=ROOT, check=True,
                                         capture_output=True, text=True).stdout.split()
                needed = {name for name in tracked
                          if not name.endswith(('SKILL.md', 'openai.yaml')) and '/test-' not in name}
                self.assertTrue(needed)
                shipped = next(p for p in self.packages if p['name'] == package)['runtime_resources']
                self.assertLessEqual(needed, set(shipped))

    def test_real_resources_are_explicit_and_have_no_development_data(self):
        for package in self.packages:
            paths = collect_resources(ROOT, package)
            self.assertIn(ROOT / package['skills'][0] / 'SKILL.md', paths)
            self.assertEqual(len(paths), len(set(paths)))
            self.assertFalse(any('node_modules' in p.parts or 'tests' in p.parts or '__pycache__' in p.parts for p in paths))
        journal = next(p for p in self.packages if p['name'] == 'work-journal')
        self.assertIn('skills-query-server/package-lock.json', journal['runtime_resources'])

    def test_missing_private_escape_and_symlink_resources_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / 'repo'; root.mkdir()
            (root / 'safe').mkdir(); (root / 'safe/SKILL.md').write_text('Retired code-review-gemini is not routed.')
            package = {'skills': ['safe'], 'runtime_resources': []}
            self.assertEqual(collect_resources(root, package), [root / 'safe/SKILL.md'])
            outside = Path(tmp) / 'secret'; outside.write_text('private')
            (root / 'safe/outside.md').symlink_to(outside)
            (root / 'safe/local.md').symlink_to(root / 'safe/SKILL.md')
            for path in ['missing.py', 'safe/outside.md', 'safe/local.md', '../secret',
                         str(outside), 'config.json', '.env', 'safe/tests/test.py',
                         'safe/config.json', 'safe/work-journal.json', 'safe/.base-hashes.json']:
                with self.subTest(path=path), self.assertRaises(ValueError):
                    collect_resources(root, dict(package, runtime_resources=[path]))
            with self.assertRaises(ValueError):
                collect_resources(root, dict(package, runtime_resources=['safe']))

    def test_plugin_sync_does_not_treat_installed_package_as_standalone_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); scripts = root / 'skills/skill-sync/scripts'; scripts.mkdir(parents=True)
            (root / '.codex-plugin').mkdir()
            (root / '.codex-plugin/plugin.json').write_text('{}')
            script = scripts / 'sync.sh'
            script.write_bytes((ROOT / 'skill-sync/scripts/sync.sh').read_bytes())
            result = subprocess.run(['bash', str(script), '--dry-run'], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('--source', result.stderr)
            self.assertFalse((root / 'skills/.skill-sync-targets').exists())

    def test_plugin_sync_can_preview_explicit_standalone_source_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); scripts = root / 'plugin/skills/skill-sync/scripts'; scripts.mkdir(parents=True)
            (root / 'plugin/.claude-plugin').mkdir()
            (root / 'plugin/.claude-plugin/plugin.json').write_text('{}')
            script = scripts / 'sync.sh'
            script.write_bytes((ROOT / 'skill-sync/scripts/sync.sh').read_bytes())
            source = root / 'standalone'; (source / 'example').mkdir(parents=True)
            (source / 'example/SKILL.md').write_text('Example')
            target = root / 'missing-target'
            (source / '.skill-sync-targets').write_text(str(target) + '\n')
            before = {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}
            result = subprocess.run(['bash', str(script), '--source', str(source), '--dry-run'],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('skipped', result.stdout)
            self.assertFalse(target.exists())
            self.assertEqual(before, {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()})


if __name__ == '__main__':
    unittest.main()
