# Lesson project detection: main repository name and multi-project lessons

## Problem

`lesson.py` names the current project after the folder that
`git rev-parse --show-toplevel` returns. Inside a git worktree that folder is
the worktree folder (for example `story-matcher-v3-jev`), not the main
repository (`scam-intent-ai`). As a result:

- Project lessons tagged with the main repository name do not load in its
  worktrees.
- Some lessons were tagged with worktree folder names, so they load in only
  one worktree.
- A lesson that applies to several repositories (the Qbit lessons are used in
  `Omni-Desktop-Platform`, `qbit-lab` and `Qbit`) has to stay global, which
  loads it in every session.

## Decisions

1. **Project name.** Run
   `git rev-parse --path-format=absolute --git-common-dir`. When the result
   is an absolute path to a folder named `.git`, the project is that
   folder's parent (the main repository, also inside worktrees). Otherwise
   the old `--show-toplevel` folder name is used. This fallback covers
   submodules, worktrees of a bare repository such as `x.git` (they still
   get the worktree folder name), and git before 2.31. That git echoes the
   unknown `--path-format` on stdout and exits 0, and output with several
   lines or a leading `-` is ignored. Without a work tree, the current
   folder name is used, as before.
2. **Several projects per lesson.** The existing `project` field accepts a
   comma-separated list: `project: "Omni-Desktop-Platform, qbit-lab, Qbit"`.
   A lesson matches when the current project is any name in the list.
3. **Case.** Names are compared in lower case. Files keep the original
   spelling.
4. **`add` and `migrate`.** Both split the list and trim each name. They
   reject an empty name (`"a,,b"` or a trailing comma) and write the list
   back as `a, b`.
5. **Scanning existing files.** A project lesson needs at least one non-empty
   name. This is looser than `add`, so existing files stay parsable.
6. **`list`.** It shows the full project string. `--project X` matches any
   name in the list, ignoring case.
7. **Hook.** `session_start_hook.py` is unchanged. It calls `digest`, which
   calls `detect_project()`. Claude Code and Codex share the script.

## Data change after release

This is a one-off edit of lesson files in place, with no new subcommand. The
file name, `created` date and body stay the same, so the digest order does not
change.

| Lesson file | New `scope` / `project` |
| --- | --- |
| 2026-10-25-cross-check-review-status.md | project / scam-intent-ai |
| 2026-10-25-separate-candidate-and-stage-labels.md | project / scam-intent-ai |
| 2026-11-09-count-refusals-no-raw-cut.md | project / scam-intent-ai |
| 2026-11-09-filter-profile-ids-before-printing.md | project / scam-intent-ai |
| 2026-12-03-qbit-lock-before-asking.md | project / Omni-Desktop-Platform, qbit-lab, Qbit |
| 2026-12-03-vncdotool-key-names.md | project / Omni-Desktop-Platform, qbit-lab, Qbit |
| 2026-12-06-qbit-pass-vs-issue-expected.md | project / Omni-Desktop-Platform, qbit-lab, Qbit |
| 2026-12-02-vm-no-hard-stop-during-boot.md | project / Omni-Desktop-Platform, qbit-lab, Qbit |
| 2026-12-01-trace-button-from-screen-down.md | project / Omni-Desktop-Platform, qbit-lab |

Steps:

1. Copy the nine files to a backup folder outside the synced vault.
2. Rewrite only the `scope` and `project` lines.
3. Run `list`. It must report zero unparsable files and zero conflict copies.
4. Run `digest --project` for each affected project and confirm the expected
   lessons load.

Global lessons go from 43 to 38.

## Tests (`lesson/tests/test_lesson.sh`)

- A linked worktree of `my-app` in a folder named `feature-x`, and a subfolder
  of it, load `my-app` lessons and do not load `feature-x` lessons.
- A fake `git` that echoes `--path-format` (as git before 2.31 does) still
  yields `my-app` from a subfolder.
- Git fixtures ignore host git config (`GIT_CONFIG_GLOBAL=/dev/null`,
  `GIT_CONFIG_NOSYSTEM=1`).
- A submodule falls back to its own folder name.
- A lesson with `project: "a, my-app"` loads in `my-app`, and `MY-APP`
  matches `my-app`.
- `list --project` matches any name in the list.
- `add` with `"a,,b"`, `"a,"` or a JSON array as `project` exits 2. `add` with `" a ,b "` writes
  `a, b`.
- The existing tests still pass, including single-name projects and
  non-git folders.

## Release

- `work-journal` 0.3.1 → 0.3.2, with regenerated plugin copies.
- Bilingual release notes.
- `lesson/SKILL.md` describes the main-repository rule and the comma list.

## Out of scope

- A session started in a non-git parent folder such as `~/Development` still
  gets no project lessons.
- No `retag` subcommand.
- The `status-code-collision-search` lesson stays global.

## Not verified

- The project lists for the Qbit lessons come from where sessions were
  started. Usage could not be counted per lesson, because these lessons appear
  in every session's digest.
