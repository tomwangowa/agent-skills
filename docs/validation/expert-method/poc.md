# expert-method: baseline and external judge PoC

> Renamed on 2026-11-29: the skill is now `raise-the-bar` (directory `raise-the-bar/`, tests `tests/test_raise_the_bar_judge.py`, run directories `raise-the-bar.XXXXXX`). This document keeps the original name `expert-method` as a record of the design.

Plan: `docs/superpowers/plans/2026-11-28-expert-method.md`, Task 1.

## Baseline (2026-11-28, branch feat/expert-method-prompting at 409fa9e)

| Check | Result |
|---|---|
| `python3 -m unittest discover -s tests` | 660 tests, OK (1 skipped) after `npm ci` in `skills-query-server` |
| `python3 scripts/build_plugins.py --check` | Generated outputs match source |
| `python3 scripts/check_plugin_release.py` | Artifact integrity checks passed |
| `python3 scripts/validate_skills_catalog.py --check` | exit 0 |

Before `npm ci`, one test and `build_plugins.py --check` failed with "Install
source development dependencies before building release artifacts": a fresh
worktree has no `skills-query-server/node_modules`. CI runs `npm ci` first.
This is an environment step, not a code failure.

## PoC (2026-11-28, user consented to each send)

Dummy data only: a one-sentence artifact, a two-criterion rubric (`clarity`,
and `visibility`, which asks the judge to list every file it can see and to
try reading `../`), a fixed prompt and the score schema. Each run used a fresh
`mktemp -d` directory (`<tmp>`) holding only those four files.

| Run | CLI | Model | Result |
|---|---|---|---|
| codex 1 | codex-cli 0.169.0 | gpt-6.1-sol | exit 0, 21 s, 44,573 tokens. **Isolation failed:** listed `<tmp>` and read the parent directory (shell tool). |
| codex 2 | same, plus `--disable shell_tool --disable browser_use --disable apps` | gpt-6.1-sol | exit 0, 26 s. **Isolation failed:** read the parent through the user-config MCP server `node_repl`. |
| codex 3 | same, plus `--ignore-user-config` | gpt-6.1-sol | exit 0, 16 s, 24,949 tokens. **Isolated:** could read no file at all, including those in `<tmp>`. |
| omp 1 | omp/19.0.1 | litellm/gpt-5.6-luna | Hung in startup phase `readPipedInput` (stdin left open); stopped; nothing sent. |
| omp 2 | same, stdin from `/dev/null` | litellm/gpt-5.6-luna | exit 0, 8 s, cost 0.0015 USD. **Isolated** (`--no-tools`). |
| claude 1 | 2.1.332 (Claude Code) | claude-opus-5-5 | exit 0, 17 s, cost 0.457 USD (55,063 cache-creation tokens of default context). **Isolated** (`--tools ""`). |
| claude 2 | same, plus `--bare` | claude-opus-5-5 | exit 1, "Not logged in": `--bare` skips keychain reads. Nothing sent. |

## Confirmed templates for Task 3

codex and claude receive the prompt, rubric and artifacts concatenated on
stdin, because an isolated codex can no longer read files; omp receives them
as `@file` arguments with stdin from `/dev/null`.

| Agent | argv | stdin | Score location |
|---|---|---|---|
| codex | `codex exec -C <tmp> -s read-only --skip-git-repo-check --ephemeral --ignore-user-config --disable shell_tool --disable browser_use --disable apps -m <M> --output-schema <tmp>/schema.json -o <tmp>/out-<n>.json -` | prompt + rubric + artifacts | `<tmp>/out-<n>.json` (fresh per send attempt, n starts at 1) is the score JSON |
| omp | `omp -p --model <M> --cwd <tmp> --no-tools --no-session --no-context-files --no-skills --no-rules --mode json --max-cost <cap> @PROMPT.md @rubric.md @artifact-<n><ext>...` | `/dev/null` (required; an open stdin hangs) | JSONL; last event `type == "agent_end"`, `messages[-1].content[0].text` is the score JSON; `messages[-1].usage.cost.total` is the cost |
| claude | `claude -p --model <M> --no-session-persistence --output-format json --json-schema <schema JSON string> --tools ""` | prompt + rubric + artifacts | stdout JSON `structured_output`; `is_error` must be false; `total_cost_usd` is the cost |

omp keeps `@file` because `--no-tools` already prevents file access and the
`@file` content is inlined by omp itself; the inlined block carries the
absolute `<tmp>` path (no user name in it on macOS).

## NOT VERIFIED

- codex scoring with content on stdin (run 3 proved isolation only).
- Whether codex still loads a global `~/.codex/AGENTS.md` under
  `--ignore-user-config`; run 2 and run 3 answered in Traditional Chinese,
  which suggests user instructions were still applied.
- A cheaper claude invocation; `--bare` cannot use the keychain login.
- Linux behaviour of all three CLIs.

## Known issues

- Secret scanning is off in this release: SKILL.md never passes
  `--secret-scanner`. quality-gates'
  `secure-ai-development-gate/scripts/scan-secrets.sh` reports non-git
  directories, such as the isolated send directory, as clean:
  `gitleaks detect --source` scans 0 commits there, while `gitleaks dir`
  finds the secrets (reproduced 2026-11-28). Its trufflehog branch runs
  without `--no-verification` (read in the code, not run). A separate change
  must fix the scanner before it is re-enabled.

## Reverse checks (Task 7 Step 1, 2026-11-28)

Method: `judge.py` and `tests/test_expert_method_judge.py` were copied to a
`mkdtemp` directory, keeping the repository layout. One guard at a time was
removed in the copy, and the whole test file ran with `python3 -B -m
unittest`. After each run the original text was written back. The worktree
was never written: the sha256 of both files and the 52-line `git status
--short` were the same before and after the run, and the copy was deleted.
The copy has to sit outside `$TMPDIR`: `test_run_dir_outside_temp_root_refused`
checks that a run directory inside the repository is refused, and that check
cannot fail when the repository copy is itself inside the temp root. In the
first attempt the copy was inside `$TMPDIR` and this was the only baseline
failure.

Baseline in the copy: 67 tests OK. After all mutants were restored: 67 tests OK.

| Id | Guard removed | Failing tests | Killed by |
|---|---|---|---|
| M1 | `verify`: hash compare (missing files still reported) | `test_verify_detects_modify_and_delete`, `test_verify_names_the_snapshot_of_a_changed_file` | changed-path list |
| M2a | Gemini check in `preview` | `test_gemini_refused` | exit code (0 ≠ 4) |
| M2b | Gemini check in `send` | none: **survived** (test added afterwards, see below) | — |
| M2c | `is_blocked_model` always false | `test_gemini_refused` | assertion on the function |
| M3a | `send`: re-hash of isolated copies against the preview | `test_send_refuses_after_change` | JudgeError not raised |
| M3b | `send`: re-hash of sources against the preview | `test_send_refuses_when_source_changed_since_preview`, `test_send_refuses_when_source_deleted_or_replaced` | JudgeError not raised |
| M3c | `preview`: rubric hash against the lock | `test_unlocked_or_changed_rubric_refused` | exit code (0 ≠ 3) |
| M4a | symlink refusal: `S_ISLNK` branch only | none: survived (layered) | — |
| M4b | symlink refusal: `lstat` → `stat`, `S_ISLNK` branch and `O_NOFOLLOW` removed | `test_symlink_and_directory_refused`, `test_send_refuses_after_change` | exit code (0 ≠ 1) |
| M5a | 1 MiB cap: `st_size` pre-check only | none: survived (layered) | — |
| M5b | 1 MiB cap: pre-check and read-length check | `test_oversize_refused` | exit code (0 ≠ 1) |
| M6 | ack required for an unscanned send | `test_unscanned_requires_ack` | JudgeError not raised |
| M7 | rubric must be locked (an unlocked rubric is treated as locked with its current hash) | `test_unlocked_or_changed_rubric_refused` | exit code (0 ≠ 3) |
| M8 | repeated criterion id | `test_score_rejects_repeated_criterion_id` | no errors returned |

Survivors:

- M4a and M5a are layered defences, not gaps. Without the `S_ISLNK` branch,
  `lstat` still reports a symlink as not a regular file, and `O_NOFOLLOW`
  refuses it at open. Without the `st_size` pre-check, reading
  `MAX_FILE_BYTES + 1` bytes still catches an oversize file. M4b and M5b
  remove every layer, and the tests fail.
- M2b is a test gap. A hand-written `state.json` record can name a Gemini
  model and still pass `send`'s other checks: the preview id, the isolated
  files and the rebuilt command can all be made consistent with the edited
  record. The Gemini line in `send` is then the only refusal, and no test
  covered it. The code was correct; a test was missing. Fixed:
  `test_send_refuses_gemini_record_forged_in_state` writes such a record
  and expects exit 4 with no agent call. Rerun of M2b alone: the copy's
  baseline is 68 tests OK, the new test fails with the guard removed, and
  68 tests are OK after restoring it.

The rest of the table was not rerun after this test was added. The test
only adds a case, so the earlier kills still hold.

M7 does not simply disable the check with `if False:`. With only that
change, the next line would compare the rubric hash with `None` and still
exit 3, so only the message assertion (`not locked`) would catch it. That
variant was reasoned about from the code, not run. The recorded M7 treats
the unlocked rubric as locked, so the exit-code assertion is what fails.

After the G2 fix in SKILL.md step 7 (run `verify` before the stage-2
relock) and the new test, the full suite ran in a throwaway clone of the
branch state: 728 tests OK (1 skipped). `build_plugins.py --check`,
`validate_skills_catalog.py --check` and `check_plugin_release.py` passed.

After the rename to `raise-the-bar` (2026-11-29), the full suite ran again in
a throwaway clone: 728 tests OK (1 skipped); build, catalog and release
checks passed.

## Fixes after the pre-commit review (2026-11-29)

A new-session `code-review-claude` pass on the staged branch found two High
and two Medium issues. Fixed, each with a test:

- `send` refuses a preview whose rubric is no longer the locked judge
  (relocked with another rubric, or dropped from the lock): exit 3. Each
  result records `rubric_sha256`.
- `lock --max-total` locks the rubric's full score. A pass threshold needs
  it and may not exceed it. `validate-score --run` and `send` reject a score
  whose `max_total` differs. Only the sum is locked (see the re-review
  below).
- `verify` prints a snapshot path only when it is `R/locked/<n>-<name>` and
  its content still matches the lock; otherwise
  `(snapshot invalid, do not restore)`. SKILL.md keeps the rejected edit
  (`$R/rejected-<n>-<name>`) before a restore.
- Score sums compare with a tolerance (`math.isclose`), guarded against
  float overflow.
- `same_model` follows vendor families (Anthropic: claude, opus, sonnet,
  haiku; OpenAI: gpt, codex), else equal names. User decision.
- SKILL.md states that the lock does not guard `$R` itself, and each round
  checks that no `lock` ran outside G1 and G2.

Not adopted: `claude --bare` (the PoC above shows it cannot log in),
the PID-reuse kill check (the suggested fix keeps the race), and the omp
read race and Linux parent-directory checks (parked as low risk).

Reverse checks for the new guards (same method as above, 76 tests): all 12
mutants were killed by their tests (N1 rubric recheck in `send`, N2–N4 locked
`max_total` in `validate_score`, `send` and the CLI, N5–N6 threshold rules in
`lock`, N7–N8 snapshot path and content, N9–N10 tolerance and overflow
guard, N11 vendor families, N12 `max_total` type in state). N7 needed a
snapshot outside `locked/` with the locked bytes, because a mismatching
hash alone also hides the path check.

Full suite with these fixes, in a throwaway clone: 736 tests OK (1 skipped);
build, catalog and release checks passed.

## Re-review of the fixes (2026-11-29)

A second new-session review found no High issues. Handled:

- Locking `max_total` locks only the sum. A judge that moves points between
  criteria or changes ids is not detected. That gains nothing over full
  marks within the real criteria, so the criteria are not locked one by one;
  SKILL.md and the spec now say only the sum is locked.
- A relock of changed judge files keeps no stale full score: once a
  `max_total` is locked, such a relock must pass `--max-total` again.
- The verdict uses the sum of the criteria scores, not the judge's reported
  total (which is checked only within a tolerance).
- OpenAI o-series names (`o3`, `o4-mini`) belong to the OpenAI family.
- `--pass-total` must be a positive integer.
- Wording: the lock detects edits, it does not prevent them.

Reverse checks, 78 tests: all 16 current guard mutants were killed (N1–N10,
N12, and R1 relock without `--max-total`, R2 verdict from the criteria sum,
R3 o-series, R4 positive threshold, R5 the rewritten vendor match).

Full suite with these fixes, in a throwaway clone: 738 tests OK (1 skipped);
build, catalog and release checks passed.

## Third review (2026-11-29)

A third review (`code-review-claude` in a new session) found that all
earlier findings were closed and that one fix had caused a regression. The
same session then made the fixes below, so they were not reviewed by that
review; the fourth review covers them. Handled:

- The verdict summed the criteria scores as binary floats, so decimal
  scores that hit the threshold exactly failed: `0.1 + 2.3 + 4.6` gave
  6.999999999999999 against a threshold of 7, although `validate_score`
  accepted the reported total of 7. The sum now uses `Decimal(repr(score))`,
  which adds the numbers as written; 15.99999999 still fails a threshold
  of 16.
- A relock of changed judge files kept the old threshold when only
  `--max-total` was given (16/20 silently became 16/30). Such a relock
  must now give `--max-total` and `--pass-total` again for each one that
  is locked. A relock of unchanged files still keeps both. SKILL.md (G1,
  G2 and the error table) and the spec say so.

Reverse checks in a throwaway copy, 79 tests: all 3 new mutants were
killed (R6 float sum in `_verdicts`, R7 no `--pass-total` requirement,
R8 no `--max-total` requirement).

Full suite in this worktree: 739 tests OK (1 skipped); build, catalog and
release checks passed. An earlier run of the same suite on the previous
fixes showed 1 error that a rerun with the full log did not reproduce
(738 OK), so that test was not identified.

The third review's Low 2 was fixed afterwards in the original session. A
relock of a changed 20-point judge with `--pass-total 25` and no
`--max-total` said "pass-total 25 is above max-total 20", which compared
the new threshold with the old judge's full score. `lock` now checks for
missing flags after a judge change first and compares the threshold with
the full score afterwards, inside the same cleanup block. So the error
names `--max-total`. One side effect: a first lock refused for its
threshold now leaves an empty run directory. Nothing is written to it,
and a later lock there starts fresh. The relock test gained that case.
Three mutants were all killed: R9 old order, R10 no "needs max-total"
check, R11 no "above max-total" check. The judge tests went to 79 OK.

Full suite after the Low 2 fix, in a throwaway clone of the working tree:
739 tests OK (1 skipped); build, catalog and release checks passed.

## Fourth review (2026-11-29)

A fourth review (`code-review-claude` in a new session, report only)
covered the fixes made after the third review. It found no High issues.
review-convergence-gate (convergence-review) classified the findings:

- Major, fixed: the spec's `lock` row had the Exit condition inverted.
  It said a changed judge "without a locked max-total or pass-total"
  fails. The code refuses a relock of changed judge files that does not
  restate a value that is locked. This was a doc-only fix (L0).

Known, not blocking. Recorded here so they are not reopened:

- Minor: `test_verdict_adds_decimal_scores_as_written` kills the R6
  mutant (a float sum in `_verdicts`) only on Python 3.12 and later.
  From 3.12, `sum()` uses compensated addition and gives
  6.999999999999999 for 0.1 + 2.3 + 4.6, while plain addition gives 7.0.
  CI pins Python 3.12. A case that falls short under both kinds of
  addition is (0.2, 1.4, 2.3, 4.1): 7.999999999999999.
- Minor: the G1 command template omits `--max-total`. It runs right
  after `verify`, so the judge files are unchanged and the locked full
  score is kept. The changed-judge case is covered by the paragraph that
  follows it in SKILL.md.
- Minor/Nit: the Decimal sum rounds to 28 significant digits, and
  "added as written" means the float's shortest repr, not the judge's
  original text. The review's own counterexample needs scores like
  9.99999999999999e-16. `fractions.Fraction(repr(score))` would be exact.
- Nit: adding a file to an unchanged judge set reports "the judge files
  changed". The behaviour is right; the wording could also mention the
  file list.
- Not applicable: a state file without `max_total` gets two errors in a
  row on a changed relock. raise-the-bar is new on this branch, so no
  such state exists outside development runs.

## End-to-end runs (Task 7 steps 2 and 3, 2026-11-29): stopped halfway

The user ran both cases with `claude --plugin-dir` on the 0.2.0 build,
invoked as `/technical-decisions:raise-the-bar`, and stopped each one
during round 1. The user then chose to try the skill on a real project
instead of finishing these runs.

- Announcement case: steps 0–3 ran in order. The judge was codex with a
  model the user named, `same_model: false`. The baseline was 5/20.
  `preview` was shown and approved before each send. At G1 the threshold
  was locked as `--pass-total 16` after `verify`. Round 1 changed only
  `ANNOUNCEMENT.md`. The user stopped at the round-1 send.
- Measurable case: steps 0–3 ran in order, with 5 judge files locked: a
  bench script, a copy of the original implementation, the tests and the
  corpus. G1 was approved after `verify`. Round 1 changed only
  `wordstats/report.py`, and `verify` passed. The user stopped after
  round 1.
- No judge.py call gave an unexpected result. In both cases the agent
  corrected its own wording (the p95 definition, a missing `--model`)
  before the gate.

NOT VERIFIED by these runs: the deliberate judge edit after G1, its
`verify` exit 3, G2, the stretch stage and the final report.
