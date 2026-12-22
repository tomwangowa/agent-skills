---
name: skill-auditor
description: Use when reviewing SKILL.md files, checking skill quality standards, or deciding whether to share a skill with a team.
---

# Skill Auditor

Audit a skill for structure, portability, context cost and script quality, then
review what a script cannot judge: contradictions, stale rules and text the
agent never acts on.

## Installed location

Resolve `<skill_base_directory>` from this skill's actual installed location.
Run `scripts/audit_skill.sh` from that directory with an explicit target and
`--output` destination outside any plugin cache. A packaged copy can audit
another skill without requiring `~/.claude/skills` to exist. For "all skills",
ask for or use the runtime's exposed installed skill directories; do not scan
unrelated caches or assume the source repository is installed. Reports belong
to a user-selected workspace, not a generated release package.

## Why the rubric looks like this

Every skill's description is sent on every turn, and its body is loaded each
time the skill runs. Text the agent does not act on is paid for each time and
competes with the rules that matter. Earlier versions of this auditor required
usage examples, a Security section and security keywords (XSS, CSP) in every
skill; skills grew boilerplate to pass, and those three kinds of section came to
about 16% of all skill text. This version removes those requirements and checks
cost instead.

## Workflow

### Step 1: Locate the skill

Use the path or name the user gave; ask if none was given. Confirm the directory
contains `SKILL.md`.

### Step 2: Run the automated checks

```bash
bash "<skill_base_directory>/scripts/audit_skill.sh" "<skill-directory>" --output "<selected-output-file>"
```

Use the absolute script path; the working directory is usually the user's
project. Exit code 1 means at least one Critical finding.

The script classifies the skill first:

- **script-bearing**: `scripts/` holds at least one visible file (hidden files
  and folders are ignored). Script
  quality, README and quick-start checks apply. Raw ceiling 75, or 65 when
  `scripts/` has no `.sh` file (only shell scripts are checked for quality).
- **pure-instruction**: prompt only. Those three checks are skipped. Raw
  ceiling 55.

The score is normalized to 0-100 in both cases.

| Check | Finding | Points |
|-------|---------|--------|
| Frontmatter `name` is kebab-case and matches the directory | Critical | 5 |
| Frontmatter `description` present | Critical | 5 |
| Instructional heading, or at least 5 list or step items | Important | 10 |
| No macOS or Linux home-folder paths and no Windows `C:` drive paths (patterns in the script) | Critical | 15 |
| Description over 1024 characters (Agent Skills specification limit) | Critical | - |
| `description` + `when_to_use` over 500 characters | Important | - |
| Body over 500 lines (Claude Code recommendation) | Important | - |
| Body over 200 lines with no `references/` | Suggestion | - |
| The same 3 consecutive lines, or the same `##` heading, appear twice | Suggestion | - |
| 10 or more of MUST, NEVER, ALWAYS, CRITICAL, ABSOLUTELY, IMPORTANT, REQUIRED outside code blocks | Suggestion | - |
| Vague adjectives from the script's word list, outside headings | Important | 10 (3 when found) |
| Description starts with "Use when" or "This skill" | Important | 5 |
| At most 3 second-person phrases ("you should", ...) | Important | 5 |
| script-bearing: README.md, quick start | Suggestion | 5 + 5 |
| script-bearing: each visible `.sh` has a shebang, `set -e`, execute permission | Important | 10, 7, 4 or 0 by pass rate |
| script-bearing: no Security or Error Handling section | Suggestion | - |

Context-cost checks carry no points: they change readiness, not the score.

### Step 3: Semantic review

Read the whole SKILL.md and check what the script cannot:

1. **Contradictions**: two instructions in the skill that cannot both be
   followed, or an instruction that conflicts with the user's CLAUDE.md or
   AGENTS.md, a SessionStart injection, or another installed skill it names.
2. **Stale references**: skills, files, commands or settings that the text
   names but that no longer exist (check them).
3. **Dead weight**: background, history, rationale or generic advice the agent
   would not act on differently. Recommend deleting it or moving it to
   `references/` or the README.
4. **Unsupported emphasis**: MUST, NEVER or a red-flag table with no failure
   behind it. Keep emphasis that guards against a recorded failure (a lesson,
   an incident, a review finding); ask before recommending its removal.
5. **Missing guards**: an action with side effects (writes, deletes, network
   calls, spending) that has no confirmation or scope rule.
6. **Secrets and personal data**: API keys, tokens, account names, personal
   paths or email addresses in the skill or its scripts.

Do not select or call an external reviewer on your own. If the user asks for
one, confirm the current runtime policy and the exact data that would be sent
first.

### Step 4: Report

Give the overall score, readiness and counts, then the findings grouped by
severity with line numbers and a concrete fix for each. Put semantic findings in
their own section, marked as judgment rather than script output. Offer to apply
mechanical fixes; change files only after the user agrees.

## Readiness

Readiness is independent of the score:

- **Ready**: no Critical and no Important findings.
- **Conditional**: no Critical, at least one Important. Share or merge only with
  the exception written down (for example, "body is 600 lines; slimming is
  planned in a separate change").
- **Not ready**: at least one Critical finding.

Score ratings:

- 90-100: Excellent
- 75-89: Good
- 60-74: Needs Improvement
- below 60: Critical Issues

## Examples

### Audit one skill

```text
User: audit the lesson skill
Agent: runs audit_skill.sh on lesson/ with an output file in the user's
       workspace, reads SKILL.md for the semantic review, then reports:
       Score 92/100, Ready; 1 suggestion (no quick start); semantic: none.
```

### Audit before sharing

`release-announcer` is a made-up skill; the findings are illustrative.

```text
User: can I share release-announcer with the team?
Agent: script: Score: 87/100, Critical: 0, Important: 1, Suggestions: 0,
       Readiness: Conditional. The Important finding is "Ambiguous terms
       detected".
       Semantic (agent judgment, not script output): contradiction: one step
       says to ask before posting the announcement, a later step says to post
       it right away.
       Recommendation: not yet. Make posting wait for confirmation, replace
       the vague term with a measurable limit, then audit again.
```

## Error Handling

- **Skill not found**: report the path that was checked and list the skill
  directories that do exist.
- **No frontmatter on line 1, frontmatter not closed, or CRLF line endings**:
  the script records one Critical finding, skips the other checks and still
  writes the report. Ask the user to fix the file, then audit again.
- **Script fails to run** (for example, no bash): say so, do the semantic review
  only, and state that the automated checks did not run.

## Security Considerations

- Read-only: the audit never edits the audited skill unless the user approves a
  fix, and never runs the audited skill's scripts.
- Reports go to the output path the user selected, not a plugin cache.
- When a report quotes a line that contains a secret or personal path, mask the
  value.

## Limitations

- Pattern checks miss contradictions and stale rules spread across files; the
  semantic review covers them only as far as the reviewer reads.
- The 500-character and 500-line limits are budgets, not proofs of quality.
  A skill under both can still waste context; one over both may be justified.
- Duplicate detection compares exact lines; reworded repetition is left to the
  semantic review. It includes code blocks on purpose (a report template written
  twice is a real repeat), so a template heading that matches a body heading is
  also reported.
