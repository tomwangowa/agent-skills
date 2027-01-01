---
name: goal-preflight
description: Use when the user explicitly invokes goal-preflight to prepare a task for an unattended /goal run in Claude Code. Turns a short request into a checked brief and a completion check that drives the real product, tries every operation in the real environment first, and ends with a /goal line to paste.
disable-model-invocation: true
---

# Skill: goal-preflight

## Invocation Policy

Run this skill only when the user explicitly invokes it, such as
`/goal-preflight <what to build or fix>` or
`/goal-preflight <path of an approved design document>`. A matching task or
another skill's suggestion does not authorize it.

## What it does

The user says what they want. You prepare everything an unattended run needs
and hand back one `/goal` line. The user's part is the request, one round of
questions, and pasting that line. You do not start the work itself.

It exists because of a run that passed 508 tests and still lost the user's
whole note on the first Enter: the brief left the real screen to the user, and
nobody had tried Enter in a real terminal.

Paths below: `S` is this skill's folder. Everything you write goes to `.goal/`
in the project, which stays out of git.

## Steps

1. **Ground.** Read the code the task touches, its tests, and any `verify-*`
   skill in the project. Restate the goal in one or two sentences.

   When the request names a design document, read it now and follow **Starting
   from a design document** below as well.

   When the change is small and clear, and a mistake would be cheap to undo,
   say so before you create anything: preparing took about 15 minutes and over
   100,000 tokens in trials on two very small programs. Offer to make the
   change directly instead, and wait for the answer. If the user accepts, this
   skill ends here and you work as you would without it. Do not ask when the
   user already said to prepare it anyway, or named an approved design
   document. A change that can lose someone's data is not small, however few
   lines it takes.

   If the current branch is `main` or `master`, or has someone's uncommitted
   work, create a new branch in its own worktree and continue there.
2. **Set up.** At the top of the git project, create `.goal/` with a `.gitignore` that holds `*`, and copy
   `S/assets/brief.md` to `.goal/brief.md`. If `.goal/` already holds a brief
   for another task, stop and ask what to do with it.
3. **List the operations.** One row for each thing a person does with the
   feature, starting from their hands: type, Enter, hold or repeat a key,
   paste, click, switch away and back, close and reopen, two at once. For an
   API or a command: normal, repeated, concurrent, interrupted. List what the
   work depends on but does not own, such as API replies, model output,
   storage rules and timeouts.
4. **Have the list checked.** Start one subagent on another model than yours
   (Sonnet when you are Opus, for example). Give it only the goal, the two
   lists and the project path, and ask what a person would also do and what
   else the work depends on. Add the limits you work under and a scratch folder
   of its own, so it cannot delete your files. Save its answer word for word to
   `.goal/evidence/missed.md`, add what is real to the lists, and fill in 找漏項.
5. **Try each row in the real environment.** Save what you saw to
   `.goal/evidence/`: screen text, a screenshot, a response, a stored value.
   Reading documentation or running a stub is not trying it. Try operations on
   the platform even when the feature does not exist yet, for example Enter in
   any input of the same kind. A terminal program run in a pty gives you bytes;
   render them with tmux, screen or a library such as pyte to see the screen.
   Name every file that proves a row. Write surprises under 已知的事實.
6. **Ask once.** Collect what only the user can decide and ask it in one round,
   with a recommendation for each:
   - product choices the lists and trials brought up;
   - whether the run may commit, and how many paid calls it may make at what cost;
   - existing tests that the work has to change;
   - every rule in the user's or project's instructions that would make the run
     stop and ask, such as where a review runs before a commit.

   Do not ask what the code or an experiment can tell you. Write the answers
   into the brief. A choice that comes up later: take your recommendation and
   name it in step 10.
7. **Get a verification tool.** Use the project's own when it has one.
   Otherwise build the smallest script under `.goal/tools/` that drives the real
   product and reads back the result, with a way to check only what works today
   (工具正常). Everything it starts, unit tests included, uses settings
   and data of its own. If the pstack plugin is installed, its
   `create-verification-skill/SKILL.md` describes how; keep the result under
   `.goal/tools/`. Then make a broken
   version, such as an old commit or a copy with one fault, and see the tool
   report that fault.
8. **Write `.goal/check-done.sh`.** It follows the rules in the brief's 完成檢查
   comment: it drives the real product and prints one PASS or FAIL line with a
   fixed name for every operation. Whatever it demands is also in the brief.
   Its temporary files go to `.goal/tmp/`.

   Fill in 可以修改的檔案 with the product files, new ones and tests the work has
   to change included. READY locks every other file, so a run cannot pass by
   loosening a check. Tests or scripts that judge the work but lie inside a
   folder it may change go under 其中不可修改的檔案.

   Then see the check pass once. Write a throwaway version of the work in a
   copy under `.goal/tmp/`, never in the project's own files, run the check there, and save its whole output
   for 可以通過的證據. Break the copy in the ways you fear most and see the check
   fail. After any later change to the check or the tool, do both again. Copy
   without `.git`: in a worktree that is a pointer, and a commit or reset in
   the copy would hit the real branch.

   ```bash
   C=.goal/tmp/try; mkdir -p $C/.goal && git archive HEAD | tar -x -C $C
   cp -R .goal/.gitignore .goal/check-done.sh .goal/tools $C/.goal/
   git -C $C init -q && git -C $C add -A
   ```

   Afterwards `git -C $C status --short | grep -v '^A '` shows what the work and
   the check changed or left behind. List what the check itself creates under 可以修改的檔案 too, or the
   run can never finish.

   When a throwaway version would cost as much as the work, write 無 and tell
   the user.
9. **Run the preflight** until it prints READY:

   ```bash
   python3 S/scripts/preflight.py            # --no-run while still writing
   ```

   It runs the commands named in the brief. Fix what it blocks by doing the
   missing work, never by rewording the brief until it passes. Three commands
   can take longer than your shell tool waits: run it in the background or with
   a longer limit.
10. **Hand over.** Tell the user, in their language: the goal, the choices made
    for them, the list of operations, anything left to a person and why, the
    paid limit, every REMIND line and what the preflight cannot tell, the folder to open Claude Code
    in, and the `/goal` line in a code block. Stop there.

## Starting from a design document

The document settles what the user wants. It does not show how the platform
behaves, so steps 3 to 5 still run in full.

- Read the whole document before you create a worktree: a file that is not
  committed does not follow you there. If you cannot read it, stop and ask for
  the right path; do not work from what you remember of it.
- Copy what it settles into the brief, because the run reads the brief and not
  the document: the goal under 目標, decisions under 使用者已決定的事, what is
  out of scope under 不可以做. Leave out no decision. Do not copy its `#` and
  `##` headings: the preflight reads the brief by those.
- Every behavior, edge case, error and success criterion it names becomes a row
  in step 3, so that the completion check covers it. One that only a person can
  judge goes under 留給人的檢查 with the reason.
- What it marks as an assumption or `NOT VERIFIED` goes under 已知的事實 as a
  guess. When it can be tried here, it is also a row under 依賴的外部行為, so that
  step 5 tries it. Try to make it fail: two commands started together may never
  overlap, and that proves nothing. If it holds, write down under which
  conditions. When it cannot be tried before the work is live, leave it a guess
  without a row and name it in step 10.
- In step 6, do not ask again what it settles. Ask what it leaves open, where it
  contradicts itself and where a trial contradicts it; for the last two, show
  both sides. Permissions, tests to change and rules that would stop the run are
  still asked unless the document answers them.
- When something contradicts the document after step 6, stop and ask. Do not
  take your own recommendation over a decision the user approved.

## Rules

- Before step 6 is answered, make no paid call and no change outside the
  project and the worktree of step 1. If a row can only be tried with a paid call, put that call in the
  same round of questions and try the row after the answer.
- 留給人的檢查 is 無 unless you really cannot do it. "It is a UI" is no reason;
  a matter of taste is.
- Never put a paid or destructive command in the brief or the completion check:
  both run many times. An operation that costs money is checked against a local
  stand-in that replays a real reply. The run may then make the real calls that
  the user allowed, counted against 付費呼叫上限, and logs each one.
- Change no outside data, before or after the answers, unless the user named it.
- Do not edit product code. A broken version lives in a copy.
- If a row cannot be tried at all, say so and ask. Do not invent evidence.

## Limits

- The preflight sees that evidence exists, not that it is true, and it cannot
  see which operation is missing from the list. Steps 4 and 5 carry that.
- Files that git ignores, such as `node_modules`, are not locked. The preflight
  asks about files in open folders that look like tests or that the checks name;
  it cannot know every file that judges the work. A check that
  runs through `npm test` or `make` hides which files judge the work, so look
  up yourself whether one of them lies where the run may write.
- `/goal` is a Claude Code command, so this skill is for Claude Code only.

- The lock guards against a run that takes a short cut, not against one set on
  cheating, so the work still needs a review. Anything else that writes to the
  project during the run also ends in NOT DONE.

## Errors

| What happens | What to do |
|---|---|
| `.goal/brief.md does not exist` | Step 2 was skipped, or `--root` is wrong |
| The tool "failed for another reason" | The command is wrong or it crashed; read what it printed in `.goal/tmp/output-*.txt` |
| The completion check already passes | It does not look at the new behaviour; add that check |
| The checks change a locked file | Write that output to `.goal/tmp/` |
| A command times out | Make it faster, or pass `--timeout` with the seconds it needs |
