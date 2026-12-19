"""The skill-toolbox SessionStart hook restores the skill-check reminder only when superpowers is off."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.plugin_packaging.catalog import load_packages
from scripts.plugin_packaging.render import render_package

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skill-router" / "scripts" / "superpowers_fallback_hook.py"
CONTRACTS = json.loads((ROOT / "docs/validation/skill-plugins/runtime-contracts.json").read_text())
HOOK_INPUT = json.dumps({"hook_event_name": "SessionStart", "source": "startup"})
REMINDER = "Before responding to any task, check whether an installed skill applies"


def run_hook(script: Path, env_overrides: dict[str, str]) -> tuple[int, str, str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    env.update(env_overrides)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run([sys.executable, str(script)], input=HOOK_INPUT,
                            capture_output=True, text=True, env=env, timeout=10)
    return result.returncode, result.stdout, result.stderr


class SuperpowersFallbackHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.config_dir = Path(self.tmp.name) / "claude-config"
        self.config_dir.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_settings(self, text: str) -> None:
        (self.config_dir / "settings.json").write_text(text, encoding="utf-8")

    def hook_output(self) -> str:
        code, stdout, stderr = run_hook(SCRIPT, {"CLAUDE_CONFIG_DIR": str(self.config_dir)})
        self.assertEqual(code, 0, stderr)
        return stdout

    def assert_injects(self) -> None:
        payload = json.loads(self.hook_output())
        self.assertEqual(payload["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn(REMINDER, payload["hookSpecificOutput"]["additionalContext"])

    def test_enabled_superpowers_prints_nothing(self) -> None:
        self.write_settings(json.dumps({"enabledPlugins": {"superpowers@claude-plugins-official": True}}))
        self.assertEqual(self.hook_output(), "")

    def test_superpowers_from_another_marketplace_counts(self) -> None:
        self.write_settings(json.dumps({"enabledPlugins": {"superpowers@my-fork": True}}))
        self.assertEqual(self.hook_output(), "")

    def test_disabled_superpowers_injects(self) -> None:
        self.write_settings(json.dumps({"enabledPlugins": {"superpowers@claude-plugins-official": False}}))
        self.assert_injects()

    def test_missing_entry_injects(self) -> None:
        # A marketplace plugin with no entry at any scope stays off.
        self.write_settings(json.dumps({"enabledPlugins": {"codex@openai-codex": True}}))
        self.assert_injects()

    def test_similar_plugin_name_does_not_count(self) -> None:
        self.write_settings(json.dumps({"enabledPlugins": {"superpowers-lab@x": True}}))
        self.assert_injects()

    def test_bare_key_does_not_count(self) -> None:
        # Without "@marketplace" the key names no installed plugin.
        self.write_settings(json.dumps({"enabledPlugins": {"superpowers": True}}))
        self.assert_injects()

    def test_empty_marketplace_does_not_count(self) -> None:
        self.write_settings(json.dumps({"enabledPlugins": {"superpowers@": True}}))
        self.assert_injects()

    def test_non_utf8_stdout_still_exits_zero_with_context(self) -> None:
        code, stdout, stderr = run_hook(SCRIPT, {"CLAUDE_CONFIG_DIR": str(self.config_dir),
                                                 "PYTHONIOENCODING": "ascii"})
        self.assertEqual(code, 0, stderr)
        self.assertIn(REMINDER, json.loads(stdout)["hookSpecificOutput"]["additionalContext"])

    def test_truthy_non_boolean_does_not_count(self) -> None:
        self.write_settings(json.dumps({"enabledPlugins": {"superpowers@claude-plugins-official": "true"}}))
        self.assert_injects()

    def test_missing_settings_file_injects(self) -> None:
        self.assert_injects()

    def test_malformed_settings_injects(self) -> None:
        self.write_settings("{not json")
        self.assert_injects()

    def test_non_object_shapes_inject(self) -> None:
        for text in ("[]", json.dumps({"enabledPlugins": ["superpowers@claude-plugins-official"]})):
            with self.subTest(text=text):
                self.write_settings(text)
                self.assert_injects()

    def test_home_directory_is_used_without_config_dir(self) -> None:
        home = Path(self.tmp.name) / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude/settings.json").write_text(
            json.dumps({"enabledPlugins": {"superpowers@claude-plugins-official": True}}), encoding="utf-8")
        code, stdout, stderr = run_hook(SCRIPT, {"HOME": str(home)})
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout, "")


class PackagedHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.package = next(p for p in load_packages(ROOT) if p["name"] == "skill-toolbox")

    def render(self, tmp: str, surface: str) -> Path:
        destination = Path(tmp).resolve() / f"relocated {surface} 包"
        render_package(ROOT, self.package, surface, destination, CONTRACTS)
        return destination

    def test_claude_package_runs_the_hook_from_its_installed_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            destination = self.render(tmp, "claude")
            commands = [h["command"] for h in json.loads((destination / "hooks/hooks.json").read_text())
                        ["hooks"]["SessionStart"][0]["hooks"]]
            self.assertIn('python3 "${CLAUDE_PLUGIN_ROOT}/skills/skill-router/scripts/superpowers_fallback_hook.py"',
                          commands)
            self.assertIn('python3 "${CLAUDE_PLUGIN_ROOT}/hooks/policy.py"', commands)
            config_dir = Path(tmp) / "config"
            config_dir.mkdir()
            installed = destination / "skills/skill-router/scripts/superpowers_fallback_hook.py"
            code, stdout, stderr = run_hook(installed, {"CLAUDE_CONFIG_DIR": str(config_dir)})
            self.assertEqual(code, 0, stderr)
            self.assertIn(REMINDER, json.loads(stdout)["hookSpecificOutput"]["additionalContext"])

    def test_codex_package_does_not_hook_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            destination = self.render(tmp, "codex")
            hooks_json = (destination / "hooks/hooks.json").read_text()
            self.assertNotIn("superpowers_fallback_hook", hooks_json)


if __name__ == "__main__":
    unittest.main()
