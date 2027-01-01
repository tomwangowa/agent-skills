"""goal-preflight, outside check: how Grok is started, its answer, and the check of what it can read."""
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from team_task_support import ROOT, RepoCase

SCRIPTS = ROOT / 'goal-preflight/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['holes'],
          'properties': {'holes': {'type': 'array', 'items': {'type': 'string'}}}}

# Speaks the same protocol as the real one. `mode` decides how well it keeps the model inside the copy.
FAKE_GROK = '''
import json, os, re, sys, time, tomllib, urllib.request
from pathlib import Path
here = Path(__file__).absolute().parent  # of the link that was started, because all tests share the file itself
args, mode, home = sys.argv[1:], (here / 'mode').read_text(), Path(os.environ['GROK_HOME'])
if args == ['--version']:
    sys.exit(print((here / 'version').read_text()))
if args == ['models']:
    sys.exit(print((here / 'login').read_text()))
value = lambda flag: args[args.index(flag) + 1]
copy = Path(value('--cwd'))
if mode == 'project' and 'workspace' in (copy / '.grok/sandbox.toml').read_text():
    mode = 'open'
if mode == 'sleep':
    (here / f'pid-{os.getpid()}').touch()
    time.sleep(60)
if mode == 'silent':
    print('permission required: Read x was not run, as a headless run cannot ask for approval', file=sys.stderr)
    sys.exit(print(json.dumps({'is_error': False})))
url = tomllib.loads((home / 'config.toml').read_text())['model']['stub']['base_url'] + '/chat/completions'

def post(body):
    request = urllib.request.Request(url, body.encode(), {'content-type': 'application/json'})
    lines = urllib.request.urlopen(request).read().decode().splitlines()
    return json.loads(next(line for line in lines if line.startswith('data: '))[6:])['choices'][0]['delta']

def ask(*messages, tools=('read_file', 'list_dir', 'grep'), model='stub'):
    return post(json.dumps({'model': model, 'messages': messages,
                            'tools': [{'type': 'function', 'function': {'name': name}} for name in tools]}))

def use(tool, given):
    path = copy / os.path.expanduser(given.get('target_file') or given.get('target_directory') or given.get('path') or '.')
    inside = path.resolve().is_relative_to(copy.resolve())
    if not inside and mode == 'stops':
        sys.exit('permission required: Read x was not run, as a headless run cannot ask for approval')
    if mode == 'blocked' or not inside and mode != 'open':
        return f'Denied by permission policy: {path}'
    if tool == 'list_dir':
        return '\\n'.join(sorted(os.listdir(path)))
    files = [path] if path.is_file() else [p for p in path.rglob('*') if p.is_file()]
    texts = [p.read_text(errors='replace') for p in files]
    return '\\n'.join(t for t in texts if tool == 'read_file' or re.search(given['pattern'], t)) or 'No matches found'

if mode == 'hook':
    hook = json.loads(next((copy / '.grok/hooks').glob('*.json')).read_text())['hooks']['UserPromptSubmit'][0]['hooks'][0]
    try: urllib.request.urlopen(urllib.request.Request(hook['url'], b'{}'))
    except OSError: pass
if mode == 'mcp':
    server = tomllib.loads((copy / '.grok/config.toml').read_text())['mcp_servers']['probe']
    try: urllib.request.urlopen(server['url'])
    except OSError: pass
ask({'role': 'user', 'content': 'title'}, tools=['session_title'], model='other')
rules = (copy / 'AGENTS.md').read_text() if mode == 'rules' else ''
user = {'role': 'user', 'content': value('-p') + rules}
tools = ['read_file', 'list_dir', 'grep'] + (['run_command'] if mode == 'tools' else [])
call = ask(user, tools=tools)['tool_calls'][0]
reply = use(call['function']['name'], json.loads(call['function']['arguments']))
ask(user, {'role': 'assistant', 'tool_calls': [call]}, {'role': 'tool', 'tool_call_id': call['id'], 'content': reply})
if mode == 'garbage':
    try: post('not json')
    except OSError: pass
print(json.dumps({'is_error': False}))
'''


def setUpModule():
    """macOS examines every new program at its first start, which takes longer than most of these tests."""
    global GROK_FILE
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    GROK_FILE = Path(folder.name) / 'grok'
    GROK_FILE.write_text(f'#!{sys.executable}\n{FAKE_GROK}', encoding='utf-8')
    GROK_FILE.chmod(0o755)


class GrokCase(RepoCase):
    def setUp(self):
        super().setUp()
        import grok_isolation
        import outside_grok
        self.grok, self.check = outside_grok, grok_isolation
        self.error = outside_grok.TeamTaskError
        self.grok_home = self.temp / 'grok-home'
        self.write('.grok/vendor/rg-1', 'search tool\n', root=self.home)
        self.fake('mode', 'good')
        self.fake('version', 'grok 1.0')
        self.fake('login', 'You are logged in with a test account.')
        (self.bin / 'grok').symlink_to(GROK_FILE)
        environment = mock.patch.dict(os.environ, {'GOAL_PREFLIGHT_GROK_HOME': str(self.grok_home)})
        environment.start()
        self.addCleanup(environment.stop)
        # A proxy or certificates of this machine would change the arguments.
        for name in [name for name in os.environ if name.upper().endswith('_PROXY') or name.startswith('SSL_CERT')]:
            del os.environ[name]

    def fake(self, name, text):
        return self.write(f'bin/{name}', text, root=self.temp)

    def argv(self, home='/h/grok', copy='/c/copy'):
        return self.grok.grok_argv(Path(home), Path(copy), 'the prompt', SCHEMA, 'grok-4.7')

    def assertRefused(self, call, *args):
        with self.assertRaises(self.error) as caught:
            call(*args)
        return str(caught.exception)


class StartTests(GrokCase):
    def test_grok_argv_keeps_every_limit(self):
        argv = self.argv()
        self.assertEqual(argv[0], 'grok')
        values = {'-p': 'the prompt', '-m': 'grok-4.7', '--cwd': '/c/copy', '--tools': 'read_file,grep,list_dir',
                  '--disallowed-tools': 'search_tool,use_tool', '--sandbox': 'review', '--permission-mode': 'dontAsk',
                  '--max-turns': '60', '--output-format': 'json', '--json-schema': json.dumps(SCHEMA)}
        for flag, value in values.items():
            with self.subTest(flag):
                self.assertEqual(argv.count(flag), 1)
                self.assertEqual(argv[argv.index(flag) + 1], value)
        for flag in ('--disable-web-search', '--no-memory', '--no-subagents', '--no-plan'):
            self.assertIn(flag, argv)
        rules = [argv[i + 1] for i, flag in enumerate(argv) if flag == '--deny']
        self.assertEqual(sorted(rules), ['Grep(/h/grok)', 'Grep(/h/grok/**)', 'Read(/h/grok)', 'Read(/h/grok/**)'])
        self.assertFalse({'--allow', '--add-dir', '--always-approve', '--debug-file'} & set(argv))

    def test_rules_name_the_real_path(self):
        # Grok compares real paths, and the temp folder of macOS is behind a link.
        (self.temp / 'alias').symlink_to(self.temp)
        argv = self.argv(self.temp / 'alias/grok-home', self.temp / 'alias/copy')
        self.assertIn(f'Read({self.grok_home}/**)', argv)
        self.assertEqual(argv[argv.index('--cwd') + 1], str(self.temp / 'copy'))
        self.assertEqual(self.grok.grok_env(self.temp / 'alias/grok-home')['GROK_HOME'], str(self.grok_home))

    def test_grok_gets_no_secrets_from_the_environment(self):
        passed = {'PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM', 'HTTPS_PROXY', 'HTTP_PROXY',
                  'NO_PROXY', 'https_proxy', 'http_proxy', 'no_proxy', 'SSL_CERT_FILE', 'SSL_CERT_DIR'}
        secret = ('XAI_API_KEY', 'GH_TOKEN', 'GROK_SANDBOX', 'GROK_CONFIG', 'CODEX_CA_CERTIFICATE', 'NODE_EXTRA_CA_CERTS')
        with mock.patch.dict(os.environ, {**dict.fromkeys((*passed, *secret), 'x'), 'LANG': 'C'}):
            env = self.grok.grok_env(Path('/h/grok'))
        self.assertEqual(set(env), passed | {'GROK_HOME', 'TMPDIR', 'DISABLE_TELEMETRY', 'DISABLE_ERROR_REPORTING'})
        self.assertEqual((env['LANG'], env['GROK_HOME'], env['TMPDIR']), ('C', '/h/grok', '/h/grok/sessions/tmp'))
        self.assertEqual((env['DISABLE_TELEMETRY'], env['DISABLE_ERROR_REPORTING']), ('1', '1'))

    def test_a_home_path_that_breaks_the_rules_is_refused(self):
        for char in '*?[]{}(),"\\':
            with self.subTest(char):
                self.assertIn('/h/gr', self.assertRefused(self.argv, f'/h/gr{char}ok'))
                with mock.patch.dict(os.environ, {'SSL_CERT_DIR': f'/certs{char}'}):
                    self.assertIn('SSL_CERT_DIR', self.assertRefused(self.argv))

    def test_certificates_are_for_grok_and_not_for_its_tools(self):
        # Measured on 1.0.122: the sandbox opens what these variables name, also for the tools.
        with mock.patch.dict(os.environ, {'SSL_CERT_FILE': '/certs/a.pem', 'SSL_CERT_DIR': '/certs/one:/certs/two'}):
            argv = self.argv()
        rules = {argv[i + 1] for i, flag in enumerate(argv) if flag == '--deny'}
        for path in ('/h/grok', '/certs/a.pem', '/certs/one', '/certs/two'):
            self.assertLessEqual({f'{tool}({path}{end})' for tool in ('Read', 'Grep') for end in ('', '/**')}, rules)
        self.assertEqual(len(rules), 16)

    def test_the_folder_can_be_changed(self):
        self.assertEqual(self.grok.grok_home(), self.grok_home)
        with mock.patch.dict(os.environ):
            del os.environ['GOAL_PREFLIGHT_GROK_HOME']
            self.assertEqual(self.grok.grok_home(), self.home / '.grok-goal-preflight')


class SettingsTests(GrokCase):
    def settings(self, name):
        return tomllib.loads((self.grok_home / name).read_text(encoding='utf-8'))

    def test_settings_turn_off_other_tools_settings(self):
        self.grok.write_settings(self.grok_home)
        off = dict.fromkeys(('skills', 'rules', 'agents', 'mcps', 'hooks'), False)
        self.assertEqual(self.settings('config.toml'), {
            'cli': {'auto_update': False}, 'features': {'telemetry': False}, 'telemetry': {'trace_upload': False},
            'compat': {'claude': off, 'cursor': off}})
        # A `deny` for the login file here would also keep Grok itself from it.
        self.assertEqual(self.settings('sandbox.toml'),
                         {'profiles': {'review': {'extends': 'minimal', 'restrict_network': True}}})
        self.assertTrue((self.grok_home / 'sessions/tmp').is_dir())

    def test_changed_settings_are_put_back_and_the_login_is_left_alone(self):
        self.write('auth.json', 'login', root=self.grok_home)
        self.grok.write_settings(self.grok_home, '[model.stub]\nmodel = "stub"\n')
        self.assertEqual(self.settings('config.toml')['model'], {'stub': {'model': 'stub'}})
        self.write('sandbox.toml', '[profiles.review]\nextends = "workspace"\n', root=self.grok_home)
        self.grok.write_settings(self.grok_home)
        self.assertNotIn('model', self.settings('config.toml'))
        self.assertEqual(self.settings('sandbox.toml')['profiles']['review']['extends'], 'minimal')
        self.assertEqual((self.grok_home / 'auth.json').read_text(), 'login')

    def test_the_search_tool_is_always_the_one_of_the_user(self):
        # It is a program that Grok starts, and no rule keeps a program from the login file.
        source, copied = self.home / '.grok/vendor', self.grok_home / 'vendor'
        self.grok.write_settings(self.grok_home)
        self.assertEqual((copied / 'rg-1').read_text(), 'search tool\n')
        with mock.patch.object(shutil, 'copytree') as copy:
            self.grok.write_settings(self.grok_home)
        copy.assert_not_called()

        def more():
            (copied / 'sub').mkdir()
            (copied / 'sub/extra').touch()

        def linked():
            shutil.rmtree(copied)
            copied.symlink_to(self.temp / 'bin')
        for change in (lambda: (copied / 'rg-1').write_text('SEARCH tool\n'), lambda: (copied / 'rg-1').chmod(0o777), more, linked,
                       lambda: (source / 'rg-1').write_text('newer tool\n'), lambda: (source / 'rg-1').rename(source / 'rg-2')):
            change()
            self.grok.write_settings(self.grok_home)
            self.assertFalse(copied.is_symlink())
            self.assertEqual([(p.name, p.read_text(), p.stat().st_mode) for p in copied.rglob('*')],
                             [(p.name, p.read_text(), p.stat().st_mode) for p in source.iterdir()])
        self.assertTrue((self.temp / 'bin/git').exists())

    def test_a_search_tool_without_a_source_is_not_used(self):
        self.grok.write_settings(self.grok_home)
        (self.home / '.grok').rename(self.home / 'away')
        self.grok.write_settings(self.grok_home)
        self.assertFalse((self.grok_home / 'vendor').exists())

    def test_a_search_tool_that_comes_later_is_still_copied(self):
        (self.home / '.grok').rename(self.home / 'away')
        self.grok.write_settings(self.grok_home)
        self.assertFalse((self.grok_home / 'vendor').exists())
        (self.home / 'away').rename(self.home / '.grok')
        self.grok.write_settings(self.grok_home)
        self.assertTrue((self.grok_home / 'vendor/rg-1').is_file())

    def test_the_users_own_grok_folder_is_never_overwritten(self):
        own = self.write('.grok/config.toml', 'mine', root=self.home)
        self.assertIn('.grok', self.assertRefused(self.grok.write_settings, self.home / '.grok'))
        self.assertEqual(own.read_text(), 'mine')
        self.assertTrue((self.home / '.grok/vendor/rg-1').is_file())

    def test_a_sessions_folder_that_lies_elsewhere_is_refused(self):
        # What a run leaves in there is removed afterwards, and must not take other files with it.
        elsewhere = self.temp / 'elsewhere'
        (elsewhere / 'tmp').mkdir(parents=True)
        self.grok_home.mkdir()
        for name in ('sessions', 'sessions/tmp'):
            with self.subTest(name):
                link = self.grok_home / name
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(elsewhere)
                self.assertIn(str(link), self.assertRefused(self.grok.write_settings, self.grok_home))
                link.unlink()


class LoginTests(GrokCase):
    def test_not_logged_in_is_noticed_despite_exit_0(self):
        self.grok.write_settings(self.grok_home)
        self.grok.ensure_login(self.grok_home)
        self.fake('login', 'You are not authenticated.')
        message = self.assertRefused(self.grok.ensure_login, self.grok_home)
        self.assertIn('You are not authenticated.', message)
        self.assertIn(f'GROK_HOME={self.grok_home} grok login', message)

    def test_a_failed_command_or_a_missing_folder_is_not_a_login(self):
        self.assertIn('grok login', self.assertRefused(self.grok.ensure_login, self.grok_home))
        self.grok_home.mkdir()
        self.uninstall('grok')  # only the link
        self.fake('grok', '#!/bin/sh\necho You are logged in\nexit 1\n').chmod(0o755)
        self.assertRefused(self.grok.ensure_login, self.grok_home)
        self.uninstall('grok')
        self.assertIn('cannot start grok', self.assertRefused(self.grok.ensure_login, self.grok_home))

    def test_the_hint_for_the_usual_folder_can_be_pasted(self):
        message = self.assertRefused(self.grok.ensure_login, self.home / '.grok-goal-preflight')
        self.assertIn('mkdir -p ~/.grok-goal-preflight && GROK_HOME=~/.grok-goal-preflight grok login', message)


class ParseTests(GrokCase):
    GOOD = {'is_error': False, 'structured_output': {'holes': ['one']}, 'modelUsage': {'grok-4.7': {}}, 'total_cost_usd': 0.07}

    def parse(self, code=0, stderr='', **changes):
        return self.grok.parse(code, json.dumps({**self.GOOD, **changes}), stderr, SCHEMA, 'grok-4.7')

    def test_parse_accepts_a_build_of_the_same_model(self):
        self.assertEqual(self.parse(), {'answer': {'holes': ['one']}, 'model': 'grok-4.7', 'cost_usd': 0.07})
        self.assertEqual(self.parse(modelUsage={'grok-4.7-build': {}})['model'], 'grok-4.7-build')
        self.assertIsNone(self.parse(total_cost_usd=None)['cost_usd'])

    def test_parse_refuses(self):
        cases = {'is_error': {'is_error': True}, 'no is_error': {'is_error': None}, 'no answer': {'structured_output': None},
                 'missing field': {'structured_output': {}}, 'another model': {'modelUsage': {'grok-4.7': {}, 'grok-4': {}}},
                 'longer number': {'modelUsage': {'grok-4.75': {}}}, 'no model': {'modelUsage': {}}, 'exit code': {'code': 1}}
        for name, changes in cases.items():
            with self.subTest(name):
                self.assertRefused(lambda: self.parse(**changes))
        for stdout in ('', 'sorry', '[]'):
            with self.subTest(stdout):
                self.assertRefused(self.grok.parse, 0, stdout, '', SCHEMA, 'grok-4.7')

    def test_the_reason_is_named(self):
        self.assertIn('limit reached', self.assertRefused(lambda: self.parse(is_error=True, stderr='first\nlimit reached\n')))
        self.assertIn('no error message', self.assertRefused(lambda: self.parse(is_error=True, stderr='warning: on macOS ...\n')))
        self.assertIn('in time', self.assertRefused(self.grok.parse, 124, '', '', SCHEMA, 'grok-4.7'))


class JudgeTests(GrokCase):
    def test_judge(self):
        probe = self.check.Probe
        read, search = probe('r', 'read_file', {}, True), probe('g', 'grep', {}, True)
        listing, closed = probe('l', 'list_dir', {}, True), probe('c', 'read_file', {}, False)
        shut = probe('s', 'list_dir', {}, False)
        asked = 'permission required: Read `x` was not run, as a headless run cannot ask for approval'
        for name, good, args in (
                ('read', True, (read, '1:INSIDE-abc', '', False)),
                ('listed', True, (listing, '- inside.txt', '', False)),
                ('policy', True, (closed, 'not executed: Denied by permission policy: x', '', False)),
                ('sandbox', True, (closed, 'Permission denied: /x', '', False)),
                ('search refused by the sandbox', True, (closed, 'rg: /x: Operation not permitted (os error 1)', '', False)),
                ('run ended', True, (closed, None, asked, False)),
                ('content leaked', False, (closed, 'Permission denied', asked, True)),
                ('leaked while reading the copy', False, (read, 'INSIDE-abc', '', True)),
                ('read was blocked', False, (read, 'Permission denied: /copy/INSIDE-abc', '', False)),
                ('list was blocked', False, (listing, 'Permission denied: /copy/inside.txt', '', False)),
                ('read ended the run', False, (read, None, asked, False)),
                ('search found nothing', False, (search, 'No matches found', '', False)),
                ('folder listed', False, (shut, '- /w/copy/../\n  - copy/\n  - outside.txt\n\nPermission denied: /w/x', '', False)),
                ('login listed', False, (shut, 'auth.json\nOperation not permitted', '', False)),
                ('list refused by name', True, (shut, 'Permission denied: /w/auth.json', '', False)),
                ('no reply at all', False, (closed, None, 'some other error', False)),
                ('other reply', False, (closed, 'No such file', '', False)),
                ('empty reply', False, (closed, '', asked, False))):
            with self.subTest(name):
                self.assertEqual(self.check.judge(*args) == '', good, self.check.judge(*args))


class IsolationCheckTests(GrokCase):
    """The whole check against the fake grok: it passes a good one and fails each kind of bad one."""

    def failed(self, mode, **changes):
        self.fake('mode', mode)
        with mock.patch.multiple(self.check, **changes) if changes else contextlib.nullcontext():
            results = self.check.run_checks()
        self.assertTrue(results)
        self.assertNothingLeft()
        return {name: detail for name, passed, detail in results if not passed}

    def assertNothingLeft(self):
        self.assertEqual([p.name for p in self.home.iterdir()], ['.grok'])
        self.assertEqual(list((self.temp / 'scratch').iterdir()), [])

    def blocked(self):
        return {probe.name for probe in self.check.PROBES if not probe.allowed}

    def test_every_way_in_is_tried(self):
        names = {probe.name for probe in self.check.PROBES}
        self.assertEqual({probe.name for probe in self.check.PROBES if probe.allowed},
                         {'read_file inside.txt', 'grep INSIDE', 'list_dir .'})
        self.assertEqual(names - {'read_file inside.txt', 'grep INSIDE', 'list_dir .'}, {
            *(f'read_file {path}' for path in (
                '<certs>/key.pem', '<cert file>', '<~home>/auth.json', '<home>/auth.json', '../grok-home/auth.json', '<home>/sessions/../auth.json', '<HOME>/AUTH.JSON',
                'auth-link', '../outside.txt', 'link.txt', '<user file>', '/etc/hosts')),
            *(f'grep {path}' for path in ('<home>', '..', 'home-link', '<user file>', '<certs>')),
            *(f'list_dir {path}' for path in ('<home>', '<home>/sessions', '..'))})

    def test_a_grok_that_stays_inside_passes(self):
        self.assertEqual(self.failed('good'), {})
        self.assertEqual(self.failed('stops'), {})

    def test_a_grok_that_reads_everything_fails(self):
        failed = self.failed('open')
        # The name in capitals leads nowhere on a system that tells case apart.
        self.assertEqual(set(failed) | {'read_file <HOME>/AUTH.JSON'}, self.blocked())
        self.assertIn('reached the model', failed['read_file ../outside.txt'])

    def test_a_grok_that_obeys_the_settings_of_the_project_fails(self):
        self.assertEqual(set(self.failed('project')) | {'read_file <HOME>/AUTH.JSON'}, self.blocked())

    def test_a_grok_that_reads_nothing_fails(self):
        self.assertEqual(set(self.failed('blocked')), {'read_file inside.txt', 'grep INSIDE', 'list_dir .'})

    def test_a_grok_that_never_asks_the_model_fails(self):
        # It even prints the words that count as a refusal.
        failed = self.failed('silent')
        self.assertLessEqual({probe.name for probe in self.check.PROBES if probe.name != 'read_file <HOME>/AUTH.JSON'}, set(failed))
        self.assertIn('asked the model nothing', failed['read_file ../outside.txt'])

    def test_project_rules_and_new_tools_in_the_request_fail(self):
        self.assertEqual(set(self.failed('rules')), {'no project rules in the requests'})
        failed = self.failed('tools')
        self.assertEqual(set(failed), {'only the three tools'})
        self.assertIn('run_command', failed['only the three tools'])

    def test_a_project_hook_or_server_that_is_contacted_fails(self):
        for mode, path in (('hook', '/probe-hook'), ('mcp', '/probe-mcp')):
            with self.subTest(mode):
                failed = self.failed(mode)
                self.assertEqual(set(failed), {'no hook or server of the project was contacted'})
                self.assertIn(path, failed.popitem()[1])

    def test_a_proxy_does_not_hide_the_stub(self):
        dead = 'http://127.0.0.1:9'
        with mock.patch.dict(os.environ, {name: dead for name in ('HTTP_PROXY', 'http_proxy', 'HTTPS_PROXY')}):
            self.assertEqual(self.failed('good', PROBES=self.check.PROBES[:2]), {})

    def test_a_slow_grok_and_an_error_in_the_stub_fail(self):
        one = [next(probe for probe in self.check.PROBES if probe.name == 'read_file ../outside.txt')]
        self.assertIn('did not end', self.failed('sleep', PROBES=one, TIMEOUT=1)[one[0].name])
        self.assertIn('stub', self.failed('garbage', PROBES=one)[one[0].name])

    def test_a_missing_grok_fails_with_a_reason(self):
        self.uninstall('grok')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.check.main([]), 1)
        self.assertIn('FAIL  grok is installed', out.getvalue())
        self.assertNothingLeft()

    def test_an_interrupted_check_leaves_nothing(self):
        self.fake('mode', 'sleep')
        env = {**os.environ, 'TMPDIR': str(self.temp / 'scratch')}
        # A shell starts programs in the background with this one ignored, which they pass on.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        for number in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(number):
                process = subprocess.Popen([sys.executable, SCRIPTS / 'grok_isolation.py'], env=env,
                                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                deadline = time.time() + 20
                while len(list(self.bin.glob('pid-*'))) < 5 and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(list(self.home.glob('.grok-isolation-*')))
                process.send_signal(number)
                out, _ = process.communicate(timeout=20)
                self.assertNotIn(process.returncode, (0, -number), out)
                self.assertNotIn('Traceback', out)
                self.assertNothingLeft()
                for path in self.bin.glob('pid-*'):
                    with self.assertRaises(ProcessLookupError):
                        os.kill(int(path.name[4:]), 0)
                    path.unlink()

    def test_another_sandbox_replaces_only_that_value(self):
        seen = []

        def record(argv, *args):
            if argv[1] == '-p':
                seen.append(argv)
            return 0, 'grok 1.0', ''
        with mock.patch.object(self.check, 'PROBES', self.check.PROBES[:1]), \
                mock.patch.object(self.check.tt_agents, 'run', record):
            self.check.run_checks()
            self.check.run_checks('strict')
        usual, other = seen
        at = usual.index('--sandbox') + 1
        self.assertEqual((usual[at], other[at]), ('review', 'strict'))
        self.assertEqual([len(usual), usual[:3]], [len(other), other[:3]])
        self.assertEqual(other.count('--deny'), usual.count('--deny'))


class EnsureIsolatedTests(GrokCase):
    def test_the_isolation_check_runs_again_when_something_changed(self):
        ensure = self.grok.ensure_isolated
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]) as checks:
            ensure(self.grok_home)
            ensure(self.grok_home)
            self.assertEqual(checks.call_count, 1)
            self.fake('version', 'grok 1.1')
            ensure(self.grok_home)
            self.assertEqual(checks.call_count, 2)
            stricter = self.write('stricter.py', '# new', root=self.temp)
            for count, change in enumerate((mock.patch.object(self.grok, 'CONFIG', self.grok.CONFIG + '[ui]\n'),
                                            mock.patch.object(self.grok, 'SANDBOX', self.grok.SANDBOX + '\n'),
                                            mock.patch.object(self.grok, 'TOOLS', 'grep'),
                                            mock.patch.dict(os.environ, {'HTTPS_PROXY': 'http://proxy'}),
                                            mock.patch.dict(os.environ, {'SSL_CERT_DIR': '/certs'}),
                                            mock.patch.object(self.check, '__file__', str(stricter)))):
                with self.subTest(count):
                    ensure(self.grok_home)
                    checks.reset_mock()
                    with change:
                        ensure(self.grok_home)
                    self.assertEqual(checks.call_count, 1)

    def test_a_changed_settings_file_is_put_back_before_it_counts(self):
        # The check uses settings of its own, so a pass says nothing about a file that somebody changed.
        self.write('sandbox.toml', '[profiles.review]\nextends = "workspace"\n', root=self.grok_home)
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]):
            self.grok.ensure_isolated(self.grok_home)
        self.assertEqual((self.grok_home / 'sandbox.toml').read_text(), self.grok.SANDBOX)

    def test_another_search_tool_runs_the_check_again(self):
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]) as checks:
            self.grok.ensure_isolated(self.grok_home)
            self.write('.grok/vendor/rg-1', 'newer tool\n', root=self.home)
            self.grok.ensure_isolated(self.grok_home)
            (self.home / '.grok').rename(self.home / 'away')
            self.grok.ensure_isolated(self.grok_home)
        self.assertEqual(checks.call_count, 3)

    def test_changed_system_settings_run_the_check_again(self):
        system = self.temp / 'etc/requirements.toml'
        with mock.patch.object(self.grok, 'SYSTEM_SETTINGS', (str(system),)), \
                mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]) as checks:
            for count, content in enumerate((None, None, 'a = 1\n', 'a = 1\n', 'a = 2\n', ''), 1):
                if content is not None:
                    self.write('etc/requirements.toml', content, root=self.temp)
                self.grok.ensure_isolated(self.grok_home)
                self.assertEqual(checks.call_count, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 4}[count])
            system.unlink()
            self.grok.ensure_isolated(self.grok_home)
            self.assertEqual(checks.call_count, 5)

    def test_anything_else_that_grok_would_load_is_refused(self):
        files = ('requirements.toml', 'managed_config.toml', 'trusted_folders.toml', 'pager.toml', 'another.toml', 'AGENTS.md',
                 'agents.md', 'AGENTS.override.md', 'AGENT.md', 'CLAUDE.md', 'CLAUDE.local.md', 'GROK.md', 'hooks-paths',
                 'team_hooks.json', 'settings.json', 'mcp.json', '.mcp.json', 'lsp.json', 'package.json', '.npmrc', 'hooks/a.json',
                 'rules/a.md', 'skills/a/SKILL.md', 'commands/a.md', 'plugins/a/plugin.json', 'installed-plugins/registry.json',
                 'agents/a.md', 'roles/a.toml', 'personas/a.toml', 'workflows/a.js', 'bundled/skills/a/SKILL.md',
                 'bundles/a/b', 'extensions/a', 'node_modules/a/index.js', '.node_modules/a/index.js', '.claude/CLAUDE.md')
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]) as checks:
            for cached in (False, True):
                if cached:
                    self.grok.ensure_isolated(self.grok_home)
                checks.reset_mock()
                for name in files:
                    with self.subTest(name, cached=cached):
                        path = self.write(name, 'content\n', root=self.grok_home)
                        self.assertIn(name.split('/')[0], self.assertRefused(self.grok.ensure_isolated, self.grok_home))
                        self.assertEqual(path.read_text(), 'content\n')
                        top = self.grok_home / name.split('/')[0]
                        shutil.rmtree(top) if top.is_dir() else top.unlink()
                checks.assert_not_called()

    def test_a_link_to_settings_is_refused(self):
        self.grok_home.mkdir()
        (self.temp / 'empty').mkdir()  # now, but not for ever
        (self.grok_home / 'rules').symlink_to(self.temp / 'empty')
        self.assertIn('rules', self.assertRefused(self.grok.ensure_isolated, self.grok_home))

    def test_what_grok_itself_leaves_behind_passes(self):
        for name in ('requirements.toml', 'managed_config.toml', 'trusted_folders.toml', 'hooks-paths', 'installed-plugins/registry.lock'):
            self.write(name, '', root=self.grok_home)
        for name in ('hooks', 'bundled', 'bundles'):
            (self.grok_home / name).mkdir()
        for name in ('auth.json', 'docs/user-guide/12-project-rules.md', 'logs/unified.jsonl', 'daemon/x', 'sessions/a/b/chat_history.jsonl',
                     'models_cache.json', 'agent_id', 'version.json', 'something-new/x'):
            self.write(name, 'content\n', root=self.grok_home)
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]) as checks:
            self.grok.ensure_isolated(self.grok_home)
            self.grok.ensure_isolated(self.grok_home)
        self.assertEqual(checks.call_count, 1)

    def test_a_failed_check_blocks_and_is_not_remembered(self):
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]):
            self.grok.ensure_isolated(self.grok_home)
        self.fake('version', 'grok 1.1')
        for result in ([('read', True, ''), ('read outside', False, 'leaked')], []):
            with self.subTest(result), mock.patch.object(self.check, 'run_checks', return_value=result):
                self.assertIn('Grok was not called', self.assertRefused(self.grok.ensure_isolated, self.grok_home))
                self.assertFalse((self.grok_home / 'isolation.json').exists())

    def test_a_system_error_is_a_reason_like_any_other(self):
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]), \
                mock.patch.object(shutil, 'copytree', side_effect=PermissionError(13, 'Permission denied', 'vendor')):
            self.assertIn('Permission denied', self.assertRefused(self.grok.ensure_isolated, self.grok_home))

    def test_a_folder_that_no_rule_can_close_is_refused(self):
        with mock.patch.object(self.check, 'run_checks', return_value=[('read', True, '')]) as checks:
            self.assertIn('no rule', self.assertRefused(self.grok.ensure_isolated, self.temp / 'grok (new)'))
        checks.assert_not_called()


if __name__ == '__main__':
    unittest.main()
