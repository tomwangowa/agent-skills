# What to verify in attention-mod

The maintained list of what a person can do with the plugin and what proves that it works. Start here before driving it.

## Start state

- A world made by `scripts/world.py`: empty store, theme `dark`, one project on `main` and a worktree on `other`.
- Never drive a session that this run did not start.

## Conventions

- `term.open_notes()` types `/attention 4` as a person does. `term.click(text)` clicks what is on the screen.
- Wait for something on the screen or in the store with `term.until(...)`, not for a fixed time.
- Prove a saved note twice: on the screen, and in the store with `world.notes()`.
- Keep a screen with `report.shot(term, name)` for every step worth looking at.

## Features

- [Write a note](write-a-note.md)
- [Share a note between sessions](share-a-note.md)
- [Copy as Markdown](copy-as-markdown.md)
- [Pages, themes and placement](pages-and-themes.md)

## Not driven yet

- Page 1 and 2 beyond opening them: goal, activity, tools, waiting for an answer, usage. These need a turn of the model,
  so the stand-in API has to answer with tool calls first.
- Folding the panel, the native ✕, the feedback form, `/clear` and `/resume`.
- Claude Desktop, Linux, Windows.
