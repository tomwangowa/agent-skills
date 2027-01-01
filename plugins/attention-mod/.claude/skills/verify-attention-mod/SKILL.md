---
name: verify-attention-mod
description: Drives the attention-mod plugin in real Claude Code sessions (panel, Quick Notes, conflicts, copy as Markdown, themes, side dock) and reports what held, with the screens as proof. Use after changing hooks/ in plugins/attention-mod, before claiming that a change works or committing it, and to reproduce a bug someone saw on screen. The plugin's own test kit does not behave like a terminal, so passing tests are not enough.
---

# Verify attention-mod

`claude plugin test` stubs the host. A real terminal does things the stub does not: it empties an input on Enter, and
haiku spends tokens on thinking. Both broke Quick Notes while more than 500 tests passed. This skill runs the plugin in
the real `claude` command and reads the screen back.

Run everything from the plugin's folder (`plugins/attention-mod`). Below, `V` stands for
`.claude/skills/verify-attention-mod/scripts/verify.py`.

## Launch

Nothing to start by hand. Each check makes a world of its own in the temp directory: Claude Code settings, plugin
store, a git project with a second worktree, and an API on this machine. It starts `claude --plugin-dir` there in a
pseudo-terminal. It needs `claude`, `git` and `uv`; `uv` fetches `pexpect` and `pyte` on the first run.

## Doctor

    V doctor

Prints the Claude Code version, the plugin folder and its version, and `ready`, or what is missing.

## Drive

    V run                       # all checks, four at a time, about a minute
    V run edit share            # some of them
    V run edit --plugin DIR     # another copy, such as an older version

| Check | Covers |
| --- | --- |
| `edit`, `enter`, `repeat` | [Write a note](features/write-a-note.md) |
| `share` | [Share a note between sessions](features/share-a-note.md) |
| `copy` | [Copy as Markdown](features/copy-as-markdown.md) |
| `pages`, `dock` | [Pages, themes and placement](features/pages-and-themes.md) |

The features folder says what each one promises and what is not covered yet: read [its index](features/README.md)
before adding a check. A new user-visible behaviour gets a check here in the same change.

`V real-haiku` presses the copy button once with the reply of the real model, under the person's own login. **It costs
money and sends the sample note out. Ask the person before every run, also when an earlier run was approved.**

## Evidence

The last lines name a folder with the screen and the store after each step, and the last screen of every session. Read
the screens of whatever you changed: a check only sees what it looks for. A run counts when it ends in `ALL PASS` with
exit code 0. `NOTE` lines are not failures, but report them.

Prove a new check can fail: run it on a version without the change.

    mkdir -p "$TMPDIR/old" && git archive <commit> . | tar -x -C "$TMPDIR/old"
    V run edit --plugin "$TMPDIR/old"

Known bad: `e9f08ec` fails `edit`, `enter`, `repeat` and `copy`; `bbd4a6b` fails `copy`; `8574ba1` fails `share`.

A fault that depends on timing needs many tries, at the pace of a person and of a held key. Two fixes for Enter passed
`edit` and still lost whole notes. After a change to the note's field, run `V run enter repeat` twice.

## Cleanup

Each check ends its own sessions and removes its world, also after a failure. The evidence stays until you delete it.
Do not stop `claude` processes by name: the person's own sessions have the same one.

## Limits

- The screen is read as text and colours. Whether it looks good is for the person to say.
- The clipboard command is replaced, so the person's clipboard is left alone and the real one is not covered.
- The API is a stand-in, so replies are what the script makes them. Only `real-haiku` says anything about haiku.
- macOS only so far.
