"""How team-task and goal-preflight start the Grok CLI, what counts as an answer from it, and what is cleaned up after it.

Grok can read only the copy it is given: the sandbox keeps it from other files, and the deny rules from the folder with its
own settings and login, which the sandbox has to leave open.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from urllib.parse import quote

import tt_agents
from tt_repo import EXIT_AGENT, EXIT_GATE, TeamTaskError

# The names of the folder, of its variable and of the lock come from goal-preflight, which had them first. They stay, so that an
# older version never uses the folder at the same time, and nobody has to log in again.
DEFAULT_HOME = '~/.grok-goal-preflight'
TOOLS = 'read_file,grep,list_dir'
MAX_TURNS = 60
SHORT_TIMEOUT = 60
# No GROK_ variable is in here: those can replace the sandbox and the settings. A proxy address may hold a password, but
# Grok has no tool that prints its environment.
PASSED_ENV = ('PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM',
              'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY', 'https_proxy', 'http_proxy', 'no_proxy', 'SSL_CERT_FILE', 'SSL_CERT_DIR')
CONFIG = '''[cli]
auto_update = false
[features]
telemetry = false
[telemetry]
trace_upload = false
''' + ''.join(f'[compat.{program}]\n' + ''.join(f'{part} = false\n' for part in ('skills', 'rules', 'agents', 'mcps', 'hooks'))
              for program in ('claude', 'cursor'))
# Never add `deny` for the login file here: Grok itself could not read it either, and would not be logged in.
SANDBOX = '[profiles.review]\nextends = "minimal"\nrestrict_network = true\n'
# What Grok loads from its folder as settings, instructions or code, by its own documentation (05, 07 to 10, 12, 16, 18),
# besides every .toml file. In small letters, because macOS finds a file by any spelling.
LOADED = {'hooks', 'hooks-paths', 'disabled-hooks', 'team_hooks.json', 'settings.json', 'settings.local.json',
          'agents.md', 'agents.override.md', 'agent.md', 'claude.md', 'claude.local.md', 'grok.md', '.claude',
          'rules', 'skills', 'commands', 'plugins', 'installed-plugins', 'extensions', 'agents', 'roles', 'personas', 'workflows',
          'bundled', 'bundles', 'mcp.json', '.mcp.json', 'lsp.json', 'node_modules', '.node_modules', 'package.json', '.npmrc'}
# The login is not ours to read. Seen with Grok 1.0.122: the other two name the folder of every run, and hold no prompt, no
# answer and no content. A warning after each call would soon be ignored.
SEARCHED_NEVER = ('auth.json', 'sessions/sandbox-events.jsonl', 'logs/unified.jsonl')
# These act on every run, also on those of the isolation check.
SYSTEM_SETTINGS = ('/etc/grok/requirements.toml', '/etc/grok/managed_config.toml', '/etc/claude-code/managed-settings.json',
                   '/Library/Application Support/ClaudeCode/managed-settings.json', '/Library/Managed Preferences/ai.x.grok.plist',
                   f"/Library/Managed Preferences/{os.environ.get('USER', '')}/ai.x.grok.plist")


class NoAnswer(TeamTaskError):
    """Grok was called and gave nothing usable. The `warning` about what it left behind is also kept apart from the `reason`."""

    def __init__(self, reason: str, warning: str):
        super().__init__(f'{reason}. {warning}' if warning else reason, EXIT_AGENT)
        self.reason, self.warning = reason, warning


# --- names in messages ---------------------------------------------------------------------

def shown(text: str) -> str:
    """A name without the characters that could move the cursor, hide text or start a line of their own."""
    return ''.join(c if c.isprintable() else c.encode('unicode_escape').decode('ascii') for c in text)


def joined(names: list[str]) -> str:
    return ', '.join(map(shown, names[:20])) + (f' and {len(names) - 20} more' if len(names) > 20 else '')


# --- how it is started ---------------------------------------------------------------------

def grok_home() -> Path:
    return Path(os.environ.get('GOAL_PREFLIGHT_GROK_HOME') or DEFAULT_HOME).expanduser()


def grok_env(home: Path) -> dict:
    home = Path(home).resolve()
    return {**{key: os.environ[key] for key in PASSED_ENV if key in os.environ}, 'GROK_HOME': str(home),
            # The sandbox opens the temp folder, so it has to be one that the deny rules cover.
            'TMPDIR': str(home / 'sessions/tmp'), 'DISABLE_TELEMETRY': '1', 'DISABLE_ERROR_REPORTING': '1'}


def _closed(home: Path, env: Mapping[str, str]) -> list[Path]:
    """What the sandbox opens for Grok itself, and the rules have to close for its tools.

    Besides its own folder that is what the certificate variables name. Somebody may keep a private key next to them.
    """
    named = [('GOAL_PREFLIGHT_GROK_HOME', str(home)), ('SSL_CERT_FILE', env.get('SSL_CERT_FILE', '')),
             *(('SSL_CERT_DIR', folder) for folder in env.get('SSL_CERT_DIR', '').split(os.pathsep))]
    closed = []
    for variable, name in named:
        if not name:
            continue
        # The rules are compared with real paths.
        path = Path(name).resolve()
        if set(str(path)) & set('*?[]{}(),"\\'):
            raise TeamTaskError(f'no rule can keep Grok from reading {path}. Set {variable} to a path without '
                                '* ? [ ] { } ( ) , " and \\')
        closed.append(path)
    return closed


def grok_argv(home: Path, copy: Path, prompt: str, schema: dict, model: str, env: Mapping[str, str] | None = None) -> list[str]:
    """Grok may read only `copy`. `env` is the environment it will get, when that is not made from the current one."""
    argv = ['grok', '-p', prompt, '-m', model, '--cwd', str(Path(copy).resolve()), '--tools', TOOLS,
            '--disallowed-tools', 'search_tool,use_tool', '--sandbox', 'review', '--disable-web-search', '--no-memory',
            '--no-subagents', '--no-plan', '--permission-mode', 'dontAsk', '--max-turns', str(MAX_TURNS),
            '--output-format', 'json', '--json-schema', json.dumps(schema)]
    for path in _closed(home, os.environ if env is None else env):
        for tool in ('Read', 'Grep'):
            argv += ['--deny', f'{tool}({path})', '--deny', f'{tool}({path}/**)']
    return argv


# --- its own folder ------------------------------------------------------------------------

def _version(home: Path) -> str:
    code, version, err = tt_agents.run(['grok', '--version'], None, home, grok_env(home), SHORT_TIMEOUT)
    if code or not version.strip():
        raise TeamTaskError(f'cannot read the Grok version: {err.strip()[-200:]}', EXIT_AGENT)
    return version.strip()


def _tree(folder: Path) -> list[tuple]:
    """Every entry with its content, to tell whether two folders are the same."""
    if folder.is_symlink() or not folder.is_dir():
        return []
    return [(path.relative_to(folder).as_posix(), path.lstat().st_mode, os.readlink(path) if path.is_symlink()
             else hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else '')
            for path in sorted(folder.rglob('*'))]


def _copy_search_tool(home: Path) -> None:
    """Grok searches with a program from its own folder, and the sandbox lets it start no other.

    The rules bind Grok's tools but not that program, so it must be the one of the user and nothing else. Without a source
    there is none. The isolation check then fails, because it has to find something.
    """
    source, copied = Path('~/.grok/vendor').expanduser().resolve(), home / 'vendor'
    wanted = _tree(source)
    if not copied.is_symlink() and copied.is_dir() and wanted and _tree(copied) == wanted:
        return
    if copied.is_symlink() or copied.is_file():
        copied.unlink()
    elif copied.exists():
        shutil.rmtree(copied)
    if wanted:
        shutil.copytree(source, copied, symlinks=True)


def make_home(home: Path) -> None:
    """Create the folder, unless it is the one that the user works with: nothing may be written there."""
    if home.resolve() == Path('~/.grok').expanduser().resolve():
        raise TeamTaskError(f"{home} is the user's own Grok folder; a separate one is needed here")
    home.mkdir(parents=True, exist_ok=True, mode=0o700)


def write_settings(home: Path, extra: str = '') -> None:
    """Write both settings files anew, so that a changed one cannot weaken the next run. The login is not touched."""
    home = Path(home)
    make_home(home)
    for folder in (home / 'sessions', home / 'sessions/tmp'):
        # The traces of a run are removed from there, which must not reach files that belong to something else.
        if folder.is_symlink():
            raise TeamTaskError(f'{folder} is a link; a real folder is needed there', EXIT_GATE)
    (home / 'sessions/tmp').mkdir(parents=True, exist_ok=True)
    (home / 'config.toml').write_text(CONFIG + extra, encoding='utf-8')
    (home / 'sandbox.toml').write_text(SANDBOX, encoding='utf-8')
    _copy_search_tool(home)


def _has_content(path: Path) -> bool:
    """Grok leaves empty files and folders behind, which load nothing. A link or an unreadable file may hold anything."""
    def blank(file: Path) -> bool:
        return file.is_file() and not file.is_symlink() and not file.read_bytes().strip()
    try:
        if path.is_dir() and not path.is_symlink():
            return not all(blank(child) for child in path.iterdir())
        return not blank(path)
    except OSError:
        return True


def _refuse_other_settings(home: Path) -> None:
    """The isolation check uses a folder of its own, so it cannot see what other files in this one change."""
    found = [path.name for path in sorted(home.iterdir()) if path.name not in ('config.toml', 'sandbox.toml')
             and (path.name.casefold() in LOADED or path.suffix.casefold() == '.toml') and _has_content(path)]
    if found:
        raise TeamTaskError(f"Grok would load {', '.join(found)} from {home}, which can undo its isolation. "
                            'Ask the user to move this out of the folder; Grok was not called', EXIT_GATE)


def ensure_login(home: Path) -> None:
    home = Path(home)
    shown = DEFAULT_HOME if home == Path(DEFAULT_HOME).expanduser() else shlex.quote(str(home))
    hint = f'Ask the user to run this once: mkdir -p {shown} && GROK_HOME={shown} grok login'
    if not home.is_dir():
        raise TeamTaskError(f'the dedicated Grok folder does not exist. {hint}', EXIT_GATE)
    code, out, err = tt_agents.run(['grok', 'models'], None, home, grok_env(home), SHORT_TIMEOUT)
    # Without a login this command still ends with 0.
    if code or 'You are logged in' not in out + err:
        raise TeamTaskError(f'Grok is not logged in there ({(err.strip() or out.strip())[-200:]}). {hint}', EXIT_GATE)


def _signature(home: Path) -> dict:
    import grok_isolation

    def digest(*parts: bytes) -> str:
        return hashlib.sha256(b'\0'.join(parts)).hexdigest()
    def system(name: str) -> bytes:
        try:
            return b'content ' + Path(name).read_bytes()
        except FileNotFoundError:
            return b'absent'
        except OSError as exc:
            return f'unreadable {exc.errno}'.encode()
    # Folders, prompt, schema and model differ from call to call and open nothing.
    argv = grok_argv(Path('/grok-home'), Path('/copy'), 'prompt', {}, 'model')
    return {'version': _version(home), 'argv': digest(json.dumps(argv).encode()),
            'env': sorted(grok_env(home)),
            'settings': digest(*((home / name).read_bytes() for name in ('config.toml', 'sandbox.toml'))),
            'search': digest(json.dumps(_tree(home / 'vendor')).encode()),
            'system': digest(*map(system, SYSTEM_SETTINGS)),
            'check': digest(Path(grok_isolation.__file__).read_bytes())}


def ensure_isolated(home: Path) -> None:
    """Refuse a folder with other settings; then run the local isolation check, unless nothing changed since it passed."""
    try:
        _ensure_isolated(Path(home))
    except OSError as exc:
        raise TeamTaskError(f'the isolation of Grok cannot be checked, Grok was not called: {exc}', EXIT_AGENT) from exc


def _ensure_isolated(home: Path) -> None:
    import grok_isolation
    # The check uses a folder of its own, so it would not notice that the rules cannot name this one.
    _closed(home, os.environ)
    if home.is_dir():
        _refuse_other_settings(home)
    # The check uses a folder of its own. Its result holds for this one only with the same settings.
    write_settings(home)
    signature, marker = _signature(home), home / 'isolation.json'
    try:
        if json.loads(marker.read_text(encoding='utf-8')) == signature:
            return
    except (OSError, ValueError):
        pass
    marker.unlink(missing_ok=True)
    results = grok_isolation.run_checks()
    failed = [f'{name} ({detail})' for name, passed, detail in results if not passed]
    if failed or not results:
        raise TeamTaskError('the Grok isolation check failed, Grok was not called: ' + ('; '.join(failed) or 'no result'),
                            EXIT_AGENT)
    marker.write_text(json.dumps(signature), encoding='utf-8')


# --- its answer ----------------------------------------------------------------------------

def parse(code: int, stdout: str, stderr: str, schema: dict, model: str) -> dict:
    """The answer, the model that gave it and the cost in US dollars, or None when Grok does not name the cost."""
    def refused(reason: str) -> TeamTaskError:
        return TeamTaskError(f'Grok gave no usable answer: {reason}', EXIT_AGENT)
    if code == tt_agents.TIMED_OUT:
        raise refused('it did not finish in time')
    # On macOS every run prints a warning about the sandbox, which is not the reason.
    messages = [line for line in stderr.strip().splitlines() if not line.startswith('warning:')]
    last_error = (messages or ['no error message'])[-1][:300]
    try:
        report = json.loads(stdout)
    except (ValueError, RecursionError):  # the second one for brackets without end
        report = None
    if not isinstance(report, dict):
        raise refused(f'the output is not a JSON object, exit code {code}: {last_error}')
    # A run that was cut off also ends with 0.
    if code or report.get('is_error') is not False:
        raise refused(f'it reported an error, exit code {code}: {last_error}')
    answer, used, cost = (report.get(key) for key in ('structured_output', 'modelUsage', 'total_cost_usd'))
    try:
        tt_agents.validate(answer, schema, 'answer')
    except ValueError as exc:
        raise refused(str(exc))
    if not isinstance(used, dict) or not used:
        raise refused('it does not name the model')
    if any(name != model and not name.startswith(f'{model}-') for name in used):
        raise refused(f"it used {', '.join(sorted(used))}, not {model}")
    return {'answer': answer, 'model': ', '.join(sorted(used)), 'cost_usd': cost if type(cost) in (int, float) else None}


# --- the folder while it is in use ---------------------------------------------------------

@contextlib.contextmanager
def locked(path: Path, busy: str) -> Iterator[None]:
    with open(path, 'w') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TeamTaskError(busy) from None
        yield


@contextlib.contextmanager
def _logged_in() -> Iterator[Path]:
    """The folder of Grok, for ourselves until this ends: another run would rewrite the settings that were checked."""
    if not shutil.which('grok'):
        raise TeamTaskError('grok is not installed')
    home = grok_home()
    make_home(home)
    with locked(home / 'goal-preflight.lock', 'another task is using the Grok folder'):
        write_settings(home)
        ensure_login(home)
        yield home


@contextlib.contextmanager
def ready() -> Iterator[None]:
    """Everything that has to hold before `call`, and the folder of Grok for ourselves until this ends."""
    with _logged_in() as home:
        ensure_isolated(home)
        yield


def setup_problem() -> str:
    """Why Grok could not be called right now, or ''. Calls no model and leaves out the slow isolation check."""
    try:
        with _logged_in():
            return ''
    except Exception as exc:  # only a hint, which must never stop a task
        return str(exc)


# --- one call and its traces ---------------------------------------------------------------

def _removed(path: Path, name: str, left: list[str]) -> None:
    """Remove a file, a link or a whole folder. What stays is added to `left` by its `name`. Links are not followed."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as exc:
        left.append(f'{name} (could not be removed: {exc})')


def _naming(home: Path, copy: Path, since: float) -> list[str]:
    """The files in the folder of Grok, written `since` then, that hold the path of the copy: a trace we do not know yet."""
    marks, found = (os.fsencode(copy), quote(str(copy), safe='').encode()), []
    for folder, children, files in os.walk(home):
        here = Path(folder).relative_to(home).as_posix()
        if here == '.':
            children[:] = [name for name in children if name != 'vendor']
        for file in files:
            path, name = Path(folder, file), file if here == '.' else f'{here}/{file}'
            if name in SEARCHED_NEVER or path.is_symlink():
                continue
            try:
                if path.is_file() and path.stat().st_mtime >= since and any(mark in path.read_bytes() for mark in marks):
                    found.append(name)
            except OSError as exc:
                found.append(f'{name} (could not be read: {exc})')
    return sorted(found)


def _remove_traces(home: Path, copy: Path, before: set[str], since: float, expected: bool) -> str:
    """Remove what Grok stored about this copy, which holds all that it has read; return what else is left, or ''.

    `before` are the entries of its sessions folder before the call, which began at `since`. The folder is ours alone while
    the call runs. A conversation is `expected` from a run that got far enough; one that failed early may have stored none.
    """
    def ours(folder: Path) -> bool:
        try:
            # Grok cannot use a name of more than 255 bytes. It then makes up a shorter one and notes the path in here.
            return folder.name == quote(str(copy), safe='') or (folder / '.cwd').read_bytes() == os.fsencode(copy)
        except OSError:
            return False
    sessions, left, warnings = home / 'sessions', [], []
    try:
        # An index of all conversations, with prompts and answers. Grok builds it again. It is removed as a whole, because
        # the text of a deleted row can stay in the file.
        for path in sorted(sessions.glob('session_search.sqlite*')):
            _removed(path, path.name, left)
        temp = sessions / 'tmp'
        if temp.is_symlink():
            left.append('tmp (is a link, and was not followed)')
        elif temp.is_dir():
            for path in sorted(temp.iterdir()):
                _removed(path, f'tmp/{path.name}', left)
        new = [name for name in sorted(set(os.listdir(sessions)) - before) if not name.startswith('session_search.sqlite')]
    except OSError as exc:
        return f"Grok may have left project files in {sessions}: {'; '.join([*left, str(exc)])}"
    for name in new:
        if ours(sessions / name):
            _removed(sessions / name, name, left)
        else:
            left.append(name)
    if left:
        warnings.append(f"Grok left something in {sessions}, which may hold project files: {', '.join(left)}")
    elif expected and not new:
        warnings.append(f'Grok left no conversation in {sessions}, so it may have stored project files somewhere else')
    try:
        named = _naming(home, copy, since)
    except OSError as exc:
        named = [str(exc)]
    if named:
        warnings.append(f"these files in {home} hold the path of the copy, and may hold more of the project: {joined(named)}")
    return '. '.join(warnings)


def call(copy: Path, prompt: str, schema: dict, model: str) -> dict:
    """Ask Grok once, inside `ready`. Returns what `parse` does and a `warning` about what was left behind, or ''."""
    home = grok_home()
    argv = grok_argv(home, copy, prompt, schema, model)
    # A second earlier, because some file systems keep only whole seconds.
    before, since, code = set(os.listdir(home / 'sessions')), time.time() - 1, None
    try:
        code, stdout, stderr = tt_agents.run(argv, None, copy, grok_env(home), tt_agents.CALL_TIMEOUT)
    finally:
        warning = _remove_traces(home, copy, before, since, expected=code in (0, tt_agents.TIMED_OUT))
        if warning:
            # At once, because an interrupted command shows no results.
            print(f'WARNING: {shown(warning)}', file=sys.stderr)
    try:
        return {**parse(code, stdout, stderr, schema, model), 'warning': warning}
    except TeamTaskError as exc:
        raise NoAnswer(str(exc), warning) from exc
