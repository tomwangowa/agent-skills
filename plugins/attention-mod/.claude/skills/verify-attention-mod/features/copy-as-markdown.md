# Copy as Markdown

Haiku lays the note out, a program checks that no line was lost, changed or added, and the result goes to the clipboard. When the check fails, the note itself is copied.

## Sub-features

- `copy-layout`: a full layout is copied and `已複製 Markdown` is shown, also when haiku wrote `2\*3\*4` for `2*3*4`.
- `copy-plain`: a reply that loses a line or checks a box copies the note itself and shows `已複製原文`.
- `copy-private`: the note is sent only when the button is pressed, once per press.

## How to get to it (user POV)

- Page 4 with a note in it: `[ 複製為 Markdown ]`.

## Driving it with verify.py

Preconditions: a stored note.

- **With replies of the script.** `V run copy`. Every line says `PASS copy: ...`.
- **With the real haiku.** `V real-haiku`, after the person has agreed to this run. It prints the reply and the tokens it took. `--note FILE` sends another sample note.

## Gotchas

- Two clicks in quick succession select the word under them and copy that. `term.click()` waits in between.
- Haiku 5.5 thinks even when the request does not ask for it, and that counts towards the output limit. The stand-in API therefore reports the tokens a real reply took.
