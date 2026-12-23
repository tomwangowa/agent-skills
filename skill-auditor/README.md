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
The next audit of a skill with the same name replaces that file; give each run a
different `--output` path to keep both.
When a run prints `Report saved to:`, exit code 1 means at least one Critical
finding. A run without that line did not finish, whatever its exit code; a file at
the report path may then be older or incomplete.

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

## Why the rubric looks like this

Every skill's description is sent on every turn, and its body is loaded each
time the skill runs. Text the agent does not act on is paid for each time and
competes with the rules that matter. Earlier versions of this auditor required
usage examples, a Security section and security keywords (XSS, CSP) in every
skill; skills grew boilerplate to pass, and those three kinds of section came to
about 16% of all skill text. This version removes those requirements and checks
cost instead.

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
