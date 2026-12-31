# Share a note between sessions

Sessions in any worktree of one repository show the same note. When two change it at once, both texts are kept until the person picks one.

## Sub-features

- `share-follow`: a saved text shows in the other session within two seconds.
- `share-conflict`: both texts and both buttons are shown, and both are stored.
- `share-later`: after `/exit` without a choice, the next session asks again.
- `share-pick`: the picked text is the only one left, and the other session shows it.

## How to get to it (user POV)

- Open page 4 in two sessions of one repository.

## Driving it with verify.py

Preconditions: two sessions, one in `world.project` and one in `world.worktree`.

- **All of it.** `V run share`. Every line says `PASS share: ...`.
- **Make a conflict.** Send keys to both sessions before either has saved. Which one is asked differs from run to run.

## Gotchas

- A session reads the shared note only while page 4 is on its screen.
- `/exit` has to be typed at the prompt: `term.leave()` leaves the panel first.
- `採用另一份` is not pressed here, only in the plugin's tests.
