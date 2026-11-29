# expert-method: outcome, expert methods and an outside judge

> Renamed on 2026-11-29: the skill is now `raise-the-bar` (directory `raise-the-bar/`, tests `tests/test_raise_the_bar_judge.py`, run directories `raise-the-bar.XXXXXX`). This document keeps the original name `expert-method` as a record of the design.

Status: design approved by the user on 2026-11-28. The written spec is pending
review. No implementation, commit, push or external CLI call is authorized.

## Goal

Help developers and designers avoid two common prompting traps: role prompts
("You are an excellent ...") and judging work in the conversation that
produced it. The skill raises the task to the outcome the user actually wants,
asks for the methods a top practitioner would use, builds an objective judge
before any change, and uses an unreasonable goal to surface new ideas.

## Evidence (summary of the 2026-11-28 critical-research pass)

The closest primary source is Felix Rieseberg's tutorial "How to be more
ambitious: A tutorial for humans with models" (2026-10-13) [1]. The YouTube
link the user supplied [3] is a Chinese retelling, not the Slush talk [2]; the
talk itself was not reviewed. The speaker is an engineering lead on Claude at
Anthropic [2][4]. The tutorial uses Speed, Altitude, Depth and
Range (not "Breadth"). The following claims in the user's summary are not in
the tutorial: role prompts make the model limit itself, the "same session"
qualifier, building the judge first, removing every role prompt,
"storyteller", and the 10 s → 100 ms example (the tutorial asks for 200 ms
against a 5 s requirement).

| Claim | Verdict | Basis |
|---|---|---|
| Role prompts are mixed or harmful | Partly supported | The tutorial says they change vocabulary, not methods [1]. Wharton found no consistent gain [7]; a USC study reported a drop on knowledge questions but help on tone and format [8]; arXiv 2508.19764 found mostly neutral or positive results [5]. Anthropic says roles focus tone and behaviour, not accuracy [6]. Removing every role line is unsupported. |
| Ask for expert tools and methods first | Analogue evidence only | No direct controlled study. Step-Back prompting (principles first) improved PaLM-2L reasoning [9]. |
| Unreasonable goals produce breakthroughs | Benefit unproven; risk proven | ImpossibleBench: frontier models often edit or special-case tests when a task is impossible; "STOP if tests are flawed" cut one model's rate from 93 % to 1 % [10]. Anthropic asks models to report infeasible tasks [6]. Stretch-goal research on organizations reports frequent disappointment and some rule-breaking [11][12]. |
| Models are poor self-judges; use an outside judge | Partly supported | Intrinsic self-correction often fails without external feedback (older models) [14]; models prefer their own outputs [15][16][17]. Anthropic says Opus 5 verifies its own work well [6], and one method self-corrects without external feedback [13]; whether that covers Opus 5.5 is not verified. Objective checks have the strongest support. |

Design consequences: existing role lines in role-pm and role-rd stay; the gap
is a measurable judge built before iteration; every unreasonable-goal step
carries a rule against both forms of cheating ImpossibleBench describes:
editing the tests, and special-casing the tested inputs. The judge hash
check catches only the first, so the second rests on the rule.

## Skill surface

- Directory `expert-method/` in the `technical-decisions` plugin, version
  0.1.4 → 0.2.0, shipped for Claude and Codex.
- User-only: `disable-model-invocation: true`, `agents/openai.yaml` with
  `allow_implicit_invocation: false`, catalog `invocation_intent: user`,
  category `design-planning`.
- Files: `SKILL.md`, `agents/openai.yaml`, `scripts/judge.py`;
  tests in `tests/test_expert_method_judge.py`.
- Register in `skills-catalog.json` and `plugin-packages.json` (including
  `runtime_resources`), run `scripts/build_plugins.py --write` and commit its
  output with the source. The catalog lifecycle is `experimental` with
  `listed_in_readme: false`, so the README Core Skills lists stay unchanged
  until the skill is promoted after real use; CLAUDE.md gains one line
  (user decision, 2026-11-28).
- Output: the improved result and a judge report with baseline and final
  values, per-round scores, judge identity (subagent, or CLI + model +
  version), whether the stretch stage ran, and a NOT VERIFIED list.

## Workflow and gates

0. Classify. An improvement to something existing continues. A new feature or
   behaviour change without an approved spec stops and recommends
   brainstorming.
1. Altitude: one or two questions ("When this is done, what should happen
   next?"); record the outcome and the reasonable goal.
2. Expert methods: list the raw material, tools, methods and quality
   standards a top practitioner would use. No role sentence. After user
   confirmation the list governs execution.
3. Judge and baseline. Measurable tasks get tests or a measurement script.
   Other tasks get a rubric scored by a subagent or a detected external agent
   (Claude Code: codex, omp; Codex: claude, omp).
4. G1: the user approves the judge, baseline, pass threshold and stop
   conditions (default: stop after 2 rounds without improvement; ask at
   round 5). The draft judge is locked before the baseline runs (an
   external judge's `preview` requires a lock); a rubric is locked with
   `--max-total`, its full score. At G1 `judge.py lock --relock --pass-total N`
   records the approved judge and threshold; a relock of changed judge files
   must pass `--max-total` and `--pass-total` again for each one already
   locked.
5. Stretch ideation, no file changes: "What would the architecture need to
   reach <unreasonable goal>?" The user picks ideas to carry into the plan.
6. Stage 1 toward the reasonable goal. Each round: change → `judge.py verify`
   → run the judge → record the score. Standing rule: never modify, delete or
   skip the judge or tests; never special-case the judge's inputs or hardcode
   expected answers; stop and report when the goal cannot be met.
7. G2: after the goal is met, ask whether to push toward the unreasonable
   goal. On approval, `judge.py verify` must exit 0 before the stage-2
   `lock --relock`, so a judge changed while the run waited at G2 is not
   locked as the new judge. Same stop conditions and rule.
8. Final report; completion-gate runs before any completion claim.

## judge.py

Standard library only (Python 3.8 or later). Run state lives in a run
directory created with `mktemp -d "${TMPDIR:-/tmp}/expert-method.XXXXXX"`
(`state.json` inside it), outside the repository and plugin caches; judge.py
refuses a run directory outside the system temp directory, not owned by the
user, or group- or world-writable. External commands use argument lists,
never shell strings.

| Command | Behaviour | Exit |
|---|---|---|
| `detect --runtime claude\|codex` | Lists external agents with path, version, availability and reason. Omits the current runtime's own CLI; marks Gemini blocked. | JSON |
| `lock --run R [--pass-total N] [--max-total M] FILE...` | Records sha256 per judge file and snapshots each one to `R/locked/<n>-<basename>`. Replacing the judge requires a new approval and `--relock`. `--max-total` is the rubric's full score; a pass threshold must be a positive integer, needs it and may not exceed it; a relock of changed judge files must restate each of the two that is locked. | 0; 1 threshold invalid, without or above max-total, or a relock of changed judge files that does not restate a locked max-total or pass-total |
| `verify --run R` | Recomputes and compares hashes; names each changed or missing file with its snapshot path, or says the snapshot is invalid (path outside `R/locked/`, content no longer matching the lock) and must not be restored from. | 0 unchanged; 3 changed or missing (listed) |
| `preview --run R --agent codex\|omp\|claude --model M --writer-model W --rubric F --artifact F...` | Requires the rubric to be locked and unchanged. Copies only the rubric and artifacts to an isolated directory; prints each copy's source path, sizes, hashes, the full command, model, scan status and same-model flag. | 0 with preview-id; 3 rubric not locked or changed; 4 Gemini; 5 secret found |
| `send --run R --preview-id ID` | Refuses if hashes differ from the preview, or if the preview's rubric is no longer the locked judge; otherwise runs, validates the score (its `max_total` must equal the locked one) and records agent, model, CLI version and the rubric's hash. | 0; 3 rubric no longer locked; other error codes |
| `validate-score FILE [--run R]` | Validates a subagent's score with the same schema; with `--run`, also against the locked `max_total`. | 0 or 1 |

The skill passes the session's own model as `--writer-model`; the same-model
flag is set when both names are equal or belong to one vendor family
(Anthropic: claude, opus, sonnet, haiku; OpenAI: gpt, codex, o-series).
Preview and send read the same recorded decision. The score schema is
`{criteria:[{id, score, max, evidence}], total, max_total, verdict}`; the
pass threshold comes from state.json, not from the judge, and the verdict
uses the sum of the criteria scores, added as decimals so 0.1 + 2.3 + 4.6
is 7, not the judge's reported total. Only the
sum of the maxima is locked, not each criterion's maximum or id.

Command templates (flags taken from local `--help`). The PoC in
`docs/validation/expert-method/poc.md` supersedes these: codex also needs
`--ignore-user-config --disable shell_tool --disable browser_use --disable
apps` and receives content on stdin, and omp needs stdin from `/dev/null`.

- codex: `codex exec -C <dir> -s read-only --skip-git-repo-check --ephemeral
  -m <M> --output-schema <schema> -o <out> -`, prompt on stdin.
- omp: `omp -p --model <M> --cwd <dir> --no-tools --no-session
  --no-context-files --no-skills --no-rules --mode json --max-cost <cap>`,
  files passed with `@file`.
- claude: `claude -p --model <M> --no-session-persistence --output-format json
  --json-schema <schema>` with tools disabled, content on stdin. The exact
  tool-disabling flag (`--tools` or `--disallowedTools`) is chosen by the PoC.

The judge prompt is a fixed template holding only the rubric and artifacts. It
asks for a score per criterion with a quoted excerpt as evidence and forbids
rewriting. judge.py can run a secret scanner on the isolated directory
(`--secret-scanner`), but this release does not pass one (user decision,
2026-11-28): quality-gates' `secure-ai-development-gate/scripts/scan-secrets.sh`
reports non-git directories as clean, because `gitleaks detect --source` scans
0 commits there while `gitleaks dir` finds the secrets, and its trufflehog
branch runs without `--no-verification`. A separate change must fix the
scanner before it is re-enabled. Until then every preview reports "not
scanned" and send requires `--ack-unscanned` plus explicit user consent.
Every send needs the user's approval of that preview.

## Error handling

| Case | Handling |
|---|---|
| CLI missing or version unreadable | `detect` marks it unavailable; not offered |
| Auth failure, non-zero exit, timeout (default 300 s) | Report code and stderr summary; ask: retry, subagent, or stop. No silent fallback; the report records it |
| Invalid score output | Resend once with the same preview-id; then as above |
| `verify` fails | Stop iterating; show changed files and diff; ask: restore, approve a new judge (G1 + `--relock`), or stop |
| Files changed after preview | `send` refuses; preview and approve again |
| Model name contains "gemini" (any case) | `preview` refuses |
| Judge uses the writer's model | Allowed; the report says "not an independent judge" |
| Secret found | Refuse; list file and line, never the value |
| No subagent tool (Codex) | Non-measurable tasks offer external agents or the user as judge |
| Stop condition reached | Report where it stalled, last score and a next step |
| Model says the stretch goal is impossible | Record its reason; the user decides at G2 |

## Verification

1. Baseline: run `python3 -m unittest discover -s tests` on the clean branch
   and report any pre-existing failure.
2. PoC, first implementation task, user consent required: one call each to
   codex and omp with a dummy rubric and artifact. Confirm existing auth,
   isolation (the judge lists visible files and tries to read the parent
   directory), schema output, latency and cost. A broken flag changes the
   template; failed isolation drops that agent from the first release.
3. Unit tests with fake `codex`, `omp` and `claude` executables on PATH and no
   network: lock/verify on modify and delete; isolation contents;
   preview→send mismatch; Gemini refusal including `google/Gemini-2.5`;
   same-model flag; argument lists per agent; schema accept/reject; timeout and
   non-zero exit; secret hit and `--ack-unscanned`; `detect` exclusions.
4. Reverse checks in a temporary copy: remove each guard and confirm its test
   fails.
5. Repository checks: `validate_skills_catalog.py`, `build_plugins.py --write`
   then `test_build_plugins`, `check_plugin_release.py`, skill-auditor on
   `expert-method`.
6. End-to-end in a scratch repository: one measurable task (speed up a slow
   function, benchmark judge) and one non-measurable task (announcement copy,
   rubric, subagent). Gates appear in order, nothing changes before G1, a
   deliberate judge edit is caught, and the report is complete.

## Out of scope

- Range and Speed techniques.
- Changes to existing skills: brainstorming's unreferenced reviewer template,
  completion-gate's same-session self-verification, role-pm and role-rd
  identity lines.
- Any Gemini path, including omp configured with a Gemini model.
- Multi-judge voting, automatic judge selection, persisted judge settings.
- Calling `judge.py` from brainstorming or completion-gate.
- Windows (macOS and Linux only in the first release).
- Whether Anthropic's Opus 5 self-verification note covers Opus 5.5.

## Sources

1. https://felixrieseberg.com/how-to-be-more-ambitious-a-tutorial-for-humans-with-models/
2. https://slush.org/2026-speakers/felix-rieseberg
3. https://www.youtube.com/watch?v=xdqGlBLKZ94
4. https://x.com/felixrieseberg/status/2110023283169247623
5. https://arxiv.org/pdf/2508.19764
6. https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices
7. https://gail.wharton.upenn.edu/research-and-insights/playing-pretend-expert-personas/
8. https://www.bankinfosecurity.com/expert-ai-prompt-that-kills-accuracy-a-31170
9. https://arxiv.org/abs/2310.06117
10. https://arxiv.org/abs/2510.20270
11. https://library.au.int/node/279602
12. https://pure.uva.nl/ws/files/115966804/orsc.2021.1462.pdf
13. https://arxiv.org/pdf/2405.14092
14. https://arxiv.org/abs/2310.01798
15. https://neurips.cc/virtual/2024/oral/97998
16. https://arxiv.org/pdf/2410.21819
17. https://arxiv.org/html/2504.03846v3
