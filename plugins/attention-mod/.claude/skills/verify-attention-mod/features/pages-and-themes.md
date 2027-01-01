# Pages, themes and placement

Four pages with a tab each. The theme picked on page 3 colours the others. The panel sits above the prompt, or beside the chat in a wide full-screen terminal.

## Sub-features

- `page-keys`: `1` to `4` open the pages while the panel has the keyboard.
- `page-narrow`: all four tabs fit in 52 columns.
- `theme-apply`: applying a theme returns to page 3 and recolours the title of page 4.
- `place-dock`: with `tui: fullscreen` and 170 columns the panel is on the right, and a note can be written there.

## How to get to it (user POV)

- `/attention`, or `/attention 1` to `/attention 4`. A click on the panel gives it the keyboard.

## Driving it with verify.py

Preconditions: none. The world sets `tui` for `dock`.

- **Pages and theme.** `V run pages`. Every line says `PASS pages: ...`.
- **Beside the chat.** `V run dock`. Every line says `PASS dock: ...`.

## Gotchas

- Applying a theme writes the settings and reloads the plugin; wait for `● Theme` again.
- The buttons on page 3 are named after the background, such as `套用到深色`.
