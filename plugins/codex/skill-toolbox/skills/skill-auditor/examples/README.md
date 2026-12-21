# Skill Auditor Examples

## sample-audit-report.md

The script report for `code-review-claude` from this repository, as of
2026-12-21. It shows the context-cost findings this auditor is built to catch:

- the body is 776 lines, over the 500-line limit (Important, so readiness is
  Conditional);
- the output format appears twice, so eight `##` headings repeat (Suggestion;
  the report lists five and counts the rest).

The semantic review (contradictions, stale references, dead weight) is not in
this file; the agent adds it when it reports to the user.

## Fixing common findings

| Finding | Fix |
|---------|-----|
| Absolute home path | Use `~` in prose, `$HOME` in shell and JSON, `Path.home()` in Python |
| `description` + `when_to_use` over 500 characters | Keep the trigger conditions; move workflow detail into the body |
| Body over 500 lines | Move branch-specific detail (one mode, one provider, long tables) into `references/` and say when to read it |
| Repeated block or heading | Keep one copy and point to it |
| 10 or more emphatic words | Keep emphasis for rules backed by a recorded failure; state the rest plainly |
| Ambiguous term | Replace with a measurable criterion ("under 1 second", "5-15 slides") |
| Script without `set -e` or shebang | Add `#!/usr/bin/env bash` and `set -euo pipefail` |

Removed requirements: usage examples, Security and Error Handling sections, and
security keywords are no longer checked for. Add a Security or Error Handling
section only when the agent must act on it, for example "if the script exits
with code 2, show its message and stop".
