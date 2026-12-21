# Skill Auditor

Audits a Claude Code or Codex skill for structure, portability, context cost
and script quality. The agent then reviews the parts a script cannot judge:
contradictions, stale references and text the agent never acts on.

## Quick Start

```bash
# Audit one skill and write the report to a chosen file
bash skill-auditor/scripts/audit_skill.sh path/to/my-skill --output my-skill-audit.md

# Show progress while checking
bash skill-auditor/scripts/audit_skill.sh path/to/my-skill --output my-skill-audit.md --verbose
```

Without `--output` the report goes to `~/.claude/audits/<skill>-audit-report.md`.
The exit code is 1 when there is at least one Critical finding.

From Claude Code or Codex, ask "audit the <name> skill".

## What it checks

`SKILL.md` describes every check, its severity and its points. In short:

- **Structure**: kebab-case `name` matching the directory, a `description`,
  instructional content.
- **Portability**: no `/Users/`, `/home/` or `C:\` paths.
- **Context cost**: description length (Critical over 1024 characters,
  Important when `description` + `when_to_use` exceed 500), body length
  (Important over 500 lines), repeated blocks and headings, stacked emphatic
  words. The description is sent on every turn and the body each time the
  skill runs, so these checks target the text that is paid for most often.
- **Clarity**: ambiguous terms, description voice, second-person phrasing.
- **Scripts** (skills with at least one visible file in `scripts/`): shebang,
  `set -e`, execute permission, README and quick start.

Usage examples, Security and Error Handling sections and security keywords are
no longer required. A skill with scripts and no Security or Error Handling
section gets a suggestion to add one only if the agent must act on it.

## Scoring and readiness

The raw score is normalized to 0-100 (raw ceiling 75 for skills with shell
scripts, 65 for skills whose scripts are not shell, 55 without scripts).
Context-cost checks carry no points; they affect readiness only.

- **Ready**: no Critical and no Important findings.
- **Conditional**: Important findings only; merge or share with the exception
  written down.
- **Not ready**: at least one Critical finding.

## Requirements

- bash 3.2 or later, awk, grep, sed, find, tr, wc, mktemp (macOS and Linux)
- SKILL.md with LF line endings and frontmatter starting on line 1; otherwise
  the audit stops after one Critical finding

## Limitations

- Pattern checks cannot find contradictions or stale rules; the semantic review
  covers them as far as the reviewer reads.
- Duplicate detection compares exact lines only.
- The 500-character and 500-line limits are budgets, not measures of quality.

## Tests

```bash
python3 -m pytest tests/test_skill_auditor.py -q
```
