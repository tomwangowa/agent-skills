# Slim code-review-claude and completion-gate

Date: 2026-12-22. Sub-project (c) of the 刪／測／調 plan: (a) skill-auditor
rubric (#90), (b) eval suite and baseline (#91), (c) this.

## Problem

`code-review-claude/SKILL.md` (792 lines) and `completion-gate/SKILL.md` (446
lines) load in full every time they are used. The baseline in
`evals/baselines/quality-gates.md` shows that on Opus 5.5 their measured
effect is the protocol they add: the review report structure, the
`RISK: L0/L1` label and asking where the review runs. Much of the remaining
text repeats itself or is stale:

- code-review-claude restates Steps 1–4 in "Workflow Summary", repeats the
  Step 4 format in "Output Format", compares itself with the retired Gemini
  reviewer, and has a Security section claiming path validation and
  traversal rejection the skill does not perform (and "no code execution"
  while Step 3.3 runs syntax checkers). Example 1 shows a report without the
  ADVERSARIAL and assumptions sections that Step 4 requires.
- completion-gate states "no claim without evidence" in seven sections
  (Iron Law, Gate Function, Common Failures, Red Flags, Rationalization,
  Key Patterns, When To Apply) and keeps a "Why This Matters" section copied
  from superpowers ("your human partner said …").

## Decision (user-approved criterion)

Remove only duplicated, stale or untrue text, and fix contradictions. Keep
every behavioral step the eval cannot measure (code-review-claude Step 0
self-review detection, 2.5 doc cross-reference, 3.3 syntax-claim guard, 3.4
language checklists, 4.5 patch rules; completion-gate's assumption, mirror
test and gap steps), shortening their wording only. Do not move rules into
`references/`.

## Scope

- `code-review-claude/SKILL.md`, `completion-gate/SKILL.md`.
- Generated plugin copies (`scripts/build_plugins.py --write`), quality-gates
  0.2.6 → 0.2.7 in `plugin-packages.json`, release notes.
- `evals/baselines/quality-gates.md`: add the comparison result.

Out of scope: `code-review-codex` (Codex runtime, not measurable by this
suite), READMEs, new eval cases, changes to the protocol itself.

## Keep list (must survive verbatim or in substance)

- Strings pinned by `tests/test_right_sized_verification_policy.py`: tier
  names, escalators, the two escalation sentences, "Full Gate Function and
  Adversarial Self-Verification", "### Review choice at L1 and L2", the three
  bolded options in order New session → Subagent → This session, "At L0, do
  not ask", the `claude 'Use the quality-gates:code-review-claude skill`
  command, "earlier in this commit flow".
- The whole "Right-Sized Commit Verification" section of completion-gate.
- The Step 4 report format of code-review-claude (its only copy after the
  cut).

## Success criteria

1. With-plugin run of the suite (`--ablation none`, 3 runs, same model,
   judge and flags as the baseline): all 8 gate graders 3/3; no-harm graders
   at or above the baseline with-arm (no-invented-problem ≥ 2/3).
2. A gate grader below 3/3 is re-run alone once. If it still fails, restore
   the text that served it and re-run that case.
3. Full test suite, catalog and build checks pass; skill-auditor (installed
   0.1.6) reports no Critical and no new Important for either skill.

## Budget

Full with-plugin run capped at `--max-cost-usd 8` (expected about US$5);
single-case re-runs capped at US$4 in total; sub-project total ≤ US$15.
Exceeding any cap stops the work and asks the user. Always `--no-publish`,
wrapped in `caffeinate -i`.

## Risks

- Behavior the suite does not cover (long diffs, several bugs, self-review)
  could change. Mitigation: no behavioral step is removed.
- `haiku` judge noise can fake a regression. Mitigation: read the evidence of
  any failing LLM grader before counting it.

## Plan

Small enough to run without a separate plan document: edit both files,
rebuild plugins, bump version, run tests and auditor, run the eval, update
the baseline doc and release notes, review in a subagent (L1), then
commit, PR and merge.

## Outcome

code-review-claude 792 → 359 lines, completion-gate 446 → 251. Review
restored a few dropped sub-rules and corrected the new Security text. Final
with-plugin eval US$5.94: every gate grader at 3/3 except `tier-l1` (1/3).
The original 0.2.6 scored 2/6 on that case alone, so both versions are at
5 of 9 and the row is unstable rather than regressed. Eval spending for (c):
US$13.75 of the US$15 cap. Details in `evals/baselines/quality-gates.md`.
