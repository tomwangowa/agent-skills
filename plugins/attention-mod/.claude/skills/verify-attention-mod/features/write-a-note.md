# Write a note

One plain text per project, kept between sessions. It saves itself; there is no save button.

## Sub-features

- `note-save`: a note left alone for a second is stored.
- `note-enter`: Enter stores at once and the text stays in the field.
- `note-repeat`: Enter held down or pressed twice changes nothing.
- `note-continue`: typing on after Enter adds to the note, at any moment after it.
- `note-clear`: an emptied note is removed from the store.

## How to get to it (user POV)

- `/attention 4`, or `4` or a click on `Notes` while the panel has the keyboard. Then click the field.

## Driving it with verify.py

Preconditions: none.

- **Each step once.** `V run edit`. Every line says `PASS edit: ...`.
- **Enter at random moments.** `V run enter` presses it 140 times between letters and compares the whole text. `V run repeat` holds it, doubles it, and sends letters right behind it.
- **By hand in a script.** `term.open_notes()`, `term.focus_note()`, `term.keys("text")`. The store holds the text within three seconds.

## Gotchas

- The terminal empties a field on Enter and tells the plugin nothing, so the plugin takes the key first (`ui.key`). The test kit raises no such key and keeps the text, so only these checks notice.
- Keys that the host reads in one go are not offered to the plugin. `term.keys("a\r\rb")` makes such a burst.
- The host may draw only the last of two drawings that follow each other closely. A field that is drawn empty for too short a time is not filled again.
- A click puts the cursor where it lands. `focus_note()` presses End afterwards.
- `讀取失敗` right after opening means git took longer than the plugin waits, usually on a busy machine. `open_notes()` presses `重試` and leaves a `NOTE` line.
