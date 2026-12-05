# Session naming

Suggest a session name so the user can find the session again later.

- In Claude Code, give it as one ready-to-paste line: `/rename <name>`.
- In Codex, give the name and tell the user to run `/rename` and enter it.
- In other runtimes, give the name only, unless a rename command is
  confirmed for that runtime.
- Never edit session transcript files to rename a session.
- Suggest it in passing: do not stop or wait for the user's answer before
  continuing the task.

## When

- **Handoff start**: when the first user message asks to read a handoff file
  (for example `.claude/handoffs/*.md`), you MUST suggest a name in your first
  reply after reading it, then continue the task. When session-start resumes a
  handoff, suggest it right after the user confirms which handoff to resume.
  Take the type and topic from the handoff's task, not from the act of
  resuming it.
- **Wrap-up**: when the user says the session is ending ("結束", "收工",
  "done", "先這樣", "今天到這") or you write a handoff, you MUST suggest a name
  in that reply, before any next-steps list. An activity log written
  mid-session is not a wrap-up.
- Suggest at most once per wrap-up, even when several triggers fire.
- Skip when this conversation already shows the user renaming the session or
  declining a suggestion. You cannot see the current title otherwise, so do
  not assume one.

## Format

`<project> <type> <topic>`, separated by spaces.

- **project**: lowercase, the project the user will remember the work by,
  usually the repository name. In a git worktree, use the main repository's
  name, not the worktree folder. When the session runs in one folder but the
  work is about another project, use the other project.
- **type**: exactly one of `除錯`, `功能`, `審查`, `研究`, `交接`, `簡報`,
  `回覆`. Never invent a new type. If none fits, say so and ask the user
  which to use. Use `交接` only when the session's main work is the handoff
  itself.
- **topic**: concrete nouns the user would search for: PR or issue number,
  branch name, skill name, error symptom, or the person or team the work is
  for. Avoid words that fit almost any session, such as 問題 or 測試. For a
  line of work spread over several sessions, reuse the same keyword so one
  search lists them all.

Add one sentence on why you chose this project, type and topic.

## Examples

- `agent-skills 審查 scan-secrets trufflehog 版本檢查`
- `agent-skills 功能 session-preferences 命名模組`
- `web-app 除錯 #123 登入逾時`
