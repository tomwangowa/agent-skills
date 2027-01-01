#!/usr/bin/env python3
"""team-task: gates, records and external calls for one task shared by several AIs.

The order of the steps, the number of external calls and every approval live in state.json.
A command that does not fit the current state is refused.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import shlex
import signal
import sys
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import outside_grok
import tt_agents
from tt_repo import (EXIT_AGENT, EXIT_TESTS, TeamTaskError, changed_paths, fingerprint,
                     git, is_withheld, list_files, make_copy, refuse_moved, review_diff, scan,
                     withheld_hashes)
from tt_repo import _skip_reason as skip_reason

PROMPT_DIR = Path(__file__).resolve().parents[1] / 'prompts'
RECORDS = '.team-task'
# How often Codex may debate the plan and review the code before the user is asked again.
LIMITS = {'debate': 2, 'review': 4}
# What the user approved in a task that was started before the limits were stored in its record.
OLD_LIMITS = {'debate': 1, 'review': 2}
NEXT = {
    'draft': 'show brief.md to the user, then: approve brief --quote "<their words>"',
    'briefed': 'write proposal-claude.md, then: propose',
    'proposed': 'write plan.md and adoptions.json, then: debate',
    'debating': 'change plan.md, or write in it why it stays as it is, then: debate. '
                'When the user settles the plan now instead: approve plan --quote "<their words>"',
    'debated': 'settle the plan with the user, then: approve plan --quote "<their words>"',
    'planned': 'implement, then: review',
    'responding': 'fix or dispute every blocker/major in {response}, then: review',
    'reviewed': 'report, then show report.md to the user. If the code or the plan changes after this: review again',
    'closed': 'nothing',
}
SEVERE = ('blocker', 'major')
ROLES = {'codex': 'Codex', 'omp': 'omp'}
# Grok is no role: the user asks for it by naming its model, nobody replaces it, and an older record does not know it.
PROPOSERS = {**ROLES, 'grok': 'Grok'}
ENDING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
INSTALL = {'codex': 'npm install -g @openai/codex', 'omp': 'see https://omp.sh'}
MAX_TEST_OUTPUT = 200_000


# --- small helpers -------------------------------------------------------------------------

def now() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def one_line(text: str) -> str:
    """A message from another program, for a line of our own."""
    return outside_grok.shown(' '.join(text.split()))


def sha(*paths: Path) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def read_json(path: Path, schema: str) -> list | dict:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        tt_agents.validate(value, tt_agents.load_schema(schema), path.name)
    except FileNotFoundError:
        raise TeamTaskError(f'{path.name} is missing: {path}')
    except (OSError, ValueError) as exc:
        raise TeamTaskError(f'{path.name} is not valid: {exc}')
    return value


def need_text(path: Path) -> str:
    try:
        text = path.read_text(encoding='utf-8') if path.is_file() else ''
    except UnicodeDecodeError:
        raise TeamTaskError(f'{path.name} is not UTF-8 text: {path}')
    if not text.strip():
        raise TeamTaskError(f'write {path.name} first: {path}')
    return text


# --- state ---------------------------------------------------------------------------------

def load_state(record: Path) -> dict:
    try:
        return json.loads((Path(record) / 'state.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise TeamTaskError(f'cannot read {record}/state.json: {exc}')


def save_state(record: Path, state: dict) -> None:
    temp = Path(record) / 'state.json.tmp'
    write_json(temp, state)
    os.replace(temp, Path(record) / 'state.json')


def save_output(record: Path, name: str, value, **changes) -> None:
    """Store what an AI answered, with its hash, so that a later edit is noticed.

    `changes` to the state are saved in the same step: a saved answer counts as a finished round.
    """
    write_json(record / name, value)
    state = load_state(record)
    state['hashes'][name] = sha(record / name)
    state.update(changes)
    save_state(record, state)


def read_output(record: Path, state: dict, name: str):
    path = record / name
    if name not in state['hashes']:
        return None
    if not path.is_file() or sha(path) != state['hashes'][name]:
        raise TeamTaskError(f'{name} changed after it was saved; restore it')
    return json.loads(path.read_text(encoding='utf-8'))


def limits_of(state: dict) -> dict[str, int]:
    """The limits that the user approved with the brief."""
    return state.get('limits', OLD_LIMITS)


def allowed_rounds(state: dict, kind: str) -> int:
    return limits_of(state)[kind] + state.get('extra', {}).get(kind, 0)


def call_name(kind: str, number: int) -> str:
    """The name of a call and of the file with its answer. The first debate has no number."""
    return kind if (kind, number) == ('debate', 1) else f'{kind}-{number}'


def parse_call(name: str) -> tuple[str, int]:
    kind, _, number = name.partition('-')
    return kind, int(number or 1)


def rounds_done(state: dict, kind: str) -> int:
    number = 0
    while f'{call_name(kind, number + 1)}.json' in state['hashes']:
        number += 1
    return number


def next_call(state: dict) -> str | None:
    """The Codex call that can follow in this stage."""
    if state['stage'] == 'briefed':
        return 'propose'
    kind = {'proposed': 'debate', 'debating': 'debate', 'planned': 'review', 'responding': 'review',
            'reviewed': 'review'}.get(state['stage'])
    return call_name(kind, rounds_done(state, kind) + 1) if kind else None


def next_step(state: dict) -> str:
    return NEXT[state['stage']].format(response=f"response-{rounds_done(state, 'review')}.json")


def settle_hint(state: dict) -> str:
    """After one finished debate the user can decide; a later one that fails must not lock them in."""
    return ('\nOr, when the user settles the plan without it: approve plan --quote "<their words>"'
            if state['stage'] == 'debating' else '')


def require(state: dict, *stages: str) -> None:
    if state['pending']:
        raise TeamTaskError('an answer from a subagent is still awaited.\n' + dispatch_text(state))
    if state['stopped']:
        stop = state['stopped']
        raise TeamTaskError(f"the task stopped at {stop['stage']}: {stop['reason']}\n"
                            'Report this to the user. Only with their approval: '
                            f"allow-retry --stage {stop['stage']} --quote \"<their words>\"" + settle_hint(state))
    if state['stage'] not in stages:
        raise TeamTaskError(f"not possible now (stage: {state['stage']}). "
                            f"Next: {next_step(state)}")


def reserve_call(record: Path, stage: str) -> int:
    """Count an external call before it starts, so that a crash still counts."""
    state = load_state(record)
    used, allowed = state['calls'].get(stage, 0), state['allowed'].get(stage, 1)
    known = {'propose', 'propose-omp', 'propose-grok', *(call_name(kind, number) for kind in LIMITS
                                         for number in range(1, allowed_rounds(state, kind) + 1))}
    if stage not in known or used >= allowed:
        raise TeamTaskError(f'no call left for {stage}. Ask the user, then: '
                            f'allow-retry --stage {stage} --quote "<their words>"' + settle_hint(state))
    state['calls'][stage] = used + 1
    save_state(record, state)
    return sum(state['calls'].values())


def stop(record: Path, stage: str, reason: str) -> TeamTaskError:
    drop_pending(record)
    state = load_state(record)
    state['stopped'] = {'stage': stage, 'reason': reason, 'at': now()}
    save_state(record, state)
    return TeamTaskError(f'stopped at {stage}: {reason}' + settle_hint(state), EXIT_AGENT)


@contextlib.contextmanager
def command_lock(records: Path):
    """One command at a time for the whole repository, because it has one active task."""
    with open(Path(records) / 'lock', 'w') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise TeamTaskError('another team-task command is still running in this repository')
        yield


# --- where are we --------------------------------------------------------------------------

def toplevel() -> Path:
    return Path(os.fsdecode(git(Path.cwd(), 'rev-parse', '--show-toplevel')).rstrip('\n'))


def common_dir(root: Path) -> Path:
    raw = git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    return Path(os.fsdecode(raw).rstrip('\n'))


def records_dir(root: Path) -> Path:
    """A place that all worktrees share and that outlives each of them."""
    common = common_dir(root)
    return (common.parent if common.name == '.git' else common) / RECORDS


def worktree_home(root: Path) -> Path:
    """Where new worktrees of this repository go: <parent of the main repository>/worktrees/<repository>."""
    common = common_dir(root)
    # A submodule notes its folder there, which also its worktrees can read.
    noted = os.fsdecode(git(root, 'config', '--file', str(common / 'config'), '--default=', '--get', 'core.worktree')).rstrip('\n')
    if common.name == '.git':
        main = common.parent
    elif noted and (common / noted).is_dir():
        main = (common / noted).resolve()
        outer = os.fsdecode(git(main, 'rev-parse', '--show-superproject-working-tree')).rstrip('\n')
        if outer:  # next to it would be inside the outer project
            return worktree_home(Path(outer)).parent / main.name
    elif git(root, 'config', '--type=bool', '--default=false', '--get', 'core.bare').strip() == b'true':
        # Either shop.git, or a folder such as shop/.bare with the worktrees beside it.
        main = common.parent if common.name.startswith('.') else common.with_name(common.name.removesuffix('.git'))
    else:  # the git data lies elsewhere, which says nothing about the project
        main = root
    return main.parent / 'worktrees' / main.name


def current_branch(root: Path) -> str:
    return git(root, 'branch', '--show-current').decode().strip()


def default_branches(root: Path) -> set[str]:
    try:
        head = git(root, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD').decode().strip()
        return {head.split('/', 1)[1]}
    except TeamTaskError:
        return {'main', 'master'}


def dirty_paths(root: Path) -> list[str]:
    # Spelled out, because the user's settings may hide some of these changes.
    shown = git(root, 'status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none')
    return shown.decode('utf-8', 'replace').splitlines() + hidden_changes(root)


def hidden_changes(root: Path) -> list[str]:
    """Files marked skip-worktree or assume-unchanged whose content differs from the index."""
    def entries(*flags: str) -> list[str]:
        return [os.fsdecode(e) for e in git(root, 'ls-files', '-z', *flags).split(b'\0') if e]
    marked = [e[2:] for e in entries('-v') if (e[0] == 'S' or e[0].islower())
              and ((root / e[2:]).is_symlink() or (root / e[2:]).is_file())]
    if not marked:
        return []

    def content(name: str) -> str:
        if (root / name).is_symlink():
            target = os.fsencode(os.readlink(root / name))
            return git(root, 'hash-object', '--stdin', stdin=target).decode().strip()
        return git(root, 'hash-object', '--', name).decode().strip()
    known = {name: meta.split()[1] for meta, name in (e.split('\t', 1) for e in entries('-s'))}
    return [f' M {name} (hidden by skip-worktree or assume-unchanged)' for name in marked
            if content(name) != known[name]]


def active_record(root: Path) -> tuple[Path, dict] | None:
    for path in sorted(records_dir(root).glob('*/state.json')):
        state = load_state(path.parent)
        if state['stage'] != 'closed':
            return path.parent, state
    return None


def find_task() -> tuple[Path, dict]:
    """The active task without further checks, so that a damaged one can still be closed."""
    found = active_record(toplevel())
    if not found:
        raise TeamTaskError('no active task here. Start with: check')
    return found


def context() -> tuple[Path, dict, dict]:
    """The active record, its state and its brief; refuse a wrong place or an edited brief."""
    root = toplevel()
    record, state = find_task()
    if state['root'] != str(root):
        raise TeamTaskError(f"this task belongs to {state['root']}; run the command from there")
    if state['branch'] != current_branch(root):
        raise TeamTaskError(f"this task belongs to branch {state['branch']}")
    path = record / 'brief.json'
    if not path.is_file() or sha(path) != state['hashes']['brief']:
        raise TeamTaskError('brief.json changed after it was shown to the user; '
                            'restore it, or end this task with report and close, then start again')
    brief = read_json(path, 'brief')
    if sha(path) != state['hashes']['brief']:
        raise TeamTaskError('brief.json is changing right now')
    return record, state, brief


def refuse_code_changes(record: Path, state: dict) -> dict:
    now_there = fingerprint(Path(state['root']))
    changed = changed_paths(json.loads((record / 'fingerprint.json').read_text(encoding='utf-8')),
                            now_there)
    if changed:
        raise TeamTaskError('code changed before the plan was approved: ' + ', '.join(changed[:20]))
    return now_there


# --- check and start -----------------------------------------------------------------------

def gate_start(root: Path, purpose: str, allow_draft: bool) -> Path | None:
    """Refuse an unsuitable starting point; return an unapproved draft that may be replaced."""
    bootstrap = (f"/repo-workflow:task-bootstrap {purpose or '<purpose>'}\n"
                 'Without the repo-workflow plugin, run this instead and continue in the new folder:\n'
                 f'git worktree add -b task/<name> {shlex.quote(str(worktree_home(root)))}/<name>')
    branch = current_branch(root)
    if not branch or branch in default_branches(root):
        raise TeamTaskError(f"not on a task branch (now: {branch or 'detached HEAD'}). "
                            f'Paste this to create one:\n{bootstrap}')
    dirty = dirty_paths(root)
    if dirty:
        raise TeamTaskError('the working tree has uncommitted changes:\n' + '\n'.join(dirty[:20])
                            + f'\nCommit them first, or start in a clean worktree:\n{bootstrap}')
    found = active_record(root)
    if not found:
        return None
    record, state = found
    if allow_draft and state['stage'] == 'draft' and state['root'] == str(root):
        return record
    raise TeamTaskError(f"task {record.name} is still active (stage: {state['stage']}). "
                        'Finish it, or: report, then close --decision "<their words>"')


def survey_tools() -> tuple[dict[str, str], list[str], list[str]]:
    """Look for every program we need: (who plays each role, notes, problems)."""
    agents, notes, problems = {}, [], []
    if not (shutil.which('gitleaks') or shutil.which('trufflehog')):
        problems.append('no secret scanner is installed, so nothing may be sent. '
                        'Install one, for example: brew install gitleaks')
    for role, title in ROLES.items():
        agents[role] = 'cli' if shutil.which(role) else 'subagent'
        if agents[role] == 'subagent':
            notes.append(f'{title} is not installed: a new Claude Code subagent will take its place. '
                         f'To use {title} itself, install it first: {INSTALL[role]}')
    if agents['codex'] == 'cli':
        # Installed but not logged in is a setup problem, not a wish to go without Codex.
        try:
            tt_agents.ensure_login(tt_agents.codex_home())
        except TeamTaskError as exc:
            problems.append(str(exc))
    return agents, notes, problems


def gate_tools() -> tuple[dict[str, str], list[str]]:
    agents, notes, problems = survey_tools()
    if problems:
        raise TeamTaskError('\n'.join(problems))
    return agents, notes


def grok_model(brief: dict) -> str:
    """The model that Grok is asked with, or '' when this task does not use Grok."""
    return brief.get('grok_model', '').strip()


def label(state: dict, role: str) -> str:
    if role not in ROLES:
        return PROPOSERS[role]
    return ROLES[role] if state['agents'][role] == 'cli' else f'Claude subagent（代替 {ROLES[role]}）'


def cmd_check(args) -> None:
    agents, notes, problems = survey_tools()
    try:
        gate_start(toplevel(), args.purpose, allow_draft=True)
    except TeamTaskError as exc:
        problems.append(str(exc))
    if problems:
        raise TeamTaskError('\n\n'.join([*problems, *notes]))
    print('\n'.join(['OK: clean task branch, no active task, tools ready', *notes]))


def check_brief(brief: dict, root: Path, agents: dict[str, str]) -> None:
    models = [f'{role}_model' for role in ROLES if agents[role] == 'cli' or brief[f'{role}_model']]
    models += ['grok_model'] if grok_model(brief) else []
    for key in ('title', 'goal', 'test_command', *models):
        if not brief[key].strip():
            raise TeamTaskError(f'brief: {key} is empty')
    if not brief['acceptance']:
        raise TeamTaskError('brief: acceptance needs at least one criterion')
    for key in models:
        if 'gemini' in brief[key].lower():
            raise TeamTaskError(f'brief: {key} is a Gemini model; Gemini is not allowed')
        if not re.fullmatch(r'[A-Za-z0-9][\w.:/+-]*', brief[key]):
            raise TeamTaskError(f'brief: {key} is not a plain model name')
    if 'omp_model' in models and not all(brief['omp_model'].partition('/')[::2]):
        # omp matches a bare name loosely and may pick a model that nobody chose.
        raise TeamTaskError('brief: write omp_model in full as provider/model; `omp models` lists them')
    for name in (*brief['exclude'], *brief['omp_files']):
        if not name.strip('/') or name.startswith('/') or '..' in Path(name).parts:
            raise TeamTaskError(f'brief: use a path inside the repository, not {name!r}')
    for name in brief['exclude']:
        if os.path.normpath(name) == '.':
            raise TeamTaskError('brief: exclude cannot be the whole project')
        if not os.path.lexists(root / name):
            raise TeamTaskError(f'brief: exclude {name!r} matches nothing. '
                                'Use an existing file or folder; patterns are not supported')
        parts = Path(os.path.normpath(name)).parts
        if any((root / Path(*parts[:n + 1])).is_symlink() for n in range(len(parts))):
            raise TeamTaskError(f'brief: exclude {name!r} goes through a link; exclude the real path')
    allowed = set(list_files(root, brief['exclude']))
    for name in brief['omp_files']:
        if name not in allowed or skip_reason(root / name):
            raise TeamTaskError(f'brief: omp cannot get {name!r}: it is missing, ignored, '
                                'withheld, a link, over 1 MiB or not text')


def render_brief(brief: dict, agents: dict[str, str], limits: dict[str, int], outgoing: bool = False) -> str:
    """The brief as text; the outgoing one leaves out the names of the excluded paths."""
    def items(values):
        return '\n'.join(f'- {v}' for v in values) or '- 無'
    state = {'agents': agents}
    names = {role: label(state, role) for role in ROLES}
    models = {'codex': f"`{brief['codex_model']}`，推理強度 {brief['codex_effort']}", 'omp': f"`{brief['omp_model']}`"}
    most = {'codex': 1 + limits['debate'] + limits['review'], 'omp': 1}
    calls = [f'- {names[r]}：{models[r] if agents[r] == "cli" else "與目前 session 相同的模型"}，最多 {most[r]} 次'
             for r in ROLES]
    calls[0] += f"（提案 1 次、辯論最多 {limits['debate']} 次、審查最多 {limits['review']} 輪）"
    external = sum(most[r] for r in ROLES if agents[r] == 'cli')
    grok_data = ''
    if grok_model(brief):
        calls.append(f'- Grok：`{grok_model(brief)}`，最多 1 次（只提案，不參與辯論和審查）。不能用的時候就缺席，不由 subagent 代替')
        external += 1
        grok_data = ('\n- Grok：和 Codex（或代替它的 subagent）提案時相同的專案副本與任務單，`.env` 和排除的路徑同樣不送。'
                     '對話也會送給另一個 xAI 模型取標題，這一點無法關閉')
    note = '' if 'subagent' not in agents.values() else (
        '\n沒有安裝的工具由全新的 Claude subagent 代替，不算外部呼叫。它和總管是同一家的模型，獨立性較低；'
        '它的讀取範圍只靠指示限制，沒有強制隔離。\n')
    hidden = brief['exclude']
    excluded = (f'{len(hidden)} 個路徑' if outgoing else '、'.join(f'`{v}`' for v in hidden)) if hidden else '無'
    return f"""# 任務：{brief['title']}

## 目標

{brief['goal']}

## 驗收條件

{items(brief['acceptance'])}

## 不能動的範圍

{items(brief['off_limits'])}

## 測試指令（開工前必須能通過）

`{brief['test_command']}`

## 送出的資料

- {names['codex']}：這個 worktree 中 Git 追蹤的檔案，以及未被忽略的新檔案；`.env` 一律不送
- 之後還會送給它：計畫、程式碼差異（包含刪掉的內容）、測試的完整輸出
- 排除：{excluded}。這管不到測試輸出和計畫，所以測試必須使用假資料
- {names['omp']}：{'、'.join(f'`{v}`' for v in brief['omp_files']) or '只有任務單'}{grok_data}

## 模型與次數

{chr(10).join(calls)}

核准這份任務單，等於授權最多 {external} 次外部呼叫。
{note}"""


def prepare_records(root: Path) -> Path:
    """Create the records folder and hide it from Git without touching .gitignore."""
    base, exclude = records_dir(root), common_dir(root) / 'info/exclude'
    base.mkdir(exist_ok=True)
    exclude.parent.mkdir(exist_ok=True)
    text = exclude.read_text(encoding='utf-8') if exclude.exists() else ''
    if f'/{RECORDS}/' not in text.splitlines():
        exclude.write_text(text + ('' if text.endswith('\n') or not text else '\n')
                           + f'/{RECORDS}/\n', encoding='utf-8')
    return base


def cmd_start(args) -> None:
    root = toplevel()
    draft = gate_start(root, '', allow_draft=True)
    agents, _ = gate_tools()
    brief = read_json(Path(args.brief), 'brief')
    check_brief(brief, root, agents)
    base, record = records_dir(root), draft
    if not record:
        slug = re.sub(r'[^\w-]+', '-', brief['title']).strip('-')[:50] or 'task'
        name = f'{datetime.date.today():%Y%m%d}-{slug}'
        record, number = base / name, 1
        while record.exists():
            number += 1
            record = base / f'{name}-{number}'
        record.mkdir(parents=True)
    write_json(record / 'brief.json', brief)
    (record / 'brief.md').write_text(render_brief(brief, agents, LIMITS), encoding='utf-8')
    hashes = {'brief': sha(record / 'brief.json'), 'brief.md': sha(record / 'brief.md')}
    save_state(record, {'version': 1, 'title': brief['title'], 'stage': 'draft', 'stopped': None,
                        'root': str(root), 'branch': current_branch(root), 'base': None,
                        'agents': agents, 'pending': None,
                        'limits': LIMITS, 'extra': {}, 'calls': {}, 'allowed': {}, 'omp': None, 'tests': None,
                        'hashes': hashes, 'started': now()})
    print(f'record: {record}')
    problem = outside_grok.setup_problem() if grok_model(brief) else ''
    if problem:
        print(f'NOTE: Grok cannot be called right now and will be absent unless this is solved before propose: {one_line(problem)}')


# --- approvals -----------------------------------------------------------------------------

def log_approval(record: Path, what: str, quote: str, digest: str) -> None:
    if not quote.strip():
        raise TeamTaskError("--quote must hold the user's own words")
    quoted = '\n'.join(f'> {line}' for line in quote.strip().splitlines())
    with open(record / 'approval.md', 'a', encoding='utf-8') as handle:
        handle.write(f'## {what}\n\n- 時間：{now()}\n- 內容雜湊：{digest}\n\n{quoted}\n\n')


def run_tests(record: Path, root: Path, command: str, name: str) -> int:
    code, output, _ = tt_agents.run(['/bin/sh', '-c', f'exec 2>&1\n{command}'], None, root,
                                    dict(os.environ), tt_agents.CALL_TIMEOUT)
    note = ' (timed out)' if code == tt_agents.TIMED_OUT else ''
    (record / f'tests-{name}.txt').write_text(f'$ {command}\nexit code: {code}{note}\n\n{output}',
                                              encoding='utf-8')
    state = load_state(record)
    state['tests'] = {'name': f'tests-{name}.txt', 'code': code}
    save_state(record, state)
    return code


def cmd_approve(args) -> None:
    record, state, brief = context()
    root = Path(state['root'])
    if not args.quote.strip():
        raise TeamTaskError("--quote must hold the user's own words")
    if args.what == 'brief':
        require(state, 'draft')
        if gate_tools()[0] != state['agents']:
            raise TeamTaskError('the installed tools changed since the brief was written. '
                                'Run start again and show the new brief.md to the user')
        path = record / 'brief.md'
        if not path.is_file() or sha(path) != state['hashes']['brief.md']:
            raise TeamTaskError('brief.md is not the text that start wrote. Run start again and show it to the user')
        if dirty_paths(root):
            raise TeamTaskError('the working tree is no longer clean')
        base = git(root, 'rev-parse', 'HEAD').decode().strip()
        code = run_tests(record, root, brief['test_command'], '0')
        left = dirty_paths(root)
        note = ('\nThe test command left files that Git does not ignore. They would be sent for '
                f"review. Delete them and list them in {common_dir(root)}/info/exclude:\n"
                + '\n'.join(left[:20])) if left else ''
        if code:
            raise TeamTaskError(f'the tests already fail before any work (exit {code}); '
                                f'see {record}/tests-0.txt{note}', EXIT_TESTS)
        if left:
            raise TeamTaskError(note.strip())
        context()  # the brief must still be the one that the user saw
        who = '、'.join(label(state, role) for role in [*ROLES, *(['grok'] if grok_model(brief) else [])])
        log_approval(record, f'任務單（{who}）', args.quote, state['hashes']['brief'])
        (record / 'base-commit.txt').write_text(base + '\n')
        write_json(record / 'withheld.json', withheld_hashes(root, brief['exclude']))
        write_json(record / 'fingerprint.json', fingerprint(root))
        state = load_state(record)
        state.update(stage='briefed', base=base)
    else:
        # A plan may be approved again while work is under way; that is how it can change.
        if state['stage'] == 'debating':
            state['stopped'] = None  # the user decides instead of repeating a debate that failed
        require(state, 'debating', 'debated', 'planned', 'responding', 'reviewed')
        if state['stage'] in ('debating', 'debated'):
            refuse_code_changes(record, state)
        digest = load_plan(record, state)[1]
        log_approval(record, '計畫', args.quote, digest)
        if rounds_done(state, 'review'):
            state['reviewed_plan'] = reviewed_plan(state)  # a record from an older version has none
        state['hashes']['plan'] = digest
        if state['stage'] in ('debating', 'debated'):
            state['stage'] = 'planned'
    save_state(record, state)


def cmd_allow_more(args) -> None:
    """One more debate or review round after the limit; `allow-retry` is for a call that failed."""
    record, state, brief = context()
    kind = args.kind
    require(state, {'debate': 'debated', 'review': 'reviewed'}[kind])
    number = rounds_done(state, kind) + 1
    if number <= allowed_rounds(state, kind):
        raise TeamTaskError(f'{kind} still has a round left; no approval is needed. Next: {next_step(state)}')
    if kind == 'debate':
        stage, needed = 'debating', read_output(record, state, f'{call_name(kind, number - 1)}.json')['verdict'] == 'disagree'
    else:
        left = open_findings(record, state)
        stage, needed = 'responding' if left else 'reviewed', left or changed_since_review(record, state, brief)
    if not needed:
        raise TeamTaskError(f'there is nothing left for another {kind}. Next: {next_step(state)}')
    log_approval(record, f'加跑 {call_name(kind, number)}', args.quote, '-')
    extra = state.get('extra', {})
    state.update(stage=stage, extra={**extra, kind: extra.get(kind, 0) + 1})
    save_state(record, state)


def cmd_allow_retry(args) -> None:
    record, state, _ = context()
    if re.fullmatch(r'debate(-\d+)?|review-\d+', args.stage):
        kind, number = parse_call(args.stage)
        if number > allowed_rounds(state, kind):
            raise TeamTaskError(f'the limit for {kind} is reached, so this is not a retry. Only when the user asks for '
                                f'one more: allow-more --kind {kind} --quote "<their words>"')
    if next_call(state) != args.stage:
        raise TeamTaskError(f"{args.stage} is not the step this task is waiting for "
                            f"(stage: {state['stage']})")
    used = state['calls'].get(args.stage, 0)
    left = used < state['allowed'].get(args.stage, 1)
    if left and not state['stopped']:
        raise TeamTaskError(f'{args.stage} still has a call left; no approval is needed')
    log_approval(record, f'重新呼叫 {args.stage}', args.quote, '-')
    if not left:  # the task can also stop before its call was made
        state['allowed'][args.stage] = used + 1
    state['stopped'] = None
    save_state(record, state)


# --- external calls ------------------------------------------------------------------------

def prompt_text(name: str, where: str) -> str:
    text = (PROMPT_DIR / f'{name}.md').read_text(encoding='utf-8')
    severity = (PROMPT_DIR / 'severity.md').read_text(encoding='utf-8')
    return text.replace('{{WHERE}}', where).replace('{{SEVERITY}}', severity)


def answer_text(folder: Path, kind: str) -> str:
    """What a subagent must know in addition: nothing but this text limits it."""
    return (f'\nYour folder is {folder}. Read only this folder: open nothing outside it, run no code from it, '
            'and change no file. Use no network.\n'
            f'Write your answer as one JSON object to {folder}/answer.json, the only file you may create. '
            f'It must match this JSON Schema:\n{json.dumps(tt_agents.load_schema(kind))}\n'
            'Then reply with one line that says it is written.\n')


READ_ONLY = 'You can read only this folder and cannot write anywhere.'


def describe_folder(folder: Path) -> str:
    names = ', '.join(f'material/{path.name}' for path in sorted((folder / 'material').iterdir()))
    return f'Your folder has repo/ (a filtered copy of the project) and {names}.'


def prepare_codex(folder: Path, state: dict, brief: dict, kind: str, prompt: str, material: dict) -> str:
    """Fill the only folder this role may read; return the prompt."""
    skipped = make_copy(Path(state['root']), folder / 'repo', brief['exclude'])
    (folder / 'material').mkdir()
    if skipped:
        material = {**material, 'not-included.txt':
                    '\n'.join(f"{s['path']}: {s['reason']}" for s in skipped) + '\n'}
    for name, value in material.items():
        data = value if isinstance(value, bytes) else value.encode('utf-8')
        (folder / 'material' / name).write_bytes(data)
    where = describe_folder(folder)
    if state['agents']['codex'] == 'cli':
        text = prompt_text(prompt, f'{where} {READ_ONLY}')
    else:
        text = prompt_text(prompt, where) + answer_text(folder, kind)
    (folder / 'PROMPT.md').write_text(text, encoding='utf-8')  # so that it is scanned as well
    return text


def call_codex(record: Path, folder: Path, brief: dict, stage: str, kind: str, prompt: str) -> dict:
    out = folder.parent / f'{stage}.json'
    argv = tt_agents.codex_argv(folder, tt_agents.SCHEMA_DIR / f'{kind}.json', out,
                                brief['codex_model'], brief['codex_effort'])
    code, stdout, stderr = tt_agents.run(argv, prompt, folder.parent,
                                         tt_agents.codex_env(tt_agents.codex_home()),
                                         tt_agents.CALL_TIMEOUT)
    (record / f'log-{stage}.txt').write_text(f'exit code: {code}\n{stdout}\n{stderr}', encoding='utf-8')
    if code == tt_agents.TIMED_OUT:
        raise TeamTaskError(f'codex timed out after {tt_agents.CALL_TIMEOUT} seconds', EXIT_AGENT)
    if code:
        raise TeamTaskError(f'codex failed (exit {code}); see log-{stage}.txt', EXIT_AGENT)
    return tt_agents.parse_answer(out, kind, 'codex')


def guarded_codex(record: Path, state: dict, stage: str, before: dict, call) -> dict:
    """Run one reserved Codex call; stop when it fails or when files differ from `before`,
    which was taken before the material was collected."""
    root = Path(state['root'])
    try:
        result, problem = call(), None
    except TeamTaskError as exc:
        result, problem = None, str(exc)
    changed = changed_paths(before, fingerprint(root))
    if changed:
        problem = 'files changed during the call: ' + ', '.join(changed[:20])
    if problem:
        raise stop(record, stage, problem)
    return result


def refuse_moved_files(record: Path, state: dict, brief: dict) -> None:
    refuse_moved(Path(state['root']), brief['exclude'],
                 json.loads((record / 'withheld.json').read_text(encoding='utf-8')))


def ensure_codex_ready(brief: dict) -> None:
    home = tt_agents.codex_home()
    tt_agents.ensure_login(home)
    tt_agents.ensure_isolated(home, brief['codex_model'], brief['codex_effort'])


class Workspace:
    """A temporary folder with one subfolder per role. It is removed on exit unless handed over."""

    def __enter__(self) -> Workspace:
        self.base, self.keep = Path(tempfile.mkdtemp(prefix='team-task-')).resolve(), False
        return self

    def __exit__(self, *error) -> None:
        if not self.keep:
            shutil.rmtree(self.base, ignore_errors=True)

    def hand_over(self, record: Path, stage: str, roles: dict[str, str], before: dict, **extra) -> None:
        """Leave the folders of these roles to subagents, which only the lead can start."""
        for path in self.base.iterdir():
            if path.name not in roles:  # for example what Codex answered
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        for role in roles:
            reserve_call(record, 'propose-omp' if role == 'omp' else stage)
        write_json(record / 'pending-fingerprint.json', before)
        state = load_state(record)
        state['pending'] = {'stage': stage, 'folder': str(self.base), 'roles': roles, **extra}
        save_state(record, state)
        self.keep = True


def dispatch_text(state: dict) -> str:
    pending = state['pending']
    lines = ['Start one new Claude Code subagent for each line below, all at once. Never fork this '
             'session and never reuse a subagent. Send exactly this text and add nothing:']
    lines += [f"- {role}: Read {pending['folder']}/{role}/PROMPT.md and follow it." for role in pending['roles']]
    return '\n'.join([*lines, 'After each one ends: ' + ' ; '.join(
        f'submit --role {role}' for role in pending['roles'])])


def drop_pending(record: Path) -> None:
    state = load_state(record)
    if state['pending']:
        shutil.rmtree(state['pending']['folder'], ignore_errors=True)
        state['pending'] = None
        save_state(record, state)


def ask_codex(record: Path, state: dict, brief: dict, stage: str, kind: str, prompt: str,
              material: dict, before: dict, **extra) -> dict | None:
    """Return the answer, or None when a subagent has to give it and `submit` will continue."""
    refuse_moved_files(record, state, brief)
    with Workspace() as work:
        folder = work.base / 'codex'
        text = prepare_codex(folder, state, brief, kind, prompt, material)
        scan([folder])
        if state['agents']['codex'] == 'subagent':
            work.hand_over(record, stage, {'codex': kind}, before, **extra)
            return None
        ensure_codex_ready(brief)
        reserve_call(record, stage)
        return guarded_codex(record, state, stage, before,
                             lambda: call_codex(record, folder, brief, stage, kind, text))


def prepare_omp(folder: Path, state: dict, brief: dict, brief_md: str) -> list[str]:
    folder.mkdir()
    allowed = set(list_files(Path(state['root']), brief['exclude']))
    names, table = [], []
    for number, name in enumerate(brief['omp_files'], 1):
        source = Path(state['root']) / name
        if name not in allowed or skip_reason(source):
            raise TeamTaskError(f'omp file {name!r} can no longer be sent')
        copy = f'file-{number}{source.suffix if re.fullmatch(r"[.][A-Za-z0-9]+", source.suffix) else ""}'
        (folder / copy).write_bytes(source.read_bytes())
        names.append(copy)
        table.append(f'- {copy} is {name}')
    where = 'The task brief is brief.md.' + (
        ' Attached project files:\n' + '\n'.join(table) if table else ' No project files are attached.')
    (folder / 'brief.md').write_text(brief_md, encoding='utf-8')
    ending = answer_text(folder, 'proposal') if state['agents']['omp'] == 'subagent' else (
        '\nReply with one JSON object and nothing else. It must match this JSON Schema:\n'
        f"{json.dumps(tt_agents.load_schema('proposal'))}\n")
    (folder / 'PROMPT.md').write_text(prompt_text('proposal', where) + ending, encoding='utf-8')
    return ['PROMPT.md', 'brief.md', *names]


def call_omp(record: Path, folder: Path, brief: dict, files: list[str], result: dict) -> None:
    try:
        code, stdout, stderr = tt_agents.run(
            tt_agents.omp_argv(folder, files, brief['omp_model']), None, folder, dict(os.environ),
            tt_agents.CALL_TIMEOUT)
        (record / 'log-propose-omp.txt').write_text(f'exit code: {code}\n{stdout}\n{stderr}',
                                                    encoding='utf-8')
        if code:
            raise TeamTaskError('timed out' if code == tt_agents.TIMED_OUT else
                                tt_agents.omp_error(stdout) or f'exit {code}')
        result['data'] = tt_agents.parse_omp(stdout, brief['omp_model'])
    except Exception as exc:  # an absent omp must never stop the task
        result['error'] = str(exc)


def prepare_grok(folder: Path, codex_folder: Path) -> str:
    """Give Grok the same copy and brief as Codex, in a folder of its own; return the prompt."""
    for name in ('repo', 'material'):
        shutil.copytree(codex_folder / name, folder / name)
    text = prompt_text('proposal', f'{describe_folder(folder)} {READ_ONLY}')
    (folder / 'PROMPT.md').write_text(text, encoding='utf-8')  # so that it is scanned as well
    return text


def call_grok(folder: Path, prompt: str, model: str, in_use: contextlib.ExitStack, result: dict) -> None:
    """Runs in a thread, so it leaves state.json alone: a second writer would undo what the first one saved."""
    try:
        with in_use:  # until Grok has ended and not until Codex has, because another task may be waiting for the folder
            reply = outside_grok.call(folder, prompt, tt_agents.load_schema('proposal'), model)
        answer = reply.pop('answer')
        result.update(reply)  # what it cost and left behind counts, even when the answer cannot be saved
        json.dumps(answer, ensure_ascii=False).encode('utf-8')  # JSON can hold half a character, which no file can
        result['answer'] = answer
    except outside_grok.NoAnswer as exc:
        result.update(error=exc.reason, warning=exc.warning)
    except Exception as exc:  # an absent Grok must never stop the task
        result['error'] = f'{type(exc).__name__}: {exc}'


def run_beside(main: Callable[[], dict | None], others: list[Callable[[], None]]) -> dict | None:
    """Run `main` here and the others in threads; return what `main` returns once all have ended.

    When `main` fails the others still finish, because they are paid for. An interruption stops them all, and then too this
    waits for them: each removes what it left behind before it ends.
    """
    all_started, interrupted, ended = threading.Event(), threading.Event(), [threading.Event() for _ in others]

    def one(call: Callable[[], None], done: threading.Event) -> None:
        all_started.wait()
        try:
            if not interrupted.is_set():
                call()
        finally:
            done.set()
    result, failed = None, None
    try:
        for call, done in zip(others, ended):
            threading.Thread(target=one, args=(call, done)).start()
        all_started.set()
        try:
            result = main()
        except Exception as exc:
            failed = exc
        for done in ended:  # not join(): in Python 3.12 a thread whose join was interrupted counts as ended while it still runs
            done.wait()
    except BaseException:
        interrupted.set()
        # More than once, because a call may be just about to start its program.
        while all_started.is_set() and not all(done.is_set() for done in ended):
            tt_agents.stop_all()
            time.sleep(0.05)
        all_started.set()  # those that did start can end now, without a call
        raise
    if failed:
        raise failed
    return result


def save_proposal(record: Path, agent: str, data: dict, **changes) -> None:
    ideas = [{'id': f'{agent}-{n}', **idea} for n, idea in enumerate(data['ideas'], 1)]
    save_output(record, f'proposal-{agent}.json', {**data, 'ideas': ideas}, **changes)


def cmd_propose(args) -> None:
    record, state, brief = context()
    require(state, 'briefed')
    need_text(record / 'proposal-claude.md')
    before = refuse_code_changes(record, state)
    refuse_moved_files(record, state, brief)
    digest = sha(record / 'proposal-claude.md')
    if state['hashes'].setdefault('proposal', digest) != digest:
        raise TeamTaskError('proposal-claude.md changed after the first call; restore it')
    save_state(record, state)
    brief_md = render_brief(brief, state['agents'], limits_of(state), outgoing=True)
    ask_omp = 'propose-omp' not in state['calls']
    wants_grok = grok_model(brief) and state.get('grok') is None
    ask_grok = wants_grok and 'propose-grok' not in state['calls']
    cli = {role: who == 'cli' for role, who in state['agents'].items()}
    with Workspace() as work, contextlib.ExitStack() as grok_folder:
        folders = [work.base / 'codex']
        text = prepare_codex(folders[0], state, brief, 'proposal', 'proposal', {'brief.md': brief_md})
        if ask_omp:
            folders.append(work.base / 'omp')
            files = prepare_omp(work.base / 'omp', state, brief, brief_md)
        if ask_grok:
            folders.append(work.base / 'grok')
            grok_text = prepare_grok(work.base / 'grok', folders[0])
        scan(folders)
        if cli['codex']:
            ensure_codex_ready(brief)
        omp: dict = {}
        grok: dict = {}
        if ask_grok:
            # The last check, so that nothing slow lies between it and the call.
            try:
                grok_folder.enter_context(outside_grok.ready())
            except Exception as exc:  # an absent Grok must never stop the task
                grok['error'] = str(exc)
        others = []
        if cli['codex']:
            reserve_call(record, 'propose')
        if ask_omp and cli['omp']:
            reserve_call(record, 'propose-omp')
            others.append(lambda: call_omp(record, work.base / 'omp', brief, files, omp))
        call_it = ask_grok and not grok
        if call_it:
            reserve_call(record, 'propose-grok')
            others.append(lambda: call_grok(work.base / 'grok', grok_text, grok_model(brief), grok_folder, grok))

        def everybody() -> dict | None:
            try:
                return run_beside(lambda: call_codex(record, folders[0], brief, 'propose', 'proposal', text)
                                  if cli['codex'] else None, others)
            except (KeyboardInterrupt, SystemExit):
                if call_it and 'answer' not in grok:
                    grok['error'] = 'the command was interrupted'
                raise
            finally:
                if ask_omp and cli['omp']:
                    settle_omp(record, omp)
                if ask_grok:
                    settle_grok(record, grok)
        data = guarded_codex(record, state, 'propose', before, everybody)
        if data:
            save_proposal(record, 'codex', data)
        waiting = [role for role in ROLES if not cli[role] and (role == 'codex' or ask_omp)]
        if 'omp' not in waiting and load_state(record)['omp'] is None:
            settle_omp(record, {'error': 'its only attempt was used before this retry'})
        if wants_grok and not ask_grok:
            settle_grok(record, {'error': 'its only attempt was used before this retry'})
        if waiting:
            work.hand_over(record, 'propose', dict.fromkeys(waiting, 'proposal'), before)
    finish_propose(record)


def settle_omp(record: Path, result: dict) -> None:
    state = load_state(record)
    state['omp'] = 'answered' if 'data' in result else 'absent'
    state['omp_error'] = None if 'data' in result else str(result.get('error', 'no answer'))
    save_state(record, state)
    if 'data' in result:
        save_proposal(record, 'omp', result['data'])
    else:
        print(f"{label(state, 'omp')} is absent: {state['omp_error']}. The task continues without it")


def settle_grok(record: Path, result: dict) -> None:
    """Store how Grok did. Its attempt is over then, whatever happens to Codex."""
    answered, warning = 'answer' in result, one_line(result.get('warning', '')) or None
    reason = None if answered else one_line(result.get('error', 'no answer'))
    if answered or result.get('warning') is not None:  # it was called, so the user may want to know at what cost
        cost = result.get('cost_usd')
        (record / 'log-propose-grok.txt').write_text(
            f"model: {result.get('model', 'not reported')}\ncost: {'not reported' if cost is None else f'{cost} USD'}\n"
            f"problem: {reason or 'none'}\nleft behind: {warning or 'nothing'}\n", encoding='utf-8')
    changes = {'grok': 'answered' if answered else 'absent', 'grok_error': reason, 'grok_warning': warning}
    if answered:
        save_proposal(record, 'grok', result['answer'], **changes)
    else:
        save_state(record, {**load_state(record), **changes})
        print(f'Grok is absent: {reason}. The task continues without it')


def finish_propose(record: Path) -> None:
    state = load_state(record)
    if not state['pending']:
        state['stage'] = 'proposed'
        save_state(record, state)


def all_ideas(record: Path, state: dict) -> dict[str, dict]:
    ideas = {}
    for agent in PROPOSERS:
        data = read_output(record, state, f'proposal-{agent}.json')
        for idea in data['ideas'] if data else []:
            ideas[idea['id']] = {**idea, 'source': agent}
    return ideas


def load_plan(record: Path, state: dict) -> tuple[str, str]:
    """Check the plan and return its text with the hash of exactly that text."""
    text = need_text(record / 'plan.md')
    rows, ideas = read_json(record / 'adoptions.json', 'adoptions'), all_ideas(record, state)
    given = [row['idea_id'] for row in rows]
    problems = [f'{i} is not accounted for' for i in ideas if i not in given]
    problems += [f'{i} is not a known idea' for i in given if i not in ideas]
    problems += [f'{i} is listed twice' for i in set(given) if given.count(i) > 1]
    problems += [f"{row['idea_id']} has the wrong source" for row in rows
                 if row['idea_id'] in ideas and ideas[row['idea_id']]['source'] != row['source']]
    problems += [f"{row['idea_id']} has no reason" for row in rows if not row['reason'].strip()]
    if problems:
        raise TeamTaskError('adoptions.json: ' + '; '.join(problems))
    content = json.dumps([text, rows], ensure_ascii=False, sort_keys=True)
    return text, hashlib.sha256(content.encode('utf-8')).hexdigest()


def cmd_debate(args) -> None:
    record, state, brief = context()
    require(state, 'proposed', 'debating')
    if sha(record / 'proposal-claude.md') != state['hashes']['proposal']:
        raise TeamTaskError('proposal-claude.md changed after the other proposals arrived; restore it')
    before = refuse_code_changes(record, state)
    plan, done = load_plan(record, state)[0], rounds_done(state, 'debate')
    material = {'brief.md': render_brief(brief, state['agents'], limits_of(state), outgoing=True), 'plan.md': plan}
    if done:
        earlier = record / f'plan-debated-{done}.md'
        if earlier.is_file():  # an older version did not keep it
            material['previous-plan.md'] = earlier.read_text(encoding='utf-8')
            if material['previous-plan.md'] == plan:
                raise TeamTaskError(f"plan.md is still the one that was debated. {next_step(state)}")
        answer = read_output(record, state, f"{call_name('debate', done)}.json")
        material['previous-debate.json'] = json.dumps(answer, ensure_ascii=False, indent=2)
    (record / f'plan-debated-{done + 1}.md').write_text(plan, encoding='utf-8')
    stage = call_name('debate', done + 1)
    data = ask_codex(record, state, brief, stage, 'debate', 'debate', material, before)
    if data:
        finish_debate(record, done + 1, data)


def finish_debate(record: Path, number: int, data: dict) -> None:
    again = data['verdict'] == 'disagree' and number < allowed_rounds(load_state(record), 'debate')
    save_output(record, f"{call_name('debate', number)}.json", data, stage='debating' if again else 'debated')
    print(f"debate {number}: {data['verdict']}")


def still_open(earlier: list[dict], data: dict) -> list[dict]:
    """What is unsettled after a round. Only a clear "resolved" settles an earlier finding."""
    settled = {p['id'] for p in data['prior'] if p['status'] == 'resolved'}
    return [f for f in earlier if f['id'] not in settled] + [f for f in data['findings'] if f['severity'] in SEVERE]


def open_findings(record: Path, state: dict) -> list[dict]:
    """The blocker and major findings that no round has settled yet, with their first ids."""
    found: list[dict] = []
    for number in range(1, rounds_done(state, 'review') + 1):
        found = still_open(found, read_output(record, state, f'review-{number}.json'))
    return found


def reviewed_plan(state: dict) -> str:
    """The hash of the approved plan that the last round was based on."""
    return state.get('reviewed_plan', state['hashes']['plan'])


def changed_since_review(record: Path, state: dict, brief: dict) -> bool:
    """Whether another round would see anything new. Files that are never sent do not count."""
    last = (record / f"diff-{rounds_done(state, 'review')}.patch").read_bytes()
    return (review_diff(Path(state['root']), state['base'], brief['exclude'])[0] != last
            or state['hashes']['plan'] != reviewed_plan(state))


def check_response(record: Path, number: int, severe: list[dict]) -> list[dict]:
    name = f'response-{number}.json'
    rows = read_json(record / name, 'response')
    wanted, given = [f['id'] for f in severe], [row['id'] for row in rows]
    if sorted(wanted) != sorted(given):
        raise TeamTaskError(f'{name} must answer {wanted} exactly once each; it has {given}')
    for row in rows:
        if not row['evidence'].strip():
            raise TeamTaskError(f"{name}: {row['id']} needs evidence")
    return rows


def cmd_review(args) -> None:
    record, state, brief = context()
    require(state, 'planned', 'responding', 'reviewed')
    root, done = Path(state['root']), rounds_done(state, 'review')
    number = done + 1
    plan, digest = load_plan(record, state)
    if digest != state['hashes']['plan']:
        raise TeamTaskError('the plan changed after it was approved. Show it to the user, then: '
                            'approve plan --quote "<their words>"')
    earlier = open_findings(record, state)
    if state['stage'] == 'reviewed':
        if not earlier and not changed_since_review(record, state, brief):
            raise TeamTaskError(f'this code and plan were already reviewed. Next: {next_step(state)}')
        if number > allowed_rounds(state, 'review'):
            raise TeamTaskError(f'all {done} rounds are used. Run report and show it to the user. Only when they '
                                'ask for one more round: allow-more --kind review --quote "<their words>"')
    response = check_response(record, done, earlier) if earlier else []
    code = run_tests(record, root, brief['test_command'], str(number))
    if code:
        raise TeamTaskError(f'the tests fail (exit {code}), so nothing was sent; '
                            f'see {record}/tests-{number}.txt', EXIT_TESTS)
    before = fingerprint(root)
    diff, unsent = review_diff(root, state['base'], brief['exclude'])
    if not diff.strip():
        raise TeamTaskError('there is no change to review')
    (record / f'diff-{number}.patch').write_bytes(diff)
    tests = (record / f'tests-{number}.txt').read_text(encoding='utf-8')
    if len(tests) > MAX_TEST_OUTPUT:
        tests = tests[:2000] + '\n[... shortened ...]\n' + tests[-MAX_TEST_OUTPUT:]
    material = {'brief.md': render_brief(brief, state['agents'], limits_of(state), outgoing=True), 'plan.md': plan,
                'diff.patch': diff, 'tests.txt': tests}
    unseen = [n for n in unsent if not is_withheld(n, brief['exclude'])]
    if unsent:
        held = len(unsent) - len(unseen)
        note = [f'{held} more changed files are withheld by rule; their names are not given.'] if held else []
        material['changed-but-not-shown.txt'] = '\n'.join([*unseen, *note]) + '\n'
    if done and state['hashes']['plan'] != reviewed_plan(state):
        material['plan-changed.txt'] = (
            'The plan changed after the last round. Check the whole diff.patch against the new plan.md, '
            'not only what changed since the last round.\n')
    if done:
        material.update({
            'findings.json': json.dumps(earlier, ensure_ascii=False, indent=2),
            'response.json': json.dumps(response, ensure_ascii=False, indent=2),
            'previous-diff.patch': (record / f'diff-{done}.patch').read_bytes()})
    stage = call_name('review', number)
    prior = [f['id'] for f in earlier]
    data = ask_codex(record, state, brief, stage, 'review', 'code-followup' if done else 'code-round1', material, before,
                     unsent=unsent, prior=prior)
    if not data:
        return
    if done:
        try:
            tt_agents.require_prior(data, prior)
        except TeamTaskError as exc:
            raise stop(record, stage, str(exc))
    finish_review(record, number, data, before, unsent)


def finish_review(record: Path, number: int, data: dict, before: dict, unsent: list[str]) -> None:
    findings = tt_agents.normalize_findings(data, number)
    result, state = {'findings': findings, 'prior': data['prior']}, load_state(record)
    left = still_open(open_findings(record, state), result)
    severe = [f for f in findings if f['severity'] in SEVERE]
    write_json(record / 'reviewed-fingerprint.json', before)
    save_output(record, f"{call_name('review', number)}.json", result, unsent=unsent,
                reviewed_plan=state['hashes']['plan'],
                stage='responding' if left and number < allowed_rounds(state, 'review') else 'reviewed')
    print(f'round {number}: {len(severe)} blocker/major, {len(findings) - len(severe)} minor, '
          f'{len(left) - len(severe)} earlier still open')


def cmd_submit(args) -> None:
    """Take the answer that a subagent wrote and continue exactly as after a real call."""
    record, state, _ = context()
    pending, role = state['pending'], args.role
    if not pending or role not in pending['roles']:
        raise TeamTaskError(f'nothing is awaited from {role}')
    stage, kind = pending['stage'], pending['roles'][role]
    before = json.loads((record / 'pending-fingerprint.json').read_text(encoding='utf-8'))
    changed = changed_paths(before, fingerprint(Path(state['root'])))
    reason = 'files changed while the subagent worked: ' + ', '.join(changed[:20])
    if changed and not (role == 'omp' and 'codex' not in pending['roles']):
        raise stop(record, stage, reason)
    if changed:
        # Codex has answered already. Losing omp is enough; the next step refuses until the files are back.
        result = {'error': reason}
    elif args.failed is not None:
        if not args.failed.strip():
            raise TeamTaskError('--failed must hold the reason')
        if role == 'codex':
            raise stop(record, stage, f'the subagent failed: {args.failed}')
        result = {'error': args.failed}
    else:
        path = Path(pending['folder']) / role / 'answer.json'
        try:
            result = {'data': tt_agents.parse_answer(path, kind, 'the subagent')}
            if parse_call(stage)[0] == 'review' and parse_call(stage)[1] > 1:
                tt_agents.require_prior(result['data'], pending['prior'])
        except TeamTaskError as exc:
            # No outside call is at stake, so the same subagent may correct its own answer.
            raise TeamTaskError(f'{path} cannot be used: {exc}\nLet the same subagent correct it, do not '
                                f'edit it yourself, then: submit --role {role}')
    if role == 'omp':
        settle_omp(record, result)
    elif stage == 'propose':
        save_proposal(record, 'codex', result['data'])
    state = load_state(record)
    del state['pending']['roles'][role]
    save_state(record, state)
    if not state['pending']['roles']:
        drop_pending(record)
    if stage == 'propose':
        finish_propose(record)
    elif parse_call(stage)[0] == 'debate':
        finish_debate(record, parse_call(stage)[1], result['data'])
    else:
        finish_review(record, parse_call(stage)[1], result['data'], before, pending['unsent'])


# --- report and close ----------------------------------------------------------------------

def describe(finding: dict) -> str:
    was = f"，原為 {finding['downgraded_from']}，因缺少證據而降級" if 'downgraded_from' in finding else ''
    return (f"- **{finding['id']}（{finding['severity']}{was}）** `{finding['file']}:{finding['line']}`："
            f"{finding['problem']} 影響：{finding['impact']}")


def code_state(state: dict) -> dict | None:
    root = Path(state['root'])
    # A plain folder with the old name is not the worktree any more.
    return fingerprint(root) if (root / '.git').exists() else None


def listed(names: list[str]) -> str:
    more = f'…另有 {len(names) - 20} 個' if len(names) > 20 else ''
    return '、'.join(f'`{n}`' for n in names[:20]) + more


def report_key(record: Path, state: dict) -> str:
    """Identifies what a report describes, so that an outdated one cannot close the task."""
    plan = [sha(p) for p in (record / 'plan.md', record / 'adoptions.json') if p.is_file()]
    parts = [plan, state['stage'], state['stopped'], state['pending'], state['calls'], state.get('extra'),
             state['tests'], code_state(state), state['hashes'].get('plan'), state.get('reviewed_plan')]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode('utf-8')).hexdigest()


def count_calls(state: dict) -> str:
    used = {'cli': 0, 'subagent': 0}
    for stage, number in state['calls'].items():
        # Nobody stands in for Grok, so its call was always an external one.
        used['cli' if stage == 'propose-grok' else state['agents']['omp' if stage == 'propose-omp' else 'codex']] += number
    return f"外部呼叫 {used['cli']} 次" + (f"，Claude subagent {used['subagent']} 次" if used['subagent'] else '')


def count_rounds(state: dict) -> str:
    extra = sum(max(0, rounds_done(state, kind) - limit) for kind, limit in limits_of(state).items())
    return (f"辯論 {rounds_done(state, 'debate')} 次，審查 {rounds_done(state, 'review')} 輪"
            + (f'，其中你同意加跑 {extra} 次' if extra else ''))


def irregularities(record: Path, state: dict) -> list[str]:
    """Everything that makes the result less than a complete review of the current code."""
    found = []
    if state['stage'] != 'reviewed' or state['stopped'] or state['pending']:
        reason = (state['stopped']['reason'] if state['stopped'] else
                  '還在等 subagent 回答' if state['pending'] else f"目前階段是 {state['stage']}")
        found.append(f'- 流程中途停止，審查沒有完成：{reason}')
    awaited = (state['pending'] or {}).get('stage')
    for name in state['calls']:
        if name.startswith('propose') or name == awaited or f'{name}.json' in state['hashes']:
            continue
        kind, number = parse_call(name)
        what = f'第 {number} 次辯論' if kind == 'debate' else f'第 {number} 輪審查'
        found.append(f"- {what}沒有取得結果：呼叫出錯或中途中斷。那一次送出的內容不能算 {label(state, 'codex')} 審查過或同意過")
    replaced = [ROLES[role] for role in ROLES if state['agents'][role] == 'subagent']
    if replaced:
        found.append(f"- 這次沒有安裝 {' 和 '.join(replaced)}，由 Claude subagent 代替。它和總管是同一家的模型，"
                     '可能有相同的盲點；讀取範圍也只靠指示限制，沒有強制隔離')
    path = record / 'brief.json'
    if not path.is_file() or sha(path) != state['hashes']['brief']:
        found.append('- `brief.json` 在核准後被改過，與你看過的任務單不同')
    if 'plan' in state['hashes']:
        try:
            same = load_plan(record, state)[1] == state['hashes']['plan']
        except TeamTaskError:
            same = False
        if not same:
            found.append('- `plan.md` 或 `adoptions.json` 在核准後被改過，與你核准的計畫不同')
        if rounds_done(state, 'review') and state['hashes']['plan'] != reviewed_plan(state):
            found.append('- 計畫在最後一次審查後重新核准過，程式碼還沒有依新計畫審查')
    current, reviewed = code_state(state), record / 'reviewed-fingerprint.json'
    if current is None:
        found.append(f"- worktree 已經不存在：`{state['root']}`")
    elif reviewed.exists():
        later = changed_paths(json.loads(reviewed.read_text(encoding='utf-8')), current)
        if later:
            found.append('- 這些檔案在最後一次審查後又有變更，沒有審查過：'
                         + listed(later))
    if state.get('unsent'):
        found.append(f"- 這些變更沒有送給 {label(state, 'codex')} 審查（排除、非文字、過大或子 repo）："
                     + listed(state['unsent']))
    if state.get('grok_warning'):
        found.append(f"- Grok 的資料夾裡可能還留著專案內容，請你看過後自己刪除：{state['grok_warning']}")
    return found


def cmd_report(args) -> None:
    record, state = find_task()
    decide, fixed, adopted = irregularities(record, state), [], []
    reviewer = label(state, 'codex')

    def load(read, *names):
        try:
            return read(record, *names)
        except TeamTaskError as exc:
            decide.append(f'- 紀錄有問題：{exc}')
            return None
    debates = rounds_done(state, 'debate')
    debate = load(read_output, state, f"{call_name('debate', debates)}.json") if debates else None
    if debate and debate['verdict'] == 'disagree':
        head = (f'核准計畫時 {reviewer} 仍有不同意見，請確認裁決已落實' if 'plan' in state['hashes']
                else f'{reviewer} 仍不同意計畫')
        decide.append(f"- {head}：{'、'.join(p['topic'] for p in debate['points']) or '沒有說明'}")
    findings, prior, actions = [], {}, {}  # prior and actions keep what the latest round said about each finding
    for number in range(1, rounds_done(state, 'review') + 1):
        data = load(read_output, state, f'review-{number}.json') or {'findings': [], 'prior': []}
        findings += data['findings']
        if number == 1:
            continue  # nothing earlier to settle; an answer that claims so would hide its own finding
        prior.update({p['id']: {**p, 'round': number} for p in data['prior']})
        if data['prior']:
            rows = load(lambda folder: read_json(folder / f'response-{number - 1}.json', 'response')) or []
            actions.update({row['id']: row['action'] for row in rows})
    for finding in (f for f in findings if f['severity'] in SEVERE):
        answer = prior.get(finding['id'])
        if not answer or answer['status'] == 'unresolved':
            extra = f" {reviewer} 第 {answer['round']} 輪：{answer['reason']}" if answer else ''
            decide.append(describe(finding) + extra)
        elif actions.get(finding['id']) == 'fixed':
            fixed.append(describe(finding) + f"（第 {answer['round']} 輪確認）")
        else:
            fixed.append(describe(finding) + f"（未修改：Claude 反駁，{reviewer} 在第 {answer['round']} 輪接受。"
                                             f"{answer['reason']}）")
    tests = '尚未執行'
    if state['tests']:
        passed = '通過' if state['tests']['code'] == 0 else f"失敗（exit {state['tests']['code']}）"
        tests = f"- {passed}，原始輸出：`{state['tests']['name']}`"
    if (record / 'adoptions.json').exists():
        ideas = load(all_ideas, state) or {}
        rows = load(lambda folder: read_json(folder / 'adoptions.json', 'adoptions')) or []
        adopted = [f"- {label(state, row['source'])}：{ideas[row['idea_id']]['title']}（{row['reason']}）"
                   for row in rows if row['adopted'] and row['idea_id'] in ideas]
    if state['omp'] == 'absent':
        adopted.append(f"- {label(state, 'omp')} 缺席：呼叫失敗或回覆不能用，這次沒有它的意見。原因：{state['omp_error']}")
    if state.get('grok') == 'absent':
        adopted.append(f"- {label(state, 'grok')} 缺席：這次沒有它的意見，也沒有人代替。原因：{state['grok_error']}")
    minors = [describe(f) for f in findings if f['severity'] == 'minor']
    text = f"# 報告：{state['title']}\n\n{count_calls(state)}。{count_rounds(state)}。\n"
    for head, lines in (('需要你決定的事', decide), ('已修正的重大問題', fixed), ('測試結果', [tests]),
                        ('未處理的 minor', minors), ('各 AI 被採納的意見', adopted)):
        text += f'\n## {head}\n\n' + ('\n'.join(lines) or '沒有') + '\n'
    (record / 'report.md').write_text(text, encoding='utf-8')
    state['report'] = report_key(record, state)
    state['hashes']['report.md'] = sha(record / 'report.md')
    save_state(record, state)
    print(f'report: {record}/report.md')


def cmd_close(args) -> None:
    record, state = find_task()
    need_text(record / 'report.md')
    if state.get('report') != report_key(record, state) or sha(record / 'report.md') != state['hashes']['report.md']:
        raise TeamTaskError('report.md is out of date. Run report again and show it to the user')
    if not args.decision.strip():
        raise TeamTaskError("--decision must hold the user's own words")
    drop_pending(record)
    state = load_state(record)
    (record / 'decision.md').write_text(f'# 裁決\n\n- 時間：{now()}\n\n{args.decision.strip()}\n',
                                        encoding='utf-8')
    state['stage'] = 'closed'
    save_state(record, state)


def cmd_status(args) -> None:
    record, state = find_task()
    print(f"record: {record}\nworktree: {state['root']}\nstage: {state['stage']}\ncalls: {state['calls']}")
    print('rounds: ' + ', '.join(f'{kind} {rounds_done(state, kind)}/{allowed_rounds(state, kind)}' for kind in LIMITS))
    if state['pending']:
        print(dispatch_text(state))
    if state['stopped']:
        print(f"stopped at {state['stopped']['stage']}: {state['stopped']['reason']}")


# --- command line --------------------------------------------------------------------------

def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog='team_task.py', description=__doc__.splitlines()[0])
    sub = root.add_subparsers(dest='command', required=True)
    sub.add_parser('check').add_argument('--purpose', default='')
    sub.add_parser('start').add_argument('--brief', required=True)
    approve = sub.add_parser('approve')
    approve.add_argument('what', choices=('brief', 'plan'))
    approve.add_argument('--quote', required=True)
    retry = sub.add_parser('allow-retry')
    retry.add_argument('--stage', required=True)
    retry.add_argument('--quote', required=True)
    more = sub.add_parser('allow-more')
    more.add_argument('--kind', choices=tuple(LIMITS), required=True)
    more.add_argument('--quote', required=True)
    submit = sub.add_parser('submit')
    submit.add_argument('--role', choices=tuple(ROLES), required=True)
    submit.add_argument('--failed', metavar='REASON')
    for name in ('propose', 'debate', 'review', 'report', 'status'):
        sub.add_parser(name)
    sub.add_parser('close').add_argument('--decision', required=True)
    return root


COMMANDS = {'check': cmd_check, 'start': cmd_start, 'approve': cmd_approve, 'propose': cmd_propose,
            'debate': cmd_debate, 'review': cmd_review, 'submit': cmd_submit, 'allow-retry': cmd_allow_retry,
            'allow-more': cmd_allow_more,
            'report': cmd_report, 'close': cmd_close, 'status': cmd_status}


@contextlib.contextmanager
def one_interruption():
    """The first Ctrl-C or request to end stops the agents and the command; a second one cannot disturb the cleaning up."""
    # A shell starts programs in the background with Ctrl-C ignored, and that stays so.
    before = {number: signal.getsignal(number) for number in ENDING
              if number != signal.SIGINT or signal.getsignal(number) is signal.default_int_handler}

    def interrupt(number, frame) -> None:
        for other in before:
            signal.signal(other, signal.SIG_IGN)
        # Without this, a killed command would leave the agents running with no time limit.
        tt_agents.stop_all()
        raise KeyboardInterrupt if number == signal.SIGINT else SystemExit(128 + number)
    for number in before:
        signal.signal(number, interrupt)
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler or signal.SIG_DFL)  # None: it was not set from Python


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    with one_interruption():
        return run_command(args)


def run_command(args: argparse.Namespace) -> int:
    command = COMMANDS[args.command]
    try:
        if args.command in ('check', 'status'):
            command(args)
        else:
            root = toplevel()
            folder = prepare_records(root) if args.command == 'start' else find_task()[0].parent
            with command_lock(folder):
                command(args)
        if args.command not in ('check', 'close'):
            state = active_record(toplevel())[1]
            if state['stopped']:
                print('next: show report.md to the user and wait for the decision')
            elif not state['pending']:
                print(f"next: {next_step(state)}")
            elif args.command == 'submit':
                print('still awaited: ' + ' ; '.join(f'submit --role {r}' for r in state['pending']['roles']))
            elif args.command != 'status':
                print(dispatch_text(state))
    except TeamTaskError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return exc.code
    return 0


if __name__ == '__main__':
    sys.exit(main())
