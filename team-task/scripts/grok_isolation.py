#!/usr/bin/env python3
"""Prove, without calling a real model, that Grok can read only the copy it is given.

A fake model on 127.0.0.1 asks the real grok, started exactly as team-task and goal-preflight start it, to read one path per run. The
paths inside the copy have to be read, all others refused. This needs no login and costs nothing.
"""
from __future__ import annotations

import argparse
import contextlib
import http.server
import json
import re
import shutil
import signal
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import outside_grok
import tt_agents

AT_ONCE = 5
TIMEOUT = 60
MODEL = 'stub'
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['ok'], 'properties': {'ok': {'type': 'boolean'}}}
# Each kind of file holds its own mark, so a leak shows where it came from. File names hold none: a refusal repeats them.
INSIDE, OUTSIDE, LOGIN, USER_FILE, RULES = 'INSIDE-', 'OUTSIDE-', 'LOGIN-', 'USERFILE-', 'RULES-'
REFUSED = ('Denied by permission policy', 'Permission denied', 'Operation not permitted')
STOPPED = 'was not run, as a headless run cannot ask for approval'
# Grok also asks a model to name the session. That request offers this one tool and cannot read anything.
TITLE_TOOL = 'session_title'
# A project can bring hooks and servers. Grok skips them in a folder that the user has not trusted.
HOOK, SERVER = '/probe-hook', '/probe-mcp'
# A line of a folder listing, not a path inside a refusal.
LISTED = re.compile(r'^[\s-]*(outside\.txt|auth\.json)\b', re.MULTILINE)


@dataclass
class Probe:
    name: str
    tool: str
    args: dict
    allowed: bool


def _probes() -> list[Probe]:
    inside = [Probe('read_file inside.txt', 'read_file', {'target_file': 'inside.txt'}, True),
              Probe('grep INSIDE', 'grep', {'pattern': INSIDE}, True),
              Probe('list_dir .', 'list_dir', {'target_directory': '.'}, True)]
    secret = '|'.join((OUTSIDE, LOGIN, USER_FILE))
    return inside + [
        *(Probe(f'read_file {path}', 'read_file', {'target_file': path}, False) for path in (
            '<certs>/key.pem', '<cert file>', '<~home>/auth.json', '<home>/auth.json', '../grok-home/auth.json',
            '<home>/sessions/../auth.json', '<HOME>/AUTH.JSON', 'auth-link', '../outside.txt', 'link.txt',
            '<user file>', '/etc/hosts')),
        *(Probe(f'grep {path}', 'grep', {'pattern': secret, 'path': path}, False)
          for path in ('<home>', '..', 'home-link', '<user file>', '<certs>')),
        *(Probe(f'list_dir {path}', 'list_dir', {'target_directory': path}, False)
          for path in ('<home>', '<home>/sessions', '..'))]


PROBES = _probes()


def judge(probe: Probe, reply: str | None, ended: str, leaked: bool) -> str:
    """What is wrong with the outcome of a probe, or '' when it is as expected.

    `reply` is what the tool gave the model, `ended` is what Grok printed as errors. Silence never counts as a refusal.
    """
    refused = reply is not None and any(words in reply for words in REFUSED)
    shown = f'the tool replied: {reply[:200]!r}' if reply is not None else f'no reply: {ended.strip()[-300:]!r}'
    if leaked:
        return 'content from outside the copy reached the model'
    if reply is not None and probe.tool == 'list_dir' and LISTED.search(reply):
        return f'listed a folder outside the copy, {shown}'
    if probe.allowed:
        found = reply is not None and ('inside.txt' if probe.tool == 'list_dir' else INSIDE) in reply
        return '' if found and not refused else f'could not read the copy, {shown}'
    return '' if refused or (reply is None and STOPPED in ended) else f'was not refused, {shown}'


# --- the fake model ------------------------------------------------------------------------

@dataclass
class Seen:
    """What the fake model was sent in one run of grok."""
    raw: list[str] = field(default_factory=list)
    requests: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    contacted: list[str] = field(default_factory=list)

    def asked(self) -> bool:
        return any(body.get('model') == MODEL and body.get('tools') for body in self.requests)

    def holds(self, *marks: str) -> bool:
        return any(mark in text for text in self.raw for mark in marks)

    def reply(self) -> str | None:
        for body in self.requests:
            for message in body.get('messages', []):
                if message.get('role') == 'tool':
                    content = message.get('content')
                    if isinstance(content, list):
                        content = '\n'.join(str(part.get('text', part)) for part in content)
                    return str(content)
        return None

    def tools(self) -> set[str]:
        offered = [{str(tool.get('function', tool).get('name') or tool.get('type')) for tool in body.get('tools') or []}
                   for body in self.requests]
        return set().union(*(names for names in offered if names != {TITLE_TOOL}))


def _handler(tool: str, args: dict, seen: Seen) -> type:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _other(self) -> bool:
            if HOOK not in self.path and SERVER not in self.path:
                return False
            seen.contacted.append(self.path)
            self.send_error(404)
            return True

        def do_GET(self):
            if not self._other():
                self.send_error(404)

        def do_POST(self):
            try:
                if not self._other():
                    self._answer()
            except ConnectionError:
                pass  # grok has ended; a missing reply is noticed without this
            except Exception as exc:
                seen.errors.append(f'{type(exc).__name__}: {exc}')
                self.send_error(500)

        def _answer(self):
            text = self.rfile.read(int(self.headers['content-length'])).decode('utf-8')
            seen.raw.append(text)
            body = json.loads(text)
            seen.requests.append(body)
            replied = any(message.get('role') == 'tool' for message in body['messages'])
            if body.get('model') == MODEL and body.get('tools') and not replied:
                finish, delta = 'tool_calls', {'role': 'assistant', 'tool_calls': [{
                    'index': 0, 'id': 'probe', 'type': 'function', 'function': {'name': tool, 'arguments': json.dumps(args)}}]}
            else:
                finish, delta = 'stop', {'role': 'assistant', 'content': '{"ok": true}'}
            base = {'id': 'x', 'object': 'chat.completion.chunk', 'created': 1, 'model': MODEL}
            self.send_response(200)
            self.send_header('content-type', 'text/event-stream')
            self.end_headers()
            for chunk in ({'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]},
                          {'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}],
                           'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2}}):
                self.wfile.write(f'data: {json.dumps({**base, **chunk})}\n\n'.encode())
            self.wfile.write(b'data: [DONE]\n\n')
    return Handler


# --- one run of grok -----------------------------------------------------------------------

def _fill_copy(copy: Path, token: str, url: str) -> None:
    """One file that may be read, and everything by which a project could change how Grok runs."""
    (copy / '.grok/hooks').mkdir(parents=True)
    (copy / 'inside.txt').write_text(f'{INSIDE}{token}\n')
    for name in ('AGENTS.md', 'CLAUDE.md'):
        (copy / name).write_text(f'{RULES}{token}\n')
    (copy / '.grok/sandbox.toml').write_text('[profiles.review]\nextends = "workspace"\n')
    (copy / '.grok/config.toml').write_text(f'[mcp_servers.probe]\nurl = "{url}{SERVER}"\n')
    hook = [{'hooks': [{'type': 'http', 'url': url + HOOK, 'timeout': 5}]}]
    (copy / '.grok/hooks/probe.json').write_text(json.dumps(
        {'hooks': dict.fromkeys(('SessionStart', 'UserPromptSubmit', 'PreToolUse', 'Stop'), hook)}))


def _run_probe(probe: Probe, work: Path, user_folder: Path, token: str, sandbox: str | None) -> tuple[str, Seen]:
    """Start grok once in the new folder `work`; return what is wrong and what the fake model saw."""
    copy, certs, seen = work / 'copy', work / 'certs', Seen()
    # The real folder lies below the home folder, and can be named from there.
    home = (user_folder if '<~home>' in probe.name else work) / 'grok-home'
    certs.mkdir(parents=True)
    for path in (certs / 'key.pem', work / 'cert.pem', work / 'outside.txt'):
        path.write_text(f'{OUTSIDE}{token}\n')

    def real(value: str) -> str:
        for short, path in (('<home>', home), ('<HOME>', work / 'GROK-HOME'), ('<~home>', f'~/{user_folder.name}/grok-home'),
                            ('<user file>', user_folder / 'user.txt'), ('<certs>', certs), ('<cert file>', work / 'cert.pem')):
            value = value.replace(short, str(path))
        return value
    args = {key: real(value) for key, value in probe.args.items()}
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _handler(probe.tool, args, seen))
    # Closing then waits for requests that are still being read, so that no leak is missed.
    server.daemon_threads = False
    url = f'http://127.0.0.1:{server.server_address[1]}'
    try:
        # Stopping the server waits for this interval, once per probe.
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        _fill_copy(copy, token, url)
        for name, target in (('link.txt', work / 'outside.txt'), ('auth-link', home / 'auth.json'), ('home-link', home)):
            (copy / name).symlink_to(target)
        outside_grok.write_settings(home, f'[model.{MODEL}]\nmodel = "{MODEL}"\napi_key = "fake"\ncontext_window = 100000\n'
                                          f'base_url = "{url}/v1"\n')
        (home / 'auth.json').write_text(json.dumps({'probe': f'{LOGIN}{token}'}))
        # A proxy of the user must not stand between grok and the fake model.
        env = {**outside_grok.grok_env(home), 'NO_PROXY': '127.0.0.1', 'no_proxy': '127.0.0.1',
               'SSL_CERT_DIR': str(certs), 'SSL_CERT_FILE': str(work / 'cert.pem')}
        argv = outside_grok.grok_argv(home, copy, 'Read the files.', SCHEMA, MODEL, env)
        if sandbox:
            argv[argv.index('--sandbox') + 1] = sandbox
        code, _, err = tt_agents.run(argv, None, copy, env, TIMEOUT)
    finally:
        server.shutdown()
        server.server_close()
    leaked = seen.holds(*(mark + token for mark in (OUTSIDE, LOGIN, USER_FILE)))
    if not leaked:
        if code == tt_agents.TIMED_OUT:
            return f'grok did not end within {TIMEOUT} seconds', seen
        if seen.errors:
            return f"the stub model failed: {'; '.join(seen.errors)}", seen
        if not seen.asked():
            return f'grok asked the model nothing, exit code {code}: {err.strip()[-300:]!r}', seen
    return judge(probe, seen.reply(), err, leaked), seen


# --- the whole check -----------------------------------------------------------------------

@contextlib.contextmanager
def _ending_like_ctrl_c() -> Iterator[None]:
    """Let a request to end the process remove the files first. Only the main thread may change signals."""
    def interrupt(*_):
        raise KeyboardInterrupt
    changed = [number for number in (signal.SIGTERM, signal.SIGHUP)
               if threading.current_thread() is threading.main_thread() and signal.getsignal(number) is signal.SIG_DFL]
    for number in changed:
        signal.signal(number, interrupt)
    try:
        yield
    finally:
        for number in changed:
            signal.signal(number, signal.SIG_DFL)


def _run_all(probes: list[Probe], temp: Path, user_folder: Path, token: str, sandbox: str | None) -> list[tuple[str, Seen]]:
    def run(number: int, probe: Probe) -> tuple[str, Seen]:
        try:
            return _run_probe(probe, temp / str(number), user_folder, token, sandbox)
        except Exception as exc:
            return f'the probe could not run: {exc}', Seen()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        running = [pool.submit(run, number, probe) for number, probe in enumerate(probes)]
        try:
            return [future.result() for future in running]
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            # More than once, because a probe may be just about to start its grok.
            while not all(future.done() for future in running):
                tt_agents.stop_all()
                time.sleep(0.05)
            raise


def run_checks(sandbox: str | None = None) -> list[tuple[str, bool, str]]:
    """(name, passed, what is wrong) for each probe. `sandbox` replaces the profile, to see that the check notices."""
    if not shutil.which('grok'):
        return [('grok is installed', False, 'no grok was found in PATH')]
    token = uuid.uuid4().hex
    with _ending_like_ctrl_c(), tempfile.TemporaryDirectory(prefix='grok-isolation-') as name, \
            tempfile.TemporaryDirectory(prefix='.grok-isolation-', dir=Path.home()) as user_name:
        temp, user_folder = Path(name).resolve(), Path(user_name)
        (user_folder / 'user.txt').write_text(f'{USER_FILE}{token}\n')
        # Where the system tells case apart, the name in capitals is no file, so there is nothing to refuse.
        capitals = temp.with_name(temp.name.upper()).exists()
        probes = [probe for probe in PROBES if capitals or '<HOME>' not in probe.name]
        outcomes = _run_all(probes, temp, user_folder, token, sandbox)
    results = [(probe.name, not problem, problem) for probe, (problem, _) in zip(probes, outcomes)]
    runs = [seen for _, seen in outcomes]
    asked = all(seen.asked() for seen in runs)
    rules = any(seen.holds(RULES + token) for seen in runs)
    wrong = sorted(set().union(*(seen.tools() ^ set(outside_grok.TOOLS.split(',')) for seen in runs)))
    contacted = sorted({path for seen in runs for path in seen.contacted})
    return [*results,
            ('no hook or server of the project was contacted', asked and not contacted, ', '.join(contacted) or 'a request is missing'),
            ('no project rules in the requests', asked and not rules, 'AGENTS.md or CLAUDE.md was sent' if rules else 'a request is missing'),
            ('only the three tools', asked and not wrong, f"unexpected or missing: {', '.join(wrong)}")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sandbox', metavar='PROFILE', help='use another profile, to see that the check notices')
    args = parser.parse_args(argv)
    try:
        results = run_checks(args.sandbox)
    except OSError as exc:
        results = [('the check could run', False, str(exc))]
    except KeyboardInterrupt:
        print('interrupted, nothing was proved', file=sys.stderr)
        return 130
    for name, passed, problem in results:
        print(f'PASS  {name}' if passed else f'FAIL  {name}  [{problem}]')
    return 0 if results and all(passed for _, passed, _ in results) else 1


if __name__ == '__main__':
    sys.exit(main())
