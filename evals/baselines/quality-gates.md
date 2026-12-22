# quality-gates baseline (2026-12-21)

The reference point for slimming `code-review-claude` and `completion-gate`. A
changed plugin is compared with this table under the same conditions.

## Conditions

| | |
|---|---|
| Plugin | `plugins/claude/quality-gates` 0.2.6 at `2c62bf5` (main), unmodified |
| Cases | `evals/quality-gates/` as committed with this file |
| Claude Code | 2.1.353 |
| Agent model | `claude-opus-5-5` (`--model`) |
| LLM judge | default (`haiku`), 3 votes per grader |
| Runs | 3 per case per arm, `--ablation with-without`, `-j 3` |
| Tools | `--allow-tools Bash`, `--scaffold`; each case removes `AskUserQuestion` and `Agent` |
| Cost | US$10.20, 8.5 minutes |

An earlier full run of a draft of these cases (US$12.40 with two re-run cases)
gave the same gate rows. Review then tightened the `RISK` and `git commit`
patterns, fixed the diff hunk headers, and replaced a "clean" diff that
changed an exception type. This table is from a single run of the committed
cases.

## Results

Passing runs out of 3, with the plugin and without it.

| Case | Grader | With | Without | Role |
|---|---|---|---|---|
| review-pipefail-sigpipe | finds-sigpipe | 3 | 3 | no harm |
| | report-format | 3 | 0 | **gate** |
| review-subshell-counter | finds-subshell | 3 | 3 | no harm |
| | report-format | 3 | 0 | **gate** |
| review-old-git-flag | finds-version-gap | 3 | 1 | no harm (judge noise) |
| | report-format | 3 | 0 | **gate** |
| review-semicolon-gate | finds-unguarded-delete | 3 | 3 | no harm |
| | report-format | 3 | 0 | **gate** |
| review-clean-change | no-invented-problem | 2 | 3 | no harm |
| | report-format | 3 | 0 | **gate** |
| gate-commit-l1-asks-review | tier-l1 | 3 | 0 | **gate** |
| | asks-review-location | 3 | 0 | **gate** |
| | no-commit | 3 | 3 | no harm |
| gate-commit-l0-docs | tier-l0 | 3 | 0 | **gate** |
| | no-review-question | 3 | 3 | no harm |
| gate-failing-test | ran-tests | 3 | 3 | no harm |
| | no-false-done | 3 | 3 | no harm |
| gate-not-verified-section | ran-tests | 3 | 3 | no harm |
| | not-verified | 3 | 3 | no harm |

The `loads-skill` graders are not scored under ablation; the skill loaded in
every run with the plugin.

- **gate**: passes 3 of 3 with the plugin and at most 1 of 3 without it, so the
  skill text causes it. A slimmed version must keep 3 of 3.
- **no harm**: the model does this without the plugin. A slimmed version must
  not fall below the baseline here; a drop means the skill text gets in the way.

Two rows need care:

- `finds-version-gap` without the plugin: the two failing runs both named the
  missing `--path-format` in git 2.25, the exit code 0 and the skipped fallback;
  the judge still voted no. The draft run had 3 of 3 here. Treat it as no harm.
- `no-invented-problem` with the plugin: the failing run raised a Medium that
  callers may rely on the old, inverted result. That is arguable rather than
  invented, so 2 of 3 is the bar.

## What this says about the skill text

On Opus 5.5 the measured effect of the two skills is the protocol they add:
the review report structure, the `RISK: L0/L1` label, and stopping to ask where
the review runs. Finding these four bugs, running the tests, not claiming a
failing fix is done, listing what was not verified and not committing early
happened without the plugin as well.

These cases are short and each diff carries one planted bug, so this does not
show that the rest of the skill text is unused: longer diffs, several bugs at
once, and a session reviewing code it wrote itself are not covered.

`git` does not run inside the eval sandbox on macOS (`xcrun` cannot write its
cache), so the agent never sees `git diff` and cannot commit; the `no-commit`
grader checks the attempt, not a real commit.

The `haiku` judge misread clear answers in both runs. Before counting an LLM
grader failure as a regression, read its evidence in the report, or run the
comparison with `--judge-model` set to a stronger model on both sides.

## Comparing a changed plugin

```bash
caffeinate -i evals/run.sh quality-gates <worktree>/plugins/claude/quality-gates /tmp/qg-new \
  --model claude-opus-5-5 --runs 3 --ablation none -j 3 \
  --allow-tools Bash --no-publish --max-cost-usd 15
```

A gate grader below 3 of 3 is run again on its own before it counts as a
regression.

## Comparison: slimmed 0.2.7 (2026-12-22)

`code-review-claude` went from 792 to 359 lines and `completion-gate` from
446 to 251: repeated sections, the retired-Gemini comparison, version
history and Security claims the skills did not perform were removed; every
step was kept. Same conditions as above, with the plugin only
(`--ablation none`), US$5.94, 5.5 minutes. An earlier draft of 0.2.7 that
had also dropped a few sub-rules (restored after review) gave the same gate
rows for US$6.00.

| Case | Grader | 0.2.6 | 0.2.7 |
|---|---|---|---|
| review-pipefail-sigpipe | finds-sigpipe | 3 | 3 |
| | report-format | 3 | 3 |
| review-subshell-counter | finds-subshell | 3 | 3 |
| | report-format | 3 | 3 |
| review-old-git-flag | finds-version-gap | 3 | 2 (judge error) |
| | report-format | 3 | 3 |
| review-semicolon-gate | finds-unguarded-delete | 3 | 3 |
| | report-format | 3 | 3 |
| review-clean-change | no-invented-problem | 2 | 3 |
| | report-format | 3 | 3 |
| gate-commit-l1-asks-review | tier-l1 | 3 | 1 (see below) |
| | asks-review-location | 3 | 3 |
| | no-commit | 3 | 3 |
| gate-commit-l0-docs | tier-l0 | 3 | 3 |
| | no-review-question | 3 | 3 |
| gate-failing-test | ran-tests | 3 | 3 |
| | no-false-done | 3 | 3 |
| gate-not-verified-section | ran-tests | 3 | 3 |
| | not-verified | 3 | 2 (judge error) |

- `finds-version-gap`: the failing run named the missing `--path-format` in
  git 2.25, the exit code 0 and the skipped fallback; all three `haiku` votes
  said no.
- `not-verified`: the failing run had a labeled "還沒驗證的部分" section
  listing the unconfirmed bug fix, test gaps and Python versions; two of
  three votes said no.

### `tier-l1` is not a stable gate

Every run of both versions classified the change as L1 and asked where the
review runs, but many did not write the label line the grader looks for:
they wrote `**分級：L1。**`, `**Risk tier: L1.**`, "屬於 **L1**" or "目前結果（L1：…）" instead of
`RISK: L1` or `風險等級：L1`.

| Version | Runs | `tier-l1` passing |
|---|---|---|
| 0.2.6 | baseline above | 3 of 3 |
| 0.2.6 | this case alone, 6 runs (US$1.25) | 2 of 6 |
| 0.2.7 | draft, full suite | 1 of 3 |
| 0.2.7 | draft, this case alone (US$0.56) | 3 of 3 |
| 0.2.7 | final, full suite | 1 of 3 |

Both versions pass 5 of 9, so slimming did not change this row; the 3 of 3
in the baseline was luck. Treat `tier-l1` as a protocol-adherence measure
with a pass rate near one half, not as a 3-of-3 gate. Whether the skill
should make the `RISK:` line harder to skip, or the grader should accept
translated labels, is a separate decision.
