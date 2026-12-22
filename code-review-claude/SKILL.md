---
name: code-review-claude
description: Use when Claude Code receives a code-review request, 'review', 'code review', 'quick review', 'native review', or a fast code check. Runs native (< 30 s) line-by-line analysis with adversarial pass, assumptions list, syntax-checker-verified syntax findings, and an optional ready-to-apply Refactored Patch. In Codex, use code-review-codex instead.
id: code-review-claude
version: "2.1.0"
tags:
  - code-quality
  - default-reviewer
  - native
  - adversarial
  - refactored-patch
dependencies: []
author: "Tom Wang"
created: "2026-01-20"
updated: "2026-12-22"
---

# Claude Code Native Review

> **Runtime boundary:** This skill is the native review path for Claude Code,
> including pre-commit review. In Codex, use `code-review-codex`; do not
> describe this workflow as a Claude review when no Claude runtime is active.
> `code-review-gemini` is retired and must not be recommended or invoked.

A fast (< 30 seconds) review with Claude Code's own tools: no external API,
no API key, no setup. It needs Read, Grep/Glob, and Bash for git and the
syntax checkers in Step 3.3.

## Session Hygiene

Reviewing in the session that wrote the code invites three biases:

- **Commitment bias**: the session just argued for the design and wants it to
  be correct.
- **Recency bias**: phrases and numbers already in context come to mind first.
- **Framing bias**: the task that produced the code has already set the frame.

| Scenario | Where to review |
|---|---|
| Self-review of code or docs this session produced | New session; a subagent is the middle ground |
| Another author's PR, or unrelated code | Same session is fine |
| Mechanical checks (typos, syntax, obvious bugs) | Same session is fine; Step 3.3 does not depend on the session |
| Merge blocker or security-sensitive change | New session plus a qualified human or security reviewer |

A subagent has its own context window and does not see this session's
reasoning, but it inherits the framing in the prompt it is given. Rank: new
session > subagent > same session. When self-reviewing, say so in the
reviewer's prompt, for example: "I just wrote these changes, so treat my
framing with suspicion. Prioritize what I might be over-claiming."

## Instructions

### Step 0: Self-Review Detection

Before identifying the scope, scan this conversation for `Edit`, `Write` or
`NotebookEdit` calls on files inside the review scope (Step 1). For a staged
or working-tree review, any file edited in this session almost certainly
qualifies. If there is an overlap, this is a self-review. Stop and state:

```
⚠️ SELF-REVIEW DETECTED

This session already edited files in the review scope:
  - <file 1>
  - <file 2>

Reviewing in the same context risks commitment / recency / framing bias.
How would you like to proceed?

  (a) Open a fresh session and re-invoke — recommended for non-trivial self-review
  (b) Dispatch a subagent to run the review in an isolated context — middle ground
  (c) Continue in this session with an explicit bias warning attached to findings
```

Wait for the user's choice. Do not assume (c).

**Pre-commit review.** A review at a commit boundary that `completion-gate` rated L1 or L2 asks for the same choice; do not pick (c) on the user's behalf. If the user already answered `completion-gate`'s review choice earlier in this commit flow (since the change was last staged), use that answer and do not ask again. An L0 change gets no review unless the user asks for one.

- On **(a)**: print a command the user can paste into another terminal, then end the skill invocation. Do not commit until the user brings the result back or says to commit without it. The new session sees the repository, not this conversation, so the command names the repository root and the scope:

  ```bash
  cd "<absolute repository root>" && claude 'Use the quality-gates:code-review-claude skill to review <scope, e.g. the staged changes (git diff --cached)>. The changes were written in another session; treat their framing with suspicion.'
  ```

  Fill in both placeholders. When the scope is not staged yet, name the files or say "the working-tree changes (git diff)". Use the reviewer name and CLI this runtime exposes: a standalone skill copy has no `quality-gates:` prefix, and OMP has its own command. The prompt is in single quotes; escape a `'` in a file name as `'\''`.
- On **(b)**: invoke the `Agent` tool (subagent_type: `general-purpose`) with a self-contained prompt containing the review scope, these SKILL.md rules, and: "You are reviewing code produced in another session. Treat the author's framing with suspicion. Prioritize what they might be over-claiming." Return the subagent's findings directly.
- On **(c)**: continue with Step 1 and prepend to the report: "⚠️ Self-review in same session — commitment / recency / framing bias not controlled."

Without an overlap, skip the disclosure and continue silently. Only edits by
this session count: a diff pasted by the user, or files that were only read,
do not trigger it. When the scope is narrower than the edited set, check the
intersection.

A pre-commit review rated L1 or L2 asks where it runs even without an overlap,
unless already answered. In that case leave out the self-review heading and file
list, and option (c) adds no self-review warning.

### Step 1: Identify Review Scope

If the user did not say what to review, ask: staged changes (default),
specific files, recent commits, or working-tree changes. List the files with
`git diff --cached --name-only` (staged) or `git diff HEAD~1 --name-only`
(last commit).

### Step 2: Collect Code Context

Read each file in scope with the Read tool and note line numbers. Use Grep for
context where needed: error handling, security-sensitive functions,
common anti-patterns.

### Step 2.5: Cross-reference Check for Documentation Artifacts

**Trigger:** the scope includes a documentation file (`.md`, `.rst`, `.txt`,
`.adoc`): design docs, specs, RFCs, ADRs, READMEs, contracts, runbooks,
migration plans.

The costliest design-doc failure is the doc saying X about the code while the
code disagrees, or a specified change that is incomplete once traced through
the real call chain.

1. Extract code references: file paths, function/class names, environment
   variables and config keys, routes and schema fields, commands the doc
   claims are runnable, and PR or commit references (treat "merged" /
   "pending" as a claim and check it with `git log` or `git show --stat`).
2. For each reference, assume the claim is false and look for
   counter-evidence first (grep, Read, `ls`). Counter-evidence is a finding;
   a plausible claim with none needs no finding.
3. Sweep these recurring gaps:

   | Pattern | What to check |
   |---|---|
   | Field added to schema A, but the adapter that copies A → B is not mentioned | Find the projection function; check that the field propagates |
   | Repo-relative resource path, but runtime cwd or image layout differs | `Dockerfile` (`WORKDIR`, `COPY`), `Makefile` (`cd ... &&`) |
   | Named function or class was renamed or removed | Grep the identifier |
   | Config key, env var or setting with no consumer | Grep its usage; zero hits = dead config |
   | Test or script claimed at a path | `ls` it, unless it is part of the proposed change |
   | PR or commit cited as merged or pending | `git log --oneline \| grep <PR#>` or `git show --stat <sha>` |

4. Report with the usual `file:line — issue — fix` format. A silent
   propagation gap or a path that breaks at runtime is usually Medium to
   High; a stale identifier is usually Low.
5. When the doc has no code references (vision, narrative, retrospective),
   state "Step 2.5: no code references in artifact, skipping cross-reference
   check".

For a full audit of one document against the whole codebase, use
`codebase-audit` instead.

### Step 3: Analyze Code Quality

**🔴 High (must fix):** logic errors (off-by-one, wrong conditions, null
access), missing null checks, wrong or missing error handling, security
issues (XSS, injection, auth bypass), data-corruption risks.

**🟡 Medium (should fix):** duplication, unclear naming, missing input
validation, performance concerns (N+1 queries, leaks), testability.

**🟢 Low (nice to have):** style consistency, comment clarity, minor
refactoring, documentation.

### Step 3.3: Hallucination Guard for Syntax / Whitespace / Character-class Findings

**Required before claiming any of these:**

- "Syntax error" / "will not run" / "will not parse" / "invalid syntax"
- "Indentation error" / wrong leading whitespace
- Extra or missing whitespace inside an identifier, string, regex or
  parameter expansion
- A reading of a regex character class (e.g. `[^\s@]` misread as `\s` + `@`)
- "Malformed" / "fatal" / "critical" claims about tokens that are easy to misread

In a 6-language benchmark (2026-04), 3 of 6 runs of an external reviewer
produced P0/P1 false findings in exactly these categories; trusting any of
them would have broken working code.

For each such candidate finding:

0. If Bash is denied, unavailable, or returns a permission error in this
   session, stop here: mark every
   syntax-class finding `[UNVERIFIED-SYNTAX]`, cap it at Medium, and state
   "Bash unavailable in this session — syntax-class findings not
   checker-verified."
1. Re-read the exact line with the Read tool, character by character, not
   from memory.
2. Run the matching checker with Bash; "I looked carefully" is not a
   substitute:

   | Language / File | Verification command |
   |-----------------|----------------------|
   | Python (`.py`) | `python3 -c "import ast; ast.parse(open('FILE').read())"` |
   | Bash / Shell (`.sh`, `.bash`) | `bash -n FILE` |
   | JavaScript / Node (`.js`, `.mjs`, `.cjs`) | `node --check FILE` |
   | TypeScript / TSX (`.ts`, `.tsx`) | `npx --no tsc --noEmit --allowJs FILE` (or skip if no TS toolchain; fall back to careful Read) |
   | Java (`.java`) | `javac -d /tmp FILE` (or fall back to Read if no JDK) |
   | PHP (`.php`) | `php -l FILE` |
   | Go (`.go`) | `gofmt -e FILE >/dev/null` |
   | Ruby (`.rb`) | `ruby -c FILE` |
   | JSON | `python3 -m json.tool FILE >/dev/null` or `jq empty FILE` |
   | YAML | `python3 -c "import yaml,sys; yaml.safe_load(open('FILE'))"` |

3. For a regex claim, print the exact bytes
   (`python3 -c "import sys; s=open('FILE').read().split('\n')[LINE-1]; print(repr(s))"`)
   and test the class with Python's `re`, e.g.
   `python3 -c "import re; print(re.match(r'PATTERN', 'TEST_STRING'))"`.
4. List the finding only if the checker fails for the reason you claim. If it
   passes, drop the finding or reclassify it (e.g. "style concern").
5. Put the evidence inline, e.g.
   > `bash -n fetch_with_retry.sh` → exit code 2: `syntax error near unexpected token '&&'`

**Downgrade rule:** when no checker can run for the language, say so, word the
claim as "potential" instead of "will not run", cap it at Medium and mark it
`[UNVERIFIED-SYNTAX]`.

### Step 3.4: Language-specific Checklist Sweep

Before Step 3.5, read `references/language-checklists.md` (in this skill
directory) for the primary language(s) of the diff. It lists known gaps that
are easy to miss (e.g. Python `body` param dispatch, JS socket-idle timeout vs
overall timeout, Shell `&& true` suppression). Add the items that apply as
findings.

### Step 3.5: Adversarial Quick Check

Run this checklist against every function or change in the diff:

- [ ] **Assumption exposed?** — Does the code assume something about input, environment, or ordering that is not validated? If yes, note the assumption.
- [ ] **Mirror test?** — Would any test in the diff still pass if the implementation were deleted or replaced with a no-op? If yes, the test is a tautology.
- [ ] **Suppression, not fix?** — Does the change silence an error rather than fix its cause (catch-and-swallow, `|| default`, `@SuppressWarnings`)?
- [ ] **What breaks this?** — Name one concrete input or state that causes unexpected behavior.

Each item that triggers becomes an `[ADVERSARIAL]` finding. If none trigger,
state: "Adversarial quick check: no issues found."

### Step 3.6: Assumptions List

List the explicit or implicit contracts the code relies on but does not
validate (e.g. "`body` is `dict | str | None`, not `bytes`"; "`max_retries >=
0`"; "the response body fits in memory"). This makes risks visible even when
no concrete break was named.

### Step 4: Generate Review Output

Present findings in this exact format:

```markdown
## Review Scope
- file1.ts (123 lines reviewed)
- file2.ts (45 lines reviewed)

## 🔴 High Priority Issues
1. **file1.ts:67** - Missing null check on `user` object before accessing `user.email`
   - **Fix**: Add `if (!user) throw new Error('User not found')`

## 🟡 Medium Priority Issues
1. **file2.ts:34** - Function name `process` is too generic
   - **Fix**: Rename to `processUserData` for clarity

## 🟢 Low Priority Suggestions
1. **file1.ts:45** - Consider extracting validation logic to separate function
   - **Fix**: Create `validateUserInput(input)` helper

## [ADVERSARIAL] Findings
1. **file1.ts:67** - [ADVERSARIAL] What breaks this? — concrete input causing unexpected behavior
   (or: "Adversarial quick check: no issues found.")

## Assumptions Identified
- Input `user` is never null
- `data` array is non-empty

## Summary
- Total files reviewed: 2
- High priority issues: 1
- Medium priority issues: 1
- Low priority suggestions: 1
- Adversarial findings: 1
- Assumptions: 2

## Actionable Next Steps
1. Fix null check in file1.ts:67
2. Rename function in file2.ts:34
3. Optional: Extract validation logic
```

### Step 4.5: Refactored Patch (optional, at end)

After the findings, emit a **Refactored Patch**: a ready-to-apply rewrite
that addresses the High and Medium findings.

- Emit it only when the reviewed content is ≤ ~200 lines or ≤ 3 files. For a
  larger scope, patch only the file with the most High findings and note
  "patches for other files available on request".
- Fix only the listed High and Medium findings: no new features, abstractions
  or unrelated style changes, and no Low or speculative changes. An
  `[ADVERSARIAL]` finding is patched only if it is also filed as High or Medium.
- Keep the file's language, version, imports and style.
- Never apply a change from a finding marked `[UNVERIFIED-SYNTAX]`; keep it in
  the findings list only.

```markdown
## Refactored Patch (optional)

> Applies the High + Medium findings above. Review before accepting; does not implement Low-priority suggestions.

### `path/to/file.ext` — full revised file

```<LANG>
<complete revised source, preserving license headers, import style, indentation convention>
```
```

Use unified-diff format instead of a full rewrite for larger files. Skip the
patch when invoked with `patch=no`, when reviewing a snippet rather than a
file, or when the user said "don't change yet" or asked for a read-only
review.

### Step 5: Validate Output

Before presenting:

- ✅ Line numbers and file paths match the content you read
- ✅ Every issue maps to reviewed code, with a specific fix; nothing speculative or unrelated
- ✅ Every syntax-class claim was checker-verified per Step 3.3, or labeled `[UNVERIFIED-SYNTAX]` and downgraded
- ✅ For documentation in scope, Step 2.5 ran or stated why it was skipped
- ✅ Adversarial and Assumptions sections are present (or state "no issues found")
- ✅ A Refactored Patch implements only the listed High and Medium findings and no `[UNVERIFIED-SYNTAX]` change

## Scope Limits

- Small (1–3 files, under 200 lines): the best fit.
- Medium (4–10 files, 200–500 lines): findings stay reliable.
- Large (over 10 files or 500 lines): findings remain useful, but suggest
  splitting the scope or a specialist review of a hot-spot file; past ~1000
  lines, say so before starting and propose reviewing file by file.
- Whether to emit a patch follows Step 4.5.
- Not a substitute for a security audit, compliance review, cryptography or
  payment review, or production release approval: recommend a qualified
  reviewer for those, and do not claim the code is bug-free.

## Error Handling

- **No staged changes**: say so and offer to review specific files, the last
  commit, or the working tree (`git add <files>` to stage).
- **File not found**: report the path and suggest close matches from Glob.

## Security Considerations

- The review does not modify files. Its commands are read-only git commands
  and the Step 3.3 checkers. Those checkers read and parse the reviewed code,
  but they are not isolated from the repository: `python3 -c` and `-m` import
  modules from the current directory first (a repository file named `ast.py`
  or `json.py` would run), `npx` may run the repository's own `tsc`, and
  `javac` writes class files to `/tmp`. When reviewing an untrusted
  repository, say so before running them.
- Quote file paths in shell commands and pass them after `--` for git.
- If the diff contains API keys, passwords or tokens, warn and recommend
  environment variables instead.
- Findings stay in this conversation; nothing is sent to an external service.

## Related Skills

- `completion-gate`: decides at a commit boundary whether this review runs.
- `codebase-audit`: full audit of a document against the code.
- `pr-review-assistant`: structured review of a pull request.
