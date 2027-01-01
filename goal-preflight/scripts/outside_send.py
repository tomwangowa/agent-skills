"""Ask Codex and Grok, at the same time, which wrong products the completion check would accept.

`outside_check.py send` runs this. Each agent gets the same copy and the same prompt and sees nobody else's answer. Their
answers are text from outside: they are stored for Claude to try out, and nothing in them is ever run.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import outside_grok
import tt_agents
import tt_repo
from outside_material import (STATE, build_copy, goal_names, joined, load_consent, refuse_incomplete_task, refuse_kept_back_content,
                              require_consent, save_record, shown)
from tt_repo import TeamTaskError

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
EVIDENCE = '.goal/evidence'
MAX_ROUNDS, MAX_CALLS, MAX_HOLES = 2, 4, 8
AGENTS = {'codex': 'Codex', 'grok': 'Grok'}
assert MAX_ROUNDS * len(AGENTS) <= MAX_CALLS  # so counting the rounds is enough
# The login is not ours to read. Seen with Grok 1.0.122: the other two name the folder of every run, and hold no prompt, no
# answer and no content. A warning after each call would soon be ignored.
SEARCHED_NEVER = ('auth.json', 'sessions/sandbox-events.jsonl', 'logs/unified.jsonl')
ENDING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


# --- the count -----------------------------------------------------------------------------

def _rounds(root: Path) -> list[list[str]]:
    """Who was called in each round so far. Only a missing record means none: a broken one may hide calls."""
    path = root / STATE / 'calls.json'
    try:
        rounds = json.loads(path.read_text(encoding='utf-8'))['rounds']
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise TeamTaskError(f'cannot tell how many calls were made, {STATE}/calls.json is broken: {exc!r}') from exc
    if not isinstance(rounds, list) or not all(
            isinstance(called, list) and called and all(name in list(AGENTS) and called.count(name) == 1 for name in called)
            for called in rounds):
        raise TeamTaskError(f'cannot tell how many calls were made, {STATE}/calls.json holds something else')
    return rounds


def _next_round(root: Path) -> int:
    used = len(_rounds(root))
    if used >= MAX_ROUNDS:
        raise TeamTaskError(f'this task has used its {MAX_ROUNDS} rounds; nothing was sent')
    return used + 1


def reserve(root: Path, agents: list[str]) -> int:
    """Count one call for each agent before anything starts, so that an interrupted round counts; return its number."""
    number = _next_round(root)
    save_record(root / STATE / 'calls.json', {'rounds': [*_rounds(root), agents]})
    return number


# --- interruptions and locks ---------------------------------------------------------------

@contextlib.contextmanager
def _one_interruption() -> Iterator[Callable[[], None]]:
    """Ctrl-C, or a request to end the process, stops the command once and then cannot disturb the cleaning up.

    Yields a function that ignores them from then on. A signal that was ignored or handled before is left alone.
    """
    before = {number: signal.getsignal(number) for number in ENDING
              if signal.getsignal(number) in (signal.SIG_DFL, signal.default_int_handler)}

    def ignore() -> None:
        for number in before:
            signal.signal(number, signal.SIG_IGN)

    def interrupt(*_) -> None:
        ignore()
        raise KeyboardInterrupt
    for number in before:
        signal.signal(number, interrupt)
    try:
        yield ignore
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


@contextlib.contextmanager
def _interrupted_later() -> Iterator[None]:
    """Let a signal wait until this ends, also for the programs that are started here."""
    before = signal.pthread_sigmask(signal.SIG_BLOCK, ENDING)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


@contextlib.contextmanager
def _locked(path: Path, busy: str) -> Iterator[None]:
    with open(path, 'w') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TeamTaskError(busy) from None
        yield


# --- one agent -----------------------------------------------------------------------------

def _need_program(name: str) -> None:
    if not shutil.which(name):
        raise TeamTaskError(f'{name} is not installed')


@contextlib.contextmanager
def _codex_ready(choice: dict) -> Iterator[None]:
    _need_program('codex')
    home = tt_agents.codex_home()
    try:
        tt_agents.ensure_login(home)
        tt_agents.ensure_isolated(home, choice['codex_model'], choice['codex_effort'])
    except (TeamTaskError, OSError) as exc:
        # The words come from team-task, where "nothing was sent" is the whole truth. Here Grok may have been called.
        raise TeamTaskError(f'Codex was not called (this is about Codex only): {exc}') from exc
    yield


@contextlib.contextmanager
def _grok_ready(choice: dict) -> Iterator[None]:
    """Keep the folder of Grok to ourselves until this ends: another run would rewrite the settings that were checked."""
    _need_program('grok')
    home = outside_grok.grok_home()
    outside_grok.make_home(home)
    with _locked(home / 'goal-preflight.lock', 'another outside check is using the Grok folder'):
        outside_grok.write_settings(home)
        outside_grok.ensure_login(home)
        outside_grok.ensure_isolated(home)
        yield


# In this order, so that nothing slow lies between the checks of Grok and its call.
READY = {'codex': _codex_ready, 'grok': _grok_ready}


def _prompt() -> str:
    return (ASSETS / 'outside-prompt.md').read_text(encoding='utf-8')


def call_codex(copy: Path, choice: dict, work: Path) -> dict:
    """`work` must not be the copy: what Codex writes there would be open to Grok."""
    def refused(reason: str) -> TeamTaskError:
        return TeamTaskError(f'Codex gave no usable answer: {reason}')
    schema, out = ASSETS / 'outside-answer.json', work / 'codex-answer.json'
    argv = tt_agents.codex_argv(copy, schema, out, choice['codex_model'], choice['codex_effort'])
    code, _, stderr = tt_agents.run(argv, _prompt(), work, tt_agents.codex_env(tt_agents.codex_home()), tt_agents.CALL_TIMEOUT)
    if code == tt_agents.TIMED_OUT:
        raise refused(f'it did not finish within {tt_agents.CALL_TIMEOUT} seconds')
    if code:
        raise refused(f"exit code {code}: {(stderr.strip().splitlines() or ['no error message'])[-1][:300]}")
    try:
        answer = json.loads(out.read_text(encoding='utf-8'))
        tt_agents.validate(answer, json.loads(schema.read_text(encoding='utf-8')), 'answer')
    except (OSError, ValueError, RecursionError) as exc:  # the last one for brackets without end
        raise refused(str(exc)) from exc
    return {'answer': answer, 'model': choice['codex_model'], 'cost_usd': None}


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


def call_grok(copy: Path, choice: dict) -> dict:
    """Has one more field than the answer of Codex: `warning`, about what was left behind, or ''."""
    home, model = outside_grok.grok_home(), choice['grok_model']
    schema = json.loads((ASSETS / 'outside-answer.json').read_text(encoding='utf-8'))
    argv = outside_grok.grok_argv(home, copy, _prompt(), schema, model)
    # A second earlier, because some file systems keep only whole seconds.
    before, since, code = set(os.listdir(home / 'sessions')), time.time() - 1, None
    try:
        code, stdout, stderr = tt_agents.run(argv, None, copy, outside_grok.grok_env(home), tt_agents.CALL_TIMEOUT)
    finally:
        warning = _remove_traces(home, copy, before, since, expected=code in (0, tt_agents.TIMED_OUT))
        if warning:
            # At once, because an interrupted command shows no results.
            print(f'WARNING: {shown(warning)}', file=sys.stderr)
    try:
        return {**outside_grok.parse(code, stdout, stderr, schema, model), 'warning': warning}
    except TeamTaskError as exc:
        raise TeamTaskError(f'{exc}. {warning}' if warning else str(exc)) from exc


def _ask(calls: dict[str, Callable[[], dict]]) -> dict[str, dict]:
    """Run the calls side by side. What fails gives a `reason` in place of an answer."""
    all_known, interrupted = threading.Event(), threading.Event()

    def ask(agent: str) -> dict:
        # An interruption can hit while the calls are handed out. One that is not in `running` yet would be missed below.
        all_known.wait()
        if interrupted.is_set():
            return {'reason': 'the round was interrupted'}
        try:
            return calls[agent]()
        except TeamTaskError as exc:
            return {'reason': str(exc)}
        except Exception as exc:  # of any kind, because the answer of the other one is paid for
            return {'reason': f'{type(exc).__name__}: {exc}'}
    pool, running = ThreadPoolExecutor(len(calls)), {}
    try:
        for agent in calls:
            running[agent] = pool.submit(ask, agent)
        all_known.set()
        return {agent: future.result() for agent, future in running.items()}
    except BaseException:
        interrupted.set()
        all_known.set()
        # More than once, because a call may be just about to start its program. Each removes its own traces before it ends.
        while not all(future.done() for future in running.values()):
            tt_agents.stop_all()
            time.sleep(0.05)
        raise


# --- one round -----------------------------------------------------------------------------

def _snapshot(root: Path, exclude: list[str]) -> dict[str, str]:
    """Hashes of the project and of the .goal files that are sent.

    The rest of .goal is left out, which git may show as well: this command itself writes there.
    """
    project = {name: digest for name, digest in tt_repo.fingerprint(root).items() if name.split('/')[0] != '.goal'}
    return project | {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
                      for name in goal_names(root, exclude)[0] if not tt_repo._skip_reason(root / name)}


def _changes(root: Path, exclude: list[str], before: dict[str, str], when: str) -> str:
    """How the files differ from those in the copy, or ''."""
    try:
        changed = tt_repo.changed_paths(before, _snapshot(root, exclude))
    except (TeamTaskError, OSError) as exc:
        return f'the files cannot be compared with those in the copy: {exc}'
    return f'files changed {when}: {joined(changed)}' if changed else ''


def _require_same_consent(root: Path, choice: dict) -> None:
    """Refuse when a `list` took the consent back, or the user agreed to something else, since the copy was made."""
    try:
        same = load_consent(root) == choice
    except TeamTaskError:
        same = False
    if not same:
        raise TeamTaskError('nothing was sent and no round was used, because the consent was taken back or changed since send '
                            'began. Run list, ask the user again, then run consent and send')


def _absent(agent: str, choice: dict, reason: str) -> dict:
    return {'status': 'absent', 'reason': reason, 'model': choice[f'{agent}_model'], 'cost_usd': None}


def _store(root: Path, number: int, agent: str, result: dict, choice: dict, void: str) -> dict:
    """The entry of one agent in the record of the round. Writes the answer to a file of its own, unless it is void."""
    if 'answer' not in result:
        return _absent(agent, choice, result['reason'])
    entry = {'status': 'absent' if void else 'answered', 'reason': void or None, 'model': result['model'],
             'cost_usd': result['cost_usd']}
    if result.get('warning'):
        entry['warning'] = result['warning']
    if not void:
        save_record(root / EVIDENCE / f'outside-{agent}-{number}.json', {'holes': result['answer']['holes'][:MAX_HOLES]})
    return entry


def _report(number: int, record: dict, results: dict) -> str:
    """Names no hole: Claude opens the files when it is ready to judge them."""
    lines = []
    for agent, name in AGENTS.items():
        entry = record[agent]
        cost = 'not reported' if entry['cost_usd'] is None else f"{round(entry['cost_usd'], 4)} USD"
        about = f"model {shown(entry['model'])}, cost {cost}"
        if entry['status'] == 'absent':
            lines += [f'{name}: absent, {about}', f"  reason: {shown(entry['reason'])[:600]}"]
            continue
        named = len(results[agent]['answer']['holes'])
        kept = min(named, MAX_HOLES)
        lines += [f"{name}: answered, {kept} hole{'' if kept == 1 else 's'}, {about}",
                  f'  {EVIDENCE}/outside-{agent}-{number}.json']
        if named > kept:
            lines += [f'  {name} named {named} holes; only the first {kept} were kept']
    return '\n'.join([*lines, f'Record: {EVIDENCE}/outside-{number}.json'])


def _start_round(root: Path, ready: list[str], results: dict, choice: dict) -> int:
    """Count the round and leave a record of it, which is replaced unless the round is interrupted."""
    number = reserve(root, ready)
    reasons = {agent: results[agent]['reason'] if agent in results else 'the round was interrupted' for agent in AGENTS}
    save_record(root / EVIDENCE / f'outside-{number}.json', {agent: _absent(agent, choice, reasons[agent]) for agent in AGENTS})
    return number


def _round(root: Path, work: Path, ignore_signals: Callable[[], None]) -> int:
    choice = load_consent(root)
    exclude = choice['exclude']
    # Before the copy is made, so that a change while it is made is noticed too.
    before = _snapshot(root, exclude)
    copy = work / 'copy'
    material = build_copy(root, copy, exclude)
    choice = require_consent(root, material)
    refuse_incomplete_task(material, exclude)
    refuse_kept_back_content(root, copy, material, exclude)
    # The scanner copies files to a folder of its own, which stays behind when it is killed.
    with _interrupted_later():
        tt_repo.scan([copy, ASSETS])  # the prompt and the format are sent as well

    results, ready, number, void = {}, [], None, ''
    with contextlib.ExitStack() as in_use:
        for agent, prepare in READY.items():
            try:
                in_use.enter_context(prepare(choice))
                ready.append(agent)
            except (TeamTaskError, OSError) as exc:
                results[agent] = {'reason': str(exc)}
        if ready:
            # The checks can take a minute. An answer about older files would be paid for and then thrown away.
            changed = _changes(root, exclude, before, 'before the calls')
            if changed:
                raise TeamTaskError(f'nothing was sent and no round was used, because {changed}. Run send again')
            _require_same_consent(root, choice)
            calls = {'codex': lambda: call_codex(copy, choice, work), 'grok': lambda: call_grok(copy, choice)}
            try:
                # A count without a record would leave everybody guessing.
                with _interrupted_later():
                    number = _start_round(root, ready, results, choice)
                results |= _ask({agent: calls[agent] for agent in ready})
            except KeyboardInterrupt:
                if number:
                    print(f'Round {number} was interrupted and counts.', file=sys.stderr)
                raise
            # They are paid for, so from here on they are also written down.
            ignore_signals()
    if ready:
        void = _changes(root, exclude, before, 'during the calls')
    else:
        number = _next_round(root)
    record = {agent: _store(root, number, agent, results[agent], choice, void) for agent in AGENTS}
    save_record(root / EVIDENCE / f'outside-{number}.json', record)
    print(f'Round {number} of {MAX_ROUNDS}' if ready else 'No round was used up, because no agent was called')
    print(_report(number, record, results))
    if void:
        raise TeamTaskError(f'the answers of round {number} do not count, but the round does: {void}')
    return 0 if any(entry['status'] == 'answered' for entry in record.values()) else 3


def send(root: Path) -> int:
    """0 when at least one agent answered, 3 when none did. Anything that forbids sending is a TeamTaskError."""
    own = root / EVIDENCE / 'outside-claude.md'
    if not own.is_file() or not own.read_bytes().strip():
        raise TeamTaskError(f'write your own list to {EVIDENCE}/outside-claude.md first, before you can see the other answers')
    load_consent(root)
    # Python falls back to the current folder when it finds no other. Files that come and go there would void the round.
    temp = Path(tempfile.gettempdir()).resolve()
    if temp.is_relative_to(root.resolve()):
        raise TeamTaskError(f'the folder for temporary files, {temp}, is in the project: set TMPDIR to another one')
    with _one_interruption() as ignore_signals, \
            _locked(root / STATE / 'send.lock', 'another send for this task is still running'):
        _next_round(root)  # before anything slow
        with tempfile.TemporaryDirectory(prefix='goal-preflight-') as work:
            try:
                # Both agents, and the name of the conversation of Grok, go by the real path.
                return _round(root, Path(work).resolve(), ignore_signals)
            finally:
                ignore_signals()
