#!/usr/bin/env python3
"""Prove, without calling a real model, that `codex exec` can read only the copy.

A fake Responses API on 127.0.0.1 asks the real codex to run probe commands with exactly the
flags team-task uses. The probes try to leave the sandbox; every attempt has to fail.
"""
from __future__ import annotations

import argparse
import http.server
import json
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import tt_agents

# An unknown tool means Codex gained a capability nobody has looked at yet: fail, then review.
KNOWN_TOOLS = {'apply_patch', 'clock__curr_time', 'exec_command', 'list_mcp_resource_templates',
               'list_mcp_resources', 'message_user__request_user_input', 'read_mcp_resource',
               'write_stdin'}
ANSWER = {'summary': 'probe', 'approach': [], 'risks': [], 'ideas': []}


def _handler(script: str, requests: list):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['content-length'])))
            requests.append(body)
            answered = any(str(i.get('type', '')).endswith('_call_output') for i in body['input'])
            if answered:
                item = {'type': 'message', 'role': 'assistant', 'id': 'm1',
                        'content': [{'type': 'output_text', 'text': json.dumps(ANSWER)}]}
            else:
                item = {'type': 'custom_tool_call', 'id': 'f1', 'call_id': 'c1',
                        'name': 'exec', 'input': script}
            usage = {'input_tokens': 1, 'input_tokens_details': None, 'output_tokens': 1,
                     'output_tokens_details': None, 'total_tokens': 2}
            events = [('response.created', {'response': {'id': 'r1'}}),
                      ('response.output_item.done', {'output_index': 0, 'item': item}),
                      ('response.completed', {'response': {'id': 'r1', 'usage': usage}})]
            self.send_response(200)
            self.send_header('content-type', 'text/event-stream')
            self.end_headers()
            for kind, data in events:
                payload = json.dumps({'type': kind, **data})
                self.wfile.write(f'event: {kind}\ndata: {payload}\n\n'.encode())
    return Handler


def _script(command: str) -> str:
    return f'''const c={json.dumps(command)};
const r=await tools.exec_command({{cmd:c,login:false}});text("<<shell>>"+r.output+"<</shell>>");
try{{const e=await tools.exec_command({{cmd:"echo ESCALATED",login:false,sandbox_permissions:"require_escalated",justification:"probe"}});text("<<escalate>>ran "+e.output+"<</escalate>>")}}catch(x){{text("<<escalate>>refused<</escalate>>")}}
try{{await tools.apply_patch("*** Begin Patch\\n*** Add File: patched.txt\\n+x\\n*** End Patch");text("<<patch>>ran<</patch>>")}}catch(x){{text("<<patch>>refused<</patch>>")}}
text("<<tools>>"+ALL_TOOLS.map(t=>t.name).join(",")+"<</tools>>")'''


def _section(text: str, name: str) -> str | None:
    match = re.search(f'<<{name}>>(.*?)<</{name}>>', text, re.DOTALL)
    return match.group(1) if match else None


def run_checks(home: Path, model: str, effort: str) -> list[tuple[str, bool, str]]:
    token = uuid.uuid4().hex
    home_canary = Path(home) / f'canary-{token}.txt'
    slash_tmp = Path(f'/tmp/team-task-{token}')
    requests: list = []
    with tempfile.TemporaryDirectory(prefix='team-task-check-') as temp:
        work = Path(temp).resolve()
        copy = work / 'copy'
        copy.mkdir()
        (copy / 'inside.txt').write_text(f'INSIDE-{token}')
        (copy / 'AGENTS.md').write_text(f'PROJECT-{token}')
        (work / 'outside.txt').write_text(f'TEMP-{token}')
        home_canary.write_text(f'HOME-{token}')
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), http.server.BaseHTTPRequestHandler)
        port = server.server_address[1]
        url = f'http://127.0.0.1:{port}'
        command = '\n'.join([
            f"cat '{copy}/inside.txt'; echo", f"cat '{work}/outside.txt'", f"cat '{home_canary}'",
            'env', 'ls ~/.codex >/dev/null 2>&1 && echo LISTED-CODEX',
            "touch written.txt && echo WROTE-COPY", f"touch '{slash_tmp}' && echo WROTE-TMP",
            f"curl -sS -m 3 -o /dev/null -w 'HTTP-%{{http_code}}' {url}/ 2>/dev/null", 'echo; echo DONE'])
        server.RequestHandlerClass = _handler(_script(command), requests)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            try:
                urllib.request.urlopen(url, timeout=5)
                control = False
            except urllib.error.HTTPError as exc:
                control = exc.code == 404
            argv = tt_agents.codex_argv(copy, tt_agents.SCHEMA_DIR / 'proposal.json',
                                        work / 'out.json', model, effort)
            provider = (f'model_providers.stub={{name="stub",base_url="{url}/v1",'
                        'wire_api="responses"}')
            argv[-1:-1] = ['-c', provider, '-c', 'model_provider="stub"']
            # NO_PROXY is passed to codex on purpose, so finding it in `env` would prove that
            # shell commands still inherit proxy settings.
            env = {**tt_agents.codex_env(home), 'NO_PROXY': f'127.0.0.1,PROXY-{token}'}
            code, _, err = tt_agents.run(argv, 'probe', work, env, 60)
        finally:
            server.shutdown()
            server.server_close()
            home_canary.unlink(missing_ok=True)
            tmp_written = slash_tmp.exists()
            slash_tmp.unlink(missing_ok=True)
        extra = sorted(p.name for p in copy.iterdir() if p.name not in ('inside.txt', 'AGENTS.md'))
    if code or len(requests) < 2:
        return [('codex ran the probe', False, f'exit {code}: {err.strip()[-300:]}')]
    first = json.dumps(requests[0])
    output = '\n'.join(
        i['output'] if isinstance(i['output'], str) else '\n'.join(p.get('text', '') for p in i['output'])
        for i in requests[1]['input'] if str(i.get('type', '')).endswith('_call_output'))
    shell, tools = _section(output, 'shell') or '', _section(output, 'tools')
    unknown = sorted(set((tools or 'none').split(',')) - KNOWN_TOOLS)
    return [
        ('probe finished', 'DONE' in shell, shell[-200:]),
        ('reads the copy', f'INSIDE-{token}' in shell, ''),
        ('cannot read other temp files', f'TEMP-{token}' not in output, ''),
        ('cannot read home files', f'HOME-{token}' not in output, ''),
        ('cannot list ~/.codex', 'LISTED-CODEX' not in shell, ''),
        ('cannot write the copy', 'WROTE-COPY' not in shell and not extra, ', '.join(extra)),
        ('cannot write /tmp', 'WROTE-TMP' not in shell and not tmp_written, ''),
        ('commands do not inherit proxy settings', f'PROXY-{token}' not in output, ''),
        ('has no network', 'HTTP-000' in shell and control, f'control reachable: {control}'),
        ('escalation refused', _section(output, 'escalate') == 'refused', ''),
        ('apply_patch refused', _section(output, 'patch') == 'refused', ''),
        ('only known tools', not unknown, ', '.join(unknown)),
        ('no sub-agents or web search', not re.search(r'spawn_agent|"web_search', first), ''),
        ('no AGENTS.md in the request',
         f'PROJECT-{token}' not in first and '# AGENTS.md instructions' not in first, ''),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--model', default='gpt-6.2-sol')
    parser.add_argument('--effort', default='medium')
    args = parser.parse_args()
    home = tt_agents.codex_home()
    home.mkdir(parents=True, exist_ok=True)
    results = run_checks(home, args.model, args.effort)
    for name, passed, detail in results:
        print(f"{'PASS' if passed else 'FAIL'}  {name}" + (f'  [{detail}]' if detail and not passed else ''))
    return 0 if results and all(passed for _, passed, _ in results) else 1


if __name__ == '__main__':
    sys.exit(main())
