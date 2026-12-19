#!/usr/bin/env python3
"""SessionStart hook: restore the skill-check reminder when superpowers is off.

The repository owner's global CLAUDE.md dropped "check for applicable skills
before responding" because the superpowers SessionStart injection already says
it. When superpowers is not enabled, nothing says it, so this hook does.

Only the user-scope settings file is read; project, local and managed settings
and --settings are not. Disabling superpowers only in one of those, or a user
entry set to true for a plugin that failed to install or load, adds no
reminder. Enabling it only there, or loading it with --plugin-dir, duplicates
the reminder. Any doubt about the setting injects the reminder, because a
duplicate sentence costs less than a missing rule. Always exits 0.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PLUGIN_NAME = "superpowers"

CONTEXT = (
    "[skill-toolbox — superpowers is not enabled in user settings]\n"
    "Before responding to any task, check whether an installed skill applies; "
    "if one does, invoke it before acting.\n"
    "Explicit user instructions, CLAUDE.md and higher-priority policy still take precedence."
)


def settings_path() -> Path:
    # Claude Code reads user settings from CLAUDE_CONFIG_DIR when it is set.
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    base = Path(config_dir).expanduser() if config_dir else Path.home() / ".claude"
    return base / "settings.json"


def superpowers_enabled(path: Path) -> bool:
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return False
    plugins = settings.get("enabledPlugins") if isinstance(settings, dict) else None
    if not isinstance(plugins, dict):
        return False
    # Keys are "<plugin>@<marketplace>"; any marketplace's superpowers counts.
    # A bare key names no marketplace, so Claude Code would not load it.
    for key, value in plugins.items():
        if isinstance(key, str) and value is True:
            name, sep, marketplace = key.partition("@")
            if name == PLUGIN_NAME and sep and marketplace:
                return True
    return False


def main() -> int:
    try:
        if sys.stdin is not None and not sys.stdin.isatty():
            sys.stdin.read()  # Drain hook input; its content does not change the output.
    except Exception:  # noqa: BLE001 - the input is unused, so a bad stream is harmless
        pass
    try:
        enabled = superpowers_enabled(settings_path())
    except Exception:  # noqa: BLE001 - when unsure, inject the reminder
        enabled = False
    if not enabled:
        # ASCII-escaped JSON keeps the exit-0 promise on a non-UTF-8 stdout (e.g. cp932).
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart", "additionalContext": CONTEXT}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
