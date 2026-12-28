"""Git side of team-task: decide what may be sent, copy it, diff it, fingerprint it, scan it."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path

EXIT_GATE, EXIT_SECRET, EXIT_TESTS, EXIT_AGENT = 2, 3, 4, 5
MAX_FILE_BYTES = 1024 * 1024
SCANNER = (Path(__file__).resolve().parents[2]
           / 'secure-ai-development-gate/scripts/scan-secrets.sh')
# Scanners skip a file whose first bytes look like a PDF, an archive and so on, and report success.
# The deepest such mark (a disc image) lies at byte 32769, so this padding moves all of them away.
_SCAN_PADDING = b'\n' * 40_000
_ENV_TEMPLATES = ('.env.example', '.env.sample', '.env.template')


class TeamTaskError(Exception):
    def __init__(self, message: str, code: int = EXIT_GATE):
        super().__init__(message)
        self.code = code


def git(root: Path, *args: str, stdin: bytes | None = None, env: dict | None = None) -> bytes:
    # Optional locks are off so that reading the state never rewrites the user's index.
    full_env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', **(env or {})}
    done = subprocess.run(['git', '-C', str(root), '-c', 'core.quotepath=off', *args],
                          input=stdin, capture_output=True, env=full_env)
    if done.returncode:
        detail = done.stderr.decode('utf-8', 'replace').strip().splitlines()
        name = args[2] if args[0] == '-c' else args[0]
        raise TeamTaskError(f"git {name} failed: {detail[-1] if detail else 'no output'}")
    return done.stdout


def _split(raw: bytes) -> list[str]:
    return [os.fsdecode(name) for name in raw.split(b'\0') if name]


def _entries(root: Path) -> list[str]:
    """Tracked plus untracked-but-not-ignored paths that exist on disk.

    A submodule or a nested repository is one entry; Git ends the untracked kind with a slash.
    """
    names = _split(git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard'))
    linked: dict[Path, bool] = {Path('.'): False}

    def through_link(folder: Path) -> bool:
        # A tracked folder may have become a link; what lies behind it is not this project.
        if folder not in linked:
            linked[folder] = (Path(root) / folder).is_symlink() or through_link(folder.parent)
        return linked[folder]
    return [name for name in sorted(set(names))
            if not through_link(Path(name).parent) and os.path.lexists(Path(root) / name)]


def _listed(root: Path) -> list[str]:
    return [name for name in _entries(root)
            if (Path(root) / name).is_symlink() or (Path(root) / name).is_file()]


def _fold(name: str) -> str:
    # macOS file systems ignore case and Unicode form, so an exclusion has to as well.
    return unicodedata.normalize('NFC', name).casefold()


def _is_env_name(part: str) -> bool:
    part = part.lower()
    return part not in _ENV_TEMPLATES and (
        part.startswith('.env') or part.endswith('.env') or '.env.' in part)


def is_withheld(name: str, exclude: list[str]) -> bool:
    if any(_is_env_name(part) for part in name.split('/')):
        return True
    folded = _fold(name)
    for entry in exclude:
        prefix = _fold(os.path.normpath(entry))
        if folded == prefix or folded.startswith(prefix + '/'):
            return True
    return False


def list_files(root: Path, exclude: list[str]) -> list[str]:
    return [name for name in _listed(root) if not is_withheld(name, exclude)]


def _skip_reason(path: Path) -> str | None:
    if path.is_symlink():
        return 'symlink'
    if path.stat().st_size > MAX_FILE_BYTES:
        return 'over 1 MiB'
    data = path.read_bytes()
    try:
        data.decode('utf-8')
    except UnicodeDecodeError:
        return 'not UTF-8 text'
    return None


def _unsendable_blobs(root: Path, tree: dict[str, str], names: set[str]) -> set[str]:
    """Which of these paths hold content in the base commit that is too large or not text."""
    found = set()
    for name in names & set(tree):
        mode, kind, oid = tree[name].split()
        if kind != 'blob':
            continue
        if int(git(root, 'cat-file', '-s', oid)) > MAX_FILE_BYTES:
            found.add(name)
            continue
        try:
            git(root, 'cat-file', 'blob', oid).decode('utf-8')
        except UnicodeDecodeError:
            found.add(name)
    return found


def make_copy(root: Path, dest: Path, exclude: list[str]) -> list[dict]:
    skipped = []
    Path(dest).mkdir(parents=True, exist_ok=True)
    for name in list_files(root, exclude):
        source = Path(root) / name
        reason = _skip_reason(source)
        if reason:
            skipped.append({'path': name, 'reason': reason})
            continue
        target = Path(dest) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    return skipped


def review_diff(root: Path, base: str, exclude: list[str]) -> tuple[bytes, list[str]]:
    """Diff the working tree against base through a throwaway index and object store.

    The index starts as base and only sendable paths are updated, so a withheld path is
    identical on both sides and cannot show up in the diff. Also return the paths that changed
    but are not in the diff, because nobody will have reviewed them.
    """
    root = Path(root)
    on_disk = list_files(root, exclude)
    update = [n for n in on_disk if (root / n).is_symlink() or _skip_reason(root / n) is None]
    tree = {name: meta for meta, name in (entry.split('\t', 1) for entry in
            _split(git(root, 'ls-tree', '-r', '-z', '--full-tree', base)))}
    # A sparse checkout leaves tracked files off the disk; they are not deletions.
    absent = {entry[2:] for entry in _split(git(root, 'ls-files', '-z', '-t'))
              if entry.startswith('S ')}
    keep = set(on_disk) | absent
    remove = [name for name, meta in tree.items() if name not in keep
              and not meta.startswith('160000 ') and not is_withheld(name, exclude)]
    objects = Path(os.fsdecode(git(root, 'rev-parse', '--path-format=absolute',
                                   '--git-path', 'objects')).rstrip('\n'))
    with tempfile.TemporaryDirectory(prefix='team-task-index-') as temp:
        (Path(temp) / 'objects').mkdir()
        env = {'GIT_INDEX_FILE': f'{temp}/index', 'GIT_OBJECT_DIRECTORY': f'{temp}/objects',
               'GIT_ALTERNATE_OBJECT_DIRECTORIES': str(objects)}
        git(root, 'read-tree', base, env=env)
        # Compared through this fresh index, because the user's own may carry marks that hide changes.
        changed = set(_split(git(root, '-c', 'diff.autoRefreshIndex=true', 'diff', '--no-renames',
                                 '--name-only', '-z', '--ignore-submodules=none', '--', env=env))) - (absent - set(on_disk))
        # The diff would show the old content, which the size and text limits kept back so far.
        unfit = _unsendable_blobs(root, tree, changed | set(remove))
        changed |= unfit
        update = [name for name in update if name not in unfit]
        remove = [name for name in remove if name not in unfit]

        def feed(names: list[str], *flags: str) -> None:
            if names:
                git(root, 'update-index', *flags, '-z', '--stdin', env=env,
                    stdin=b''.join(os.fsencode(n) + b'\0' for n in names))
        feed(remove, '--force-remove')
        feed(update, '--add', '--replace')
        shown = set(_split(git(root, 'diff', '--cached', '--no-renames', '--name-only', '-z',
                               base, '--', env=env)))
        # --replace drops the entries of a folder that became a file, withheld ones included.
        leaked = sorted(n for n in shown if is_withheld(n, exclude) or n in unfit)
        if leaked:
            raise TeamTaskError('nothing was sent: a file replaced a folder that holds content '
                                'which may not be sent, so the diff would show it: ' + ', '.join(leaked[:20]))
        diff = git(root, 'diff', '--cached', '--text', '--no-renames', '--no-ext-diff',
                   '--no-textconv', '--no-color', base, '--', env=env)
    changed |= set(_split(git(root, 'ls-files', '-z', '--others', '--exclude-standard')))
    return diff, sorted(changed - shown)


def make_diff(root: Path, base: str, exclude: list[str]) -> bytes:
    return review_diff(root, base, exclude)[0]


def withheld_hashes(root: Path, exclude: list[str]) -> list[str]:
    """Hashes of the withheld files, minus content that is also in a file we may send."""
    root = Path(root)
    files = {root / name for name in _listed(root) if is_withheld(name, exclude)}
    for entry in exclude:
        path = root / entry
        files |= {path} if path.is_file() else set(path.rglob('*'))
    # Blank files, such as a package marker, say nothing and would match any new blank file.
    held = {hashlib.sha256(p.read_bytes()).hexdigest()
            for p in files if p.is_file() and not p.is_symlink() and p.read_bytes().strip()}
    return sorted(held - set(_sendable_hashes(root, exclude)))


def _sendable_hashes(root: Path, exclude: list[str]) -> dict[str, str]:
    return {hashlib.sha256((Path(root) / name).read_bytes()).hexdigest(): name
            for name in list_files(root, exclude) if not (Path(root) / name).is_symlink()}


def refuse_moved(root: Path, exclude: list[str], known: list[str]) -> None:
    """Refuse when a withheld file was moved or copied, unchanged, to a path we would send."""
    now = _sendable_hashes(root, exclude)
    moved = sorted(now[digest] for digest in known if digest in now)
    if moved:
        raise TeamTaskError('nothing was sent: these files have the content of excluded files: '
                            + ', '.join(moved[:20]))


def _repo_state(path: Path) -> bytes:
    if not (path / '.git').exists():
        return b'not checked out'
    parts = []
    for args in (('rev-parse', 'HEAD'), ('status', '--porcelain'), ('diff', 'HEAD')):
        try:
            parts.append(git(path, *args))
        except TeamTaskError:
            parts.append(b'none')  # a repository without commits
    return b'\0'.join(parts)


def fingerprint(root: Path) -> dict[str, str]:
    """Hash content and the executable bit of every path that Git would show."""
    result = {}
    for name in _entries(root):
        path = Path(root) / name
        if path.is_symlink():
            data = b'link ' + os.fsencode(os.readlink(path))
        elif path.is_dir():
            data = b'repo ' + _repo_state(path)
        else:
            data = (b'exec ' if os.access(path, os.X_OK) else b'file ') + path.read_bytes()
        result[name] = hashlib.sha256(data).hexdigest()
    return result


def changed_paths(before: dict, after: dict) -> list[str]:
    return sorted(n for n in set(before) | set(after) if before.get(n) != after.get(n))


def scan(folders: list[Path]) -> None:
    """Raise unless the secret scan of every file, and of the file names, finished clean.

    Scanners skip lock files, vendor folders and the like by path, so they get a flat copy
    with neutral names instead of the folders themselves.
    """
    with tempfile.TemporaryDirectory(prefix='team-task-scan-') as temp:
        names: dict[str, str] = {}
        for folder in folders:
            if not Path(folder).is_dir():
                raise TeamTaskError(f'nothing was sent: cannot scan {folder}', EXIT_SECRET)
            for path in sorted(p for p in Path(folder).rglob('*') if p.is_file()):
                flat = f'{len(names):06}.txt'
                names[flat] = str(path.relative_to(folder))
                (Path(temp) / flat).write_bytes(_SCAN_PADDING + path.read_bytes())
        (Path(temp) / 'names.txt').write_bytes(
            _SCAN_PADDING + b'\n'.join(os.fsencode(name) for name in names.values()))
        names['names.txt'] = '(a file name)'
        done = subprocess.run(['bash', str(SCANNER), temp], capture_output=True, text=True,
                              errors='replace')
    # The scanner's built-in pattern fallback knows few formats and skips folders.
    fallback = '[scanner] fallback' in done.stdout
    if done.returncode == 0 and not fallback:
        return
    if done.returncode == 2:
        found = sorted({f'- {rule}: {names.get(flat, flat)}' for rule, flat in
                        re.findall(r'^- rule=(\S+) file=(\S+)', done.stdout, re.MULTILINE)})
        raise TeamTaskError('nothing was sent: possible secret found\n'
                            + ('\n'.join(found) or 'The scanner gave no location; gitleaks does'),
                            EXIT_SECRET)
    detail = ('install gitleaks or trufflehog' if fallback else
              ' '.join(line for line in done.stdout.splitlines()
                       if line.startswith(('ERROR', 'WARNING', 'NOT VERIFIED'))))
    raise TeamTaskError(f'nothing was sent: the secret scan did not complete. {detail}', EXIT_SECRET)
