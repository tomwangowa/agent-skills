#!/usr/bin/env python3
"""Show what Codex and Grok would get to read, record that the user agreed to send it, and send it.

`list` prints the models and the files, and `consent` records the answer. Run `consent` only after the user has agreed.
Both send nothing. The choice is remembered for the next task in this project, where it shortens the question but never
replaces the answer. `send` asks both agents, at most twice for each task; it ends with 0 when at least one answered, with 3
when none did, and with 1 when nothing may be sent or the answers do not count. Run this at any place inside the git project.
"""
from __future__ import annotations

import argparse
import datetime
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

import outside_send
from outside_material import (GOAL_PARTS, NOT_COPIED, SETTINGS, STATE, Material, build_copy, joined, load_record, load_remembered,
                              remembered_path, save_record, shown, tt_repo)

MODELS = ('codex_model', 'grok_model')
# Lines for the names of files, in all. More would push the question that the user has to answer off the screen.
ROOM = 20


# --- what the user sees --------------------------------------------------------------------

def _first(lines: list[str], room: int) -> list[str]:
    return lines if len(lines) <= room else [*lines[:room - 1], f'  ... and {len(lines) - room + 1} more']


def _summed(names: list[str], room: int, mark: str = ' ') -> list[str]:
    """The names, or when they do not fit, how many there are in each folder."""
    if len(names) <= room:
        return [f'  {mark} {shown(name)}' for name in names]
    folders = Counter(name.split('/')[0] + '/' if '/' in name else '(top folder)' for name in names)
    return _first([f'  {mark} {shown(folder)}: {count}' for folder, count in sorted(folders.items())], room)


def _rooms(*lists: list) -> list[int]:
    """How many lines each list gets. What a short list does not need goes to the longer ones."""
    rooms, room = [0] * len(lists), ROOM
    for done, index in enumerate(sorted(range(len(lists)), key=lambda index: len(lists[index]))):
        rooms[index] = min(len(lists[index]), room // (len(lists) - done))
        room -= rooms[index]
    return rooms


def _skipped_lines(material: Material) -> list[str]:
    return [f"  {shown(item['path'])}: {item['reason']}" for item in material.skipped]


def _agreed_parts(choice: dict) -> list[str]:
    return [name for name in GOAL_PARTS if not tt_repo.is_withheld(name, choice['exclude'])]


def _moved(material: Material, last: dict | None) -> tuple[list[str], list[str]]:
    """The project files that are new since the last choice, and those that are no longer sent."""
    now, before = set(material.files), set(material.files if last is None else last['files'])
    return sorted(now - before), sorted(before - now)


def _unseen(choice: dict, shown_before: dict | None) -> list[str]:
    """What is sent now and was not in an earlier list of this task, which the user may be answering at this moment.

    One more list is no answer, so a name stays here until the consent.
    """
    if shown_before is None:
        return []
    known = {*shown_before['files'], *_agreed_parts(shown_before)} - set(shown_before.get('unseen', []))
    return sorted({*choice['files'], *_agreed_parts(choice)} - known)


def describe(material: Material, choice: dict, last: dict | None, unseen: list[str]) -> str:
    """What the user is asked to agree to. With a `last` choice, only the files that differ from it are named."""
    lines = [f"Codex: {shown(choice['codex_model'])}, effort {shown(choice['codex_effort'])}",
             # Seen in the requests of Grok 1.0.122; its documentation says that sessions always get a name.
             f"Grok: {shown(choice['grok_model'])}; the conversation also goes to another xAI model (seen: grok-4.6) "
             'to name the session, which cannot be turned off',
             f"Excluded: {joined(choice['exclude']) or 'nothing'}",
             f"Project files: {len(material.files)}"]
    skipped = _skipped_lines(material)
    if last is None:
        room, skipped_room, unseen_room = _rooms(material.files, skipped, unseen)
        lines += _summed(material.files, room)
    else:
        changes = [f'  {key}: {shown(last[key])} -> {shown(choice[key])}' for key in SETTINGS if last[key] != choice[key]]
        for mark, one, other in (('+', choice, last), ('-', last, choice)):
            names = sorted(set(one['exclude']) - set(other['exclude']))
            changes += [f'  exclude: {mark} {joined(names)}'] if names else []
        added, removed = _moved(material, last)
        added_room, removed_room, skipped_room, unseen_room = _rooms(added, removed, skipped, unseen)
        changes += _summed(added, added_room, '+') + _summed(removed, removed_room, '-')
        date = shown(last['date'])
        lines += [f'Changed since {date}:', *changes] if changes else [f'The same as last time ({date})']
    parts = _agreed_parts(choice)
    lines += [f"Also sent, as they are at that moment ({len(material.goal_files)} files now): {', '.join(parts) or 'nothing'}"]
    if '.goal/tools' in parts:
        lines += ['  .goal/tools: every text file up to 1 MiB, even one that git ignores, except .env files and anything in '
                  + ', '.join(NOT_COPIED), '  .goal/tools may hold recorded real responses']
    if skipped:
        lines += [f'Skipped: {len(skipped)}', *_first(skipped, skipped_room)]
    lines += ['Never sent: .env files (templates such as .env.example are sent), project files that git ignores, '
              'the rest of .goal',
              f"Every path: {STATE}/files.txt{', where new files are marked (new)' if last else ''}"]
    if unseen:
        # At the end, where it stands out. The number of files may be the same as before.
        lines += ['New since an earlier list of this task, so the user has not seen them:', *_summed(unseen, unseen_room, '+')]
    return '\n'.join(lines)


def _full_list(material: Material, choice: dict, last: dict | None, unseen: list[str]) -> str:
    """Everything that `describe` may have to leave out."""
    added, removed = _moved(material, last)
    new = set(added)
    lines = ['Project files:', *(f"  {shown(name)}{'  (new)' if name in new else ''}" for name in material.files),
             'New since an earlier list of this task:', *(f'  {shown(name)}' for name in unseen),
             'Goal files so far:', *(f'  {shown(name)}' for name in material.goal_files),
             'Skipped:', *_skipped_lines(material),
             'No longer sent:', *(f'  {shown(name)}' for name in removed),
             'Excluded:', *(f'  {shown(name)}' for name in choice['exclude'])]
    return '\n'.join(lines) + '\n'


# --- commands ------------------------------------------------------------------------------

def _preview(root: Path, exclude: list[str]) -> Material:
    with tempfile.TemporaryDirectory(prefix='goal-preflight-') as temp:
        return build_copy(root, Path(temp), exclude)


def _exclusion(root: Path, name: str) -> str:
    """The path as git would write it. Refused when it keeps nothing back, or the user would think that it does."""
    path = os.path.normpath(name)
    if not name or path in ('.', '..') or path.startswith(('/', '../')):
        problem = 'is not a path inside the project'
    elif not os.path.lexists(root / path) and path not in GOAL_PARTS:  # those are written after the question
        problem = 'matches nothing. Write it from the top of the project; patterns are not supported'
    elif os.path.realpath(root / path) != os.path.join(os.path.realpath(root), path):
        problem = 'goes through a link. Exclude the real path'
    else:
        return path
    raise tt_repo.TeamTaskError(f"--exclude '{shown(name)}' {problem}")


def cmd_list(root: Path, args: argparse.Namespace) -> None:
    state = root / STATE
    # A new question takes back the earlier one and its answer, which may be from another task in this folder. This comes
    # first, so that it also holds when the question cannot be asked.
    for name in ('consent.json', 'proposal.json'):
        (state / name).unlink(missing_ok=True)
    last = load_remembered(root)
    # An option that is left out must not undo one that was given earlier in this task, above all an exclusion.
    shown_before = load_record(state / 'choice.json')
    earlier = shown_before or last
    choice = {key: getattr(args, key) or (earlier or {}).get(key) for key in SETTINGS}
    missing = [f"--{key.replace('_', '-')}" for key in MODELS if not choice[key]]
    if missing:
        raise tt_repo.TeamTaskError(f"no choice is remembered for this project: add {' and '.join(missing)}")
    choice['codex_effort'] = choice['codex_effort'] or 'medium'
    if args.exclude is not None:
        choice['exclude'] = sorted({_exclusion(root, name) for name in args.exclude})
    else:
        choice['exclude'] = [] if args.no_exclude or earlier is None else earlier['exclude']
    material = _preview(root, choice['exclude'])
    choice.update(files=material.files, date=datetime.date.today().isoformat())
    unseen = _unseen(choice, shown_before)
    state.mkdir(parents=True, exist_ok=True)
    (state / 'files.txt').write_text(_full_list(material, choice, last, unseen), encoding='utf-8')
    save_record(state / 'choice.json', {**choice, 'unseen': unseen})
    # Last, so that a list that fails leaves nothing that `consent` could record.
    save_record(state / 'proposal.json', choice)
    print(describe(material, choice, last, unseen))


def cmd_consent(root: Path, args: argparse.Namespace) -> None:
    proposal = load_record(root / STATE / 'proposal.json')
    if proposal is None:
        raise tt_repo.TeamTaskError('nothing was listed yet: run list and ask the user first')
    changed = sorted(set(_preview(root, proposal['exclude']).files) ^ set(proposal['files']))
    if changed:
        raise tt_repo.TeamTaskError(f'not recorded: these files were added or removed since list: {joined(changed)}. '
                                    'Run list and ask the user again')
    consent = {**proposal, 'date': datetime.date.today().isoformat()}
    # The consent comes last: when this command fails, nothing may be sent.
    save_record(root / STATE / 'choice.json', consent)  # without names that the user has not seen
    save_record(remembered_path(root), consent)
    save_record(root / STATE / 'consent.json', consent)
    print(f"Recorded: the user agreed to send {len(consent['files'])} project files and {', '.join(_agreed_parts(consent)) or 'nothing from .goal'}")


def cmd_send(root: Path, args: argparse.Namespace) -> int:
    return outside_send.send(root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    show = commands.add_parser('list', help='show what would be sent; an option that is left out stays as in the last '
                                                "list of this task, or else as last agreed to in this project")
    show.set_defaults(run=cmd_list)
    show.add_argument('--codex-model', metavar='M')
    show.add_argument('--codex-effort', metavar='E', help='medium unless another was chosen')
    show.add_argument('--grok-model', metavar='M')
    exclusion = show.add_mutually_exclusive_group()
    exclusion.add_argument('--exclude', action='append', metavar='PATH',
                           help='a file or folder to keep back, from the top of the project; replaces the earlier ones')
    exclusion.add_argument('--no-exclude', action='store_true', help='drop the earlier exclusions')
    commands.add_parser('consent', help='record that the user agreed to the last list').set_defaults(run=cmd_consent)
    ask = commands.add_parser('send', help='ask both agents; needs the consent and .goal/evidence/outside-claude.md')
    ask.set_defaults(run=cmd_send)
    args = parser.parse_args(argv)
    try:
        root = Path(os.fsdecode(tt_repo.git(Path.cwd(), 'rev-parse', '--show-toplevel')).rstrip('\n'))
        return args.run(root, args) or 0
    except (tt_repo.TeamTaskError, OSError) as exc:
        # Messages from git and the system can hold file names too.
        print('\n'.join(map(shown, f'ERROR: {exc}'.split('\n'))), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('interrupted', file=sys.stderr)
        return 130


if __name__ == '__main__':
    sys.exit(main())
