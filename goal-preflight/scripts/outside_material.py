"""What may be sent to Codex and Grok, and what the user agreed to.

`outside_check.py` shows it and asks; `outside_send.py` sends it.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

TEAM_TASK = Path(__file__).resolve().parents[2] / 'team-task/scripts'
sys.path.insert(0, str(TEAM_TASK))
try:
    import tt_repo
except ImportError as exc:
    sys.exit(f'outside check is not available: {exc}, looked in {TEAM_TASK}')

GOAL_PARTS = ('.goal/brief.md', '.goal/check-done.sh', '.goal/tools')
STATE = '.goal/outside'
SETTINGS = ('codex_model', 'codex_effort', 'grok_model')
# Git keeps these out of the project files, but it does not judge .goal/tools, which is ignored as a whole.
# A .git folder holds addresses, names and emails.
NOT_COPIED = {'.git': 'git data', **dict.fromkeys(('node_modules', '__pycache__', '.venv', 'venv'), 'installed or generated')}


@dataclass
class Material:
    files: list[str]
    goal_files: list[str]
    skipped: list[dict]


# --- names in messages ---------------------------------------------------------------------

def shown(text: str) -> str:
    """A name without the characters that could move the cursor, hide text or start a line of their own."""
    return ''.join(c if c.isprintable() else c.encode('unicode_escape').decode('ascii') for c in text)


def joined(names: list[str]) -> str:
    return ', '.join(map(shown, names[:20])) + (f' and {len(names) - 20} more' if len(names) > 20 else '')


# --- what is sent --------------------------------------------------------------------------

def goal_names(root: Path, exclude: list[str]) -> tuple[list[str], list[dict]]:
    """Every file in the three parts that may be looked at, and what is skipped because of its name.

    A link is one entry, because what lies behind it is not part of the task.
    """
    names, skipped, left = [], [], ['.goal'] if (root / '.goal').is_symlink() else list(GOAL_PARTS)
    for name in left:
        path = root / name
        if tt_repo.is_withheld(name, exclude):
            continue
        if path.name.casefold() in NOT_COPIED:
            skipped.append({'path': name, 'reason': NOT_COPIED[path.name.casefold()]})
        elif path.is_symlink() or path.is_file():
            names.append(name)
        elif path.is_dir():
            left += [f'{name}/{child}' for child in sorted(os.listdir(path))]
    return names, skipped


def _repositories(root: Path, dest: Path, exclude: list[str]) -> list[dict]:
    """Submodules and nested repositories. Git names only their folder, so nothing in them was copied."""
    return [{'path': name.rstrip('/'), 'reason': 'a repository of its own'} for name in tt_repo._entries(root)
            if (root / name).is_dir() and not (root / name).is_symlink()
            # A tracked file that became a folder looks the same to git, but the files in it were copied.
            and not (dest / name).exists() and not tt_repo.is_withheld(name, exclude)]


def build_copy(root: Path, dest: Path, exclude: list[str]) -> Material:
    """Fill the empty folder `dest` with everything that may be sent, and tell what that is.

    The preview and the sending both use this, so that the user agrees to what is really sent.
    """
    root, dest = Path(root), Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise tt_repo.TeamTaskError(f'the folder for the copy is not empty: {shown(str(dest))}')
    # Git may track files in .goal, but only the three parts may leave it.
    outside_goal = [*exclude, '.goal']
    skipped = tt_repo.make_copy(root, dest, outside_goal) + _repositories(root, dest, outside_goal)
    files = sorted(path.relative_to(dest).as_posix() for path in dest.rglob('*') if path.is_file())
    goal_files = []
    names, unwanted = goal_names(root, exclude)
    skipped += unwanted
    for name in names:
        reason = tt_repo._skip_reason(root / name)
        if reason:
            skipped.append({'path': name, 'reason': reason})
            continue
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        (dest / name).write_bytes((root / name).read_bytes())
        goal_files.append(name)
    return Material(files, goal_files, skipped)


def refuse_incomplete_task(material: Material, exclude: list[str]) -> None:
    """Without the task and the check there is nothing to judge, and the call would be wasted."""
    reasons = {item['path']: item['reason'] for item in material.skipped}
    missing = []
    for name in GOAL_PARTS[:2]:
        if name not in material.goal_files:
            reason = 'excluded by the user' if tt_repo.is_withheld(name, exclude) else (
                reasons.get(name) or reasons.get('.goal') or 'no such file')
            missing.append(f'{name}: {reason}')
    if missing:
        raise tt_repo.TeamTaskError(f"nothing was sent, because the agents need these files: {'; '.join(missing)}")


def _kept_back(root: Path, exclude: list[str]) -> list[str]:
    """Every .env file and everything under an excluded path. Git would not name what it ignores or what is in a submodule."""
    found = []
    for folder, children, files in os.walk(root):
        children[:] = [name for name in children if name != '.git']
        found += [name for file in files if tt_repo.is_withheld(name := os.path.relpath(os.path.join(folder, file), root), exclude)
                  and os.path.isfile(root / name) and not os.path.islink(root / name)]
    return sorted(found)


def refuse_kept_back_content(root: Path, copy: Path, material: Material, exclude: list[str]) -> None:
    """Refuse when a tool for the check is a plain copy of a file that is kept back. The user agreed to .goal by name only.

    tt_repo.withheld_hashes is no help here: it passes content that a project file has too.
    """
    sent = {content: name for name in material.goal_files if (content := (copy / name).read_bytes()).strip()}
    sizes = set(map(len, sent))
    for name in _kept_back(root, exclude):
        # By size first, because data that is kept back can be large.
        if (root / name).stat().st_size in sizes and (content := (root / name).read_bytes()) in sent:
            raise tt_repo.TeamTaskError(f'nothing was sent: {shown(sent[content])} has the content of {shown(name)}, '
                                        'which is kept back')


# --- records -------------------------------------------------------------------------------

def load_record(path: Path) -> dict | None:
    """A proposal, a consent or the remembered choice; None when it is missing or cannot be used."""
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None

    def is_list(key: str) -> bool:
        return isinstance(value.get(key), list) and all(isinstance(item, str) for item in value[key])
    usable = (isinstance(value, dict) and all(isinstance(value.get(key), str) for key in (*SETTINGS, 'date'))
              and is_list('exclude') and is_list('files') and ('unseen' not in value or is_list('unseen')))
    return value if usable else None


def save_record(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Worktrees share one of these files, so a reader must never see half of it, nor two writers the same draft.
    draft = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    # Half a character pair, from a file name or a model, cannot be written as it is. As an escape it is still the same JSON.
    draft.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', errors='backslashreplace')
    os.replace(draft, path)


def remembered_path(root: Path) -> Path:
    """In the folder that all worktrees share, because every task may have a worktree of its own."""
    raw = tt_repo.git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    return Path(os.fsdecode(raw).rstrip('\n')) / 'goal-preflight/outside.json'


def load_remembered(root: Path) -> dict | None:
    return load_record(remembered_path(root))


def load_consent(root: Path) -> dict:
    consent = load_record(Path(root) / STATE / 'consent.json')
    if consent is None:
        raise tt_repo.TeamTaskError('the user has not agreed to send anything for this task: run list, ask, then run consent')
    return consent


def require_consent(root: Path, material: Material) -> dict:
    """The consent, if it covers `material`: no new project file, and no .goal file that the user excluded.

    Changed content and new .goal files are fine: the user agreed to those by name, before they were finished.
    """
    consent = load_consent(root)
    added = sorted(set(material.files) - set(consent['files']))
    if added:
        raise tt_repo.TeamTaskError(f'the user has not agreed to send these new files: {joined(added)}. '
                                    'Run list, ask again, then run consent')
    excluded = [name for name in material.goal_files if tt_repo.is_withheld(name, consent['exclude'])]
    if excluded:
        raise tt_repo.TeamTaskError(f'the copy holds files that the user excluded: {joined(excluded)}')
    return consent
