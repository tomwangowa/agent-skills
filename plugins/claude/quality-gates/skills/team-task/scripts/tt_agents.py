"""Agent side of team-task: command lines, the process runner and output validation."""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import tempfile
from pathlib import Path

from tt_repo import EXIT_AGENT, EXIT_GATE, TeamTaskError

SCHEMA_DIR = Path(__file__).resolve().parents[1] / 'schema'
CALL_TIMEOUT = 600
TIMED_OUT = 124
DEFAULT_CODEX_HOME = '~/.codex-team-task'
# Everything that could reach outside the sandbox: account connectors, browsers, sub-agents,
# file viewers that do not go through the shell.
DISABLED_FEATURES = ('apps', 'plugins', 'remote_plugin', 'browser_use', 'computer_use',
                     'multi_agent', 'image_generation', 'memories', 'hooks', 'goals',
                     'tool_suggest', 'view_image')
PASSED_ENV = ('PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM', 'TMPDIR',
              'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY', 'https_proxy', 'http_proxy', 'no_proxy',
              'SSL_CERT_FILE', 'SSL_CERT_DIR', 'CODEX_CA_CERTIFICATE')
_FENCE = re.compile(r'```(?:json)?[ \t]*\n(.*)\n[ \t]*```', re.DOTALL)


def codex_home() -> Path:
    return Path(os.environ.get('TEAM_TASK_CODEX_HOME') or DEFAULT_CODEX_HOME).expanduser()


def codex_env(home: Path) -> dict:
    """Pass on only what Codex needs to run: it can print its environment, tokens included."""
    return {**{k: os.environ[k] for k in PASSED_ENV if k in os.environ}, 'CODEX_HOME': str(home)}


def codex_argv(copy: Path, schema: Path, out: Path, model: str, effort: str) -> list[str]:
    """Codex may read only `copy`. Never add -s/--sandbox here: it cancels the profile."""
    profile = ('permissions.tt={filesystem={":minimal"="read",":slash_tmp"="deny",'
               f'":tmpdir"="deny",{json.dumps(str(copy), ensure_ascii=False)}="read"}},'
               'network={enabled=false}}')
    argv = ['codex', 'exec', '-C', str(copy), '--skip-git-repo-check', '--ephemeral',
            '--ignore-user-config', '--ignore-rules', '--strict-config',
            '-m', model, '--effort', effort, '--web-search', 'disabled', '--no-subagents',
            '-c', profile, '-c', 'default_permissions="tt"', '-c', 'approval_policy="never"',
            '-c', 'project_doc_max_bytes=0', '-c', 'skills.include_instructions=false',
            # Proxy settings may hold a password: Codex needs them, its commands do not.
            '-c', 'shell_environment_policy.inherit="core"']
    for feature in DISABLED_FEATURES:
        argv += ['--disable', feature]
    return argv + ['--output-schema', str(schema), '-o', str(out), '-']


def omp_argv(workdir: Path, files: list[str], model: str) -> list[str]:
    return ['omp', '-p', '--model', model, '--cwd', str(workdir), '--no-tools', '--no-session',
            '--no-context-files', '--no-skills', '--no-rules', '--offline', '--mode', 'json',
            '--max-cost', '1', *(f'@{name}' for name in files)]


def _descendants(pid: int) -> list[int]:
    listing = subprocess.run(['ps', '-axo', 'pid=,ppid='], capture_output=True, text=True).stdout
    children: dict[int, list[int]] = {}
    for line in listing.splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    found, queue = [], [pid]
    while queue:
        for child in children.get(queue.pop(), []):
            found.append(child)
            queue.append(child)
    return found


def _kill_tree(process: subprocess.Popen) -> None:
    # Commands started by an agent may sit in their own session, so the process group alone is
    # not enough; a child whose parent already ended is only reachable through the group.
    targets = [process.pid, *_descendants(process.pid)] if process.poll() is None else []
    for kill, pid in [*((os.kill, pid) for pid in targets), (os.killpg, process.pid)]:
        try:
            kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


_running: set[subprocess.Popen] = set()


def run(argv: list[str], stdin: str | None, cwd: Path, env: dict,
        timeout: int = CALL_TIMEOUT) -> tuple[int, str, str]:
    """Run a program; return (exit code, stdout, stderr). Nothing it started outlives it.

    Output goes to files, not pipes: a background process that keeps a pipe open would
    otherwise block us long after the program itself has ended.
    """
    with (tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out,
          tempfile.TemporaryFile() as err):
        given.write((stdin or '').encode('utf-8'))
        given.seek(0)
        try:
            process = subprocess.Popen(argv, cwd=cwd, env=env, start_new_session=True,
                                       stdin=given, stdout=out, stderr=err)
        except OSError as exc:
            return 127, '', f'cannot start {argv[0]}: {exc.strerror}'
        _running.add(process)
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = TIMED_OUT
        except BaseException:
            # Interrupted: stop every call, also the one another thread is waiting for.
            stop_all()
            raise
        finally:
            _kill_tree(process)
            process.wait()
            _running.discard(process)
        texts = []
        for handle in (out, err):
            handle.seek(0)
            texts.append(handle.read().decode('utf-8', 'replace'))
        return code, texts[0], texts[1]


def stop_all() -> None:
    for process in list(_running):
        _kill_tree(process)


def load_schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f'{name}.json').read_text(encoding='utf-8'))


_TYPES = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'integer': int}


def validate(value, schema: dict, where: str = 'value') -> None:
    """Check the JSON Schema subset used in schema/; raise ValueError with the location."""
    kind = schema['type']
    if not isinstance(value, _TYPES[kind]) or (kind == 'integer' and isinstance(value, bool)):
        raise ValueError(f'{where} must be of type {kind}')
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError(f"{where} must be one of {', '.join(schema['enum'])}")
    if kind == 'object':
        missing = [k for k in schema['required'] if k not in value]
        extra = [k for k in value if k not in schema['properties']]
        if missing or extra:
            raise ValueError(f'{where}: missing {missing}, unknown {extra}')
        for key, sub in schema['properties'].items():
            if key in value:
                validate(value[key], sub, f'{where}.{key}')
    if kind == 'array':
        for index, item in enumerate(value):
            validate(item, schema['items'], f'{where}[{index}]')


def _parse(text: str, kind: str, agent: str) -> dict:
    body = text.strip()
    fenced = _FENCE.fullmatch(body)
    try:
        data = json.loads(fenced.group(1) if fenced else body)
        validate(data, load_schema(kind), kind)
    except ValueError as exc:
        raise TeamTaskError(f'{agent} returned an invalid {kind}: {exc}', EXIT_AGENT)
    return data


def parse_answer(out: Path, kind: str, agent: str) -> dict:
    try:
        text = Path(out).read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        raise TeamTaskError(f'{agent} wrote no usable {kind}: {exc}', EXIT_AGENT)
    return _parse(text, kind, agent)


def parse_omp(stdout: str, model: str | None = None) -> dict:
    """Read the final answer; with `model` (provider/name), refuse one from another model."""
    end = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('type') == 'agent_end':
            end = event
    try:
        # A reasoning model puts its thinking first, so pick text items by type.
        last = end['messages'][-1]
        text = ''.join(part['text'] for part in last['content']
                       if part.get('type') == 'text')
    except (AttributeError, IndexError, KeyError, TypeError):
        raise TeamTaskError('omp output has no final message', EXIT_AGENT)
    used = last.get('model')
    name = model.split('/', 1)[1] if model else ''
    # A suffix such as ":high" sets the effort and is not part of the reported name.
    if model and used and used not in (model, name, name.rpartition(':')[0]):
        raise TeamTaskError(f'omp used the model {used}, not {model}', EXIT_AGENT)
    return _parse(text, 'proposal', 'omp')


def omp_error(stdout: str) -> str:
    """The last error that omp reported, first line only: the rest holds local paths."""
    found = ''
    for line in stdout.splitlines():
        try:
            message = json.loads(line).get('message') or {}
            found = str(message.get('errorMessage') or found)
        except (ValueError, AttributeError):
            continue
    return found.strip().split('\n')[0][:300]


def normalize_findings(data: dict, round_no: int) -> list[dict]:
    """Assign ids here, not in the model, and cap findings without evidence at minor."""
    result = []
    for number, finding in enumerate(data['findings'], 1):
        item = {'id': f'R{round_no}-{number}', 'status': 'new', **finding}
        if not finding['evidence'].strip() and finding['severity'] != 'minor':
            item.update(severity='minor', downgraded_from=finding['severity'])
        result.append(item)
    return result


def require_prior(data: dict, ids: list[str]) -> None:
    got = [entry['id'] for entry in data['prior']]
    if sorted(got) != sorted(ids):
        raise TeamTaskError(f'codex must answer each earlier finding exactly once: '
                            f'expected {sorted(ids)}, got {sorted(got)}', EXIT_AGENT)


def ensure_login(home: Path) -> None:
    hint = (f'Ask the user to run this once: mkdir -p {home} && '
            f'CODEX_HOME={home} codex login')
    if not Path(home).is_dir():
        raise TeamTaskError(f'the dedicated Codex folder does not exist. {hint}', EXIT_GATE)
    for name in ('AGENTS.md', 'AGENTS.override.md'):
        if (Path(home) / name).exists():
            raise TeamTaskError(f'{home}/{name} would be sent to Codex; remove it first', EXIT_GATE)
    code, _, err = run(['codex', 'login', 'status'], None, Path(home), codex_env(home), 60)
    if code:
        raise TeamTaskError(f'Codex is not logged in there ({err.strip()[-200:]}). {hint}', EXIT_GATE)


def _signature(home: Path, model: str, effort: str) -> dict:
    import isolation_check
    code, version, err = run(['codex', '--version'], None, Path(home), codex_env(home), 60)
    if code or not version.strip():
        raise TeamTaskError(f'cannot read the Codex version: {err.strip()[-200:]}', EXIT_AGENT)
    argv = codex_argv(Path('/copy'), Path('/schema'), Path('/out'), model, effort)
    return {'version': version.strip(), 'argv': hashlib.sha256(json.dumps(argv).encode()).hexdigest(),
            'check': hashlib.sha256(Path(isolation_check.__file__).read_bytes()).hexdigest()}


def ensure_isolated(home: Path, model: str, effort: str) -> None:
    """Re-run the local isolation check when the Codex version, the model or our flags changed."""
    import isolation_check
    signature, marker = _signature(home, model, effort), Path(home) / 'isolation.json'
    try:
        if json.loads(marker.read_text(encoding='utf-8')) == signature:
            return
    except (OSError, ValueError):
        pass
    marker.unlink(missing_ok=True)
    results = isolation_check.run_checks(Path(home), model, effort)
    failed = [f'{name} ({detail})' for name, passed, detail in results if not passed]
    if failed or not results:
        raise TeamTaskError('the Codex isolation check failed, nothing was sent: '
                            + ('; '.join(failed) or 'no result'), EXIT_AGENT)
    marker.write_text(json.dumps(signature), encoding='utf-8')
