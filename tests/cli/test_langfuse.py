"""This machine's Langfuse: its credentials, its projects and the factories' networks (src/bin/software-factory-langfuse)."""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.request import OpenerDirector

import yaml

from support import ROOT, factory_process
from support.cli import FACTORY
from support.ticket import refuses

from factorylib import runtime

# Docker with a Langfuse whose initialization creates the keys of the web service's environment after `delay` questions.
DOCKER = f'''#!{sys.executable}
import json, os, pathlib, re, signal, sys
path = pathlib.Path(__file__).with_name('docker.json')
state = json.loads(path.read_text())
args = sys.argv[1:]
state['calls'].append(args)
out, code = '', 0
if args[0] == 'compose' and 'version' not in args:
    values = dict(line.split('=', 1) for line in pathlib.Path(args[args.index('--env-file') + 1]).read_text().splitlines())
    values = {{**values, **{{k: v for k, v in os.environ.items() if k.startswith('LANGFUSE_INIT_')}}}}
    project = values.get('LANGFUSE_INIT_PROJECT_ID', 'software-factory')
    if 'up' in args or 'run' in args:
        if not (state.get('broken') and 'run' in args):
            state['pending'][values['LANGFUSE_INIT_PROJECT_PUBLIC_KEY']] = [project, state.get('delay', 0)]
        if 'run' in args and state.get('occupied'):
            sys.exit('the name is already in use')
        if 'run' in args:
            state['once'] = not state.get('broken')
            state['holds'] = 'once-id'
            if state.get('hangup'):
                signal.signal(signal.SIGHUP, signal.SIG_IGN)
                os.killpg(0, signal.SIGHUP)
            state['database'] = values['POSTGRES_PASSWORD']
            state['issued'] = ' '.join(values[f'LANGFUSE_INIT_PROJECT_{{kind}}_KEY'] for kind in ('PUBLIC', 'SECRET'))
    elif 'psql' in args:
        key = re.search("public_key = '(.*)'", args[-1])[1]
        project, left = state['pending'].get(key, ('', 0))
        if left:
            state['pending'][key][1] -= 1
            out, code = 'ERROR: relation "api_keys" does not exist', 1
        else:
            out = project
    elif 'ps' in args:
        out = 'web'
elif args[:2] == ['network', 'ls']:
    out = '\\n'.join(state['networks'])
elif args[:2] == ['network', 'connect']:
    code = int(args[-2] in state.get('gone', []))
    state['attached'] += [] if code else [args[-2]]
elif args[0] == 'logs':
    out = 'initialization failed with ' + state['issued'] + ' at ' + state['database']
elif args[0] == 'ps':
    ours = {{'label=com.docker.compose.oneoff=True', 'label=com.docker.compose.project=software-factory-langfuse'}} <= set(args)
    out = state.get('holds', '') if ours else state.get('occupied', '')
elif args[:2] == ['rm', '--force'] and not state.get('stuck'):
    if state.get('hangup'):
        os.killpg(0, signal.SIGHUP)
    state['holds'] = ''
elif args[0] == 'inspect' and args[-1] == 'web':
    out = ' '.join(state['attached'])
elif args[0] == 'inspect':
    out = 'true' if state.get('once') else 'false'
path.write_text(json.dumps(state))
print(out, file=sys.stderr if code else sys.stdout)
sys.exit(code)
'''


class LangfuseTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.state = self.home / 'state/software-factory'
        (self.home / 'docker').write_text(DOCKER)
        (self.home / 'docker').chmod(0o755)
        self.docker(calls=[], pending={}, networks=[], attached=[])

    def docker(self, **changes):
        path = self.home / 'docker.json'
        state = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps({**state, **changes}))
        return {**state, **changes}

    def environment(self, **env):
        return {**os.environ, 'HOME': str(self.home), 'XDG_STATE_HOME': str(self.home / 'state'),
                'PATH': f'{self.home}:{os.environ["PATH"]}', **env}

    def run_program(self, *args, fails=None, **env):
        done = subprocess.run([ROOT / 'src/bin/software-factory-langfuse', *args], capture_output=True, text=True, timeout=30,
                              env=self.environment(**env))
        self.assertEqual(done.returncode != 0, bool(fails), done.stderr)
        if fails:
            self.assertIn(fails, done.stderr)
        return done.stdout

    @staticmethod
    def keys(telemetry):
        return base64.b64decode(re.search('Basic%20([^,]+),', telemetry)[1]).decode().split(':')

    def test_first_start_ignores_inherited_keys_and_later_starts_keep_the_private_credentials(self):
        self.assertEqual(self.run_program(LANGFUSE_INIT_PROJECT_ID='other', LANGFUSE_INIT_PROJECT_PUBLIC_KEY='pk-lf-other'), '')
        self.assertEqual([project for project, _ in self.docker()['pending'].values()], ['software-factory'])
        files = [self.state / name for name in ('langfuse.env', 'telemetry.env')]
        before = [path.read_bytes() for path in files]
        self.assertEqual([path.stat().st_mode & 0o777 for path in files], [0o600] * 2)
        public, secret = self.keys(before[1].decode())
        self.assertIn(f'LANGFUSE_INIT_PROJECT_PUBLIC_KEY={public}\nLANGFUSE_INIT_PROJECT_SECRET_KEY={secret}\n', before[0].decode())
        self.run_program()
        self.assertEqual([path.read_bytes() for path in files], before)
        self.check_observations()

    def check_observations(self):
        # Use the credentials just issued, with the HTTP boundary replaced by two pages.
        metadata = {'resourceAttributes.langfuse.trace.metadata.factory_run_id': 'run'}
        def page(identifier, cursor):
            row = dict(id=identifier, startTime='2026-01-01T00:00:00Z', metadata=metadata)
            return BytesIO(json.dumps(dict(data=[row], meta=dict(cursor=cursor))).encode())

        with patch.dict(os.environ, self.environment()), patch.object(
                OpenerDirector, 'open', side_effect=[page('b', 'next'), page('a', None)]) as request:
            pages = list(runtime.observation_pages(since='2026-01-01T00:00:00Z'))
            self.assertEqual([p['request_cursor'] for p in pages], [None, 'next'])
            query = parse_qs(urlsplit(request.call_args.args[0].full_url).query)
            self.assertEqual(query['cursor'], ['next'])
            self.assertEqual(query['limit'], ['100'])
            self.assertEqual(query['fromStartTime'], ['2026-01-01T00:00:00Z'])
        for invalid in ([], dict(data={}, meta={}), dict(data=[], meta=None)):
            with patch.dict(os.environ, self.environment()), patch.object(
                    OpenerDirector, 'open', return_value=BytesIO(json.dumps(invalid).encode())):
                refuses(self, 'telemetry_access', list, runtime.observation_pages())
        for cursor in ('next', '', 1):
            with patch.dict(os.environ, self.environment()), patch.object(
                    OpenerDirector, 'open', side_effect=[page('b', 'next'), page('a', cursor)]):
                refuses(self, 'telemetry_access', list, runtime.observation_pages())
        export = self.home / 'pages.jsonl'
        refuses(self, 'telemetry_pages', list, runtime.exported_pages(export))
        export.write_text(''.join(json.dumps(p) + '\n' for p in pages))
        result = factory_process.run([FACTORY, 'telemetry', 'summary', '--run', 'run', '--pages', export],
                                     capture_output=True, check=True)
        self.assertEqual([row['id'] for row in json.loads(result.stdout)['data']['timeline']], ['a', 'b'])
        with export.open('a') as stream:
            stream.write(json.dumps(dict(data=[], meta={}, request_cursor=None)) + '\n')
        result = factory_process.run([FACTORY, 'telemetry', 'summary', '--run', 'run', '--pages', export],
                                     capture_output=True)
        self.assertEqual(json.loads(result.stdout)['violations'][0]['code'], 'telemetry_pages')
        for tool, code, call, value in (('jq', 'telemetry_projection', runtime.project_page, pages[0]),
                                        ('bun', 'telemetry_report', runtime.review_report, pages)):
            with patch.dict(os.environ, PATH=str(self.home)):
                program = self.home / tool
                for exit_code in (None, 1, 0):
                    if exit_code is not None:
                        program.write_text(f'#!/bin/sh\necho "not JSON"\nexit {exit_code}\n')
                        program.chmod(0o700)
                    refuses(self, code, call, value, self.home / 'report.ts')

    def test_it_waits_until_langfuse_has_created_its_tables_and_keys(self):
        # A pilot factory asked at once: the tables did not exist, and its own initialization collided with this one.
        self.docker(delay=2)
        self.run_program('issue', 'factory-x', 'Factory X')
        calls = self.docker()['calls']
        run, = [i for i, call in enumerate(calls) if 'run' in call]
        self.assertEqual(sum('psql' in call for call in calls[:run]), 3)

    def test_incomplete_mismatched_or_readable_credentials_are_refused_and_kept(self):
        self.run_program()
        telemetry = self.state / 'telemetry.env'
        good = telemetry.read_text()
        telemetry.write_text(good.replace('Basic%20', 'Basic%20AAAA'))
        self.run_program(fails='do not match')
        # Bash names the line it cannot read, which here holds the credentials.
        telemetry.write_text(good.replace('version=4', 'version=4)'))
        done = subprocess.run([ROOT / 'src/bin/software-factory-langfuse'], capture_output=True, text=True, timeout=30,
                              env=self.environment())
        self.assertIn('do not match', done.stderr)
        self.assertFalse(good.split('Basic%20')[1].split(',')[0] in done.stdout + done.stderr)
        telemetry.write_text(good)
        telemetry.chmod(0o644)
        self.run_program(fails='Unsafe permissions')
        telemetry.unlink()
        self.run_program(fails='Incomplete state')
        self.assertTrue((self.state / 'langfuse.env').exists())

    def test_the_web_service_joins_the_factories_networks_it_is_not_in(self):
        self.docker(networks=['net-a', 'net-b'], attached=['net-a'])
        self.run_program()
        connected = [call for call in self.docker()['calls'] if call[:2] == ['network', 'connect']]
        self.assertEqual(self.docker()['attached'], ['net-a', 'net-b'])
        self.assertEqual(connected, [['network', 'connect', '--alias', 'langfuse', '--gw-priority', '-1', 'net-b', 'web']])
        listed, = [call for call in self.docker()['calls'] if call[:2] == ['network', 'ls']]
        self.assertIn('label=software-factory.factory', listed)

    def test_a_network_that_cannot_be_joined_stops_no_other_factory(self):
        self.docker(networks=['net-gone', 'net-b'], gone=['net-gone'])
        self.run_program()
        self.assertEqual(self.docker()['attached'], ['net-b'])

    def test_the_compose_file_takes_a_project_and_answers_in_every_network(self):
        web = yaml.safe_load((ROOT / 'resources/deploy/langfuse/compose.yml').read_text())['services']['langfuse-web']
        self.assertEqual(web['ports'], ['127.0.0.1:3037:3000'])
        for name, value in (('HOSTNAME', '0.0.0.0'),
                            ('LANGFUSE_INIT_PROJECT_ID', '${LANGFUSE_INIT_PROJECT_ID:-software-factory}'),
                            ('LANGFUSE_INIT_PROJECT_NAME', '${LANGFUSE_INIT_PROJECT_NAME:-Software Factory}')):
            self.assertEqual(web['environment'][name], value)

    def test_a_project_gets_its_own_keys_which_no_command_line_shows(self):
        self.run_program()
        own = self.keys((self.state / 'telemetry.env').read_text())
        issued = self.run_program('issue', 'factory-x', 'Factory X')
        public, secret = self.keys(issued)
        self.assertNotIn(public, own)
        self.assertEqual(self.docker()['pending'][public][0], 'factory-x')
        self.assertNotIn(secret, json.dumps(self.docker()['calls']))
        self.assertNotIn(secret, ''.join(path.read_text() for path in self.state.iterdir()))
        self.assertTrue(runpy.run_path(str(ROOT / 'src/sandbox/factory-sandbox'))['CONFIGURATION'].fullmatch(issued))
        # The file has the shape of this machine's own, which is what the launchers check.
        self.assertEqual(issued.replace(issued.split('Basic%20')[1].split(',')[0], ''),
                         re.sub('(?<=Basic%20)[^,]+', '', (self.state / 'telemetry.env').read_text()))

    def test_a_failed_initialization_ends_at_once_and_leaves_no_keys_behind(self):
        self.docker(broken=True)
        done = subprocess.run([ROOT / 'src/bin/software-factory-langfuse', 'issue', 'factory-x', 'Factory X'],
                              capture_output=True, text=True, timeout=30, env=self.environment())
        self.assertEqual((done.returncode, done.stdout), (1, ''))
        self.assertIn('initialization failed with PUBLIC SECRET at POSTGRES_PASSWORD', done.stderr)
        self.assertIn('did not confirm the keys of project factory-x', done.stderr)
        # The one-off container held them in its configuration.
        self.assertEqual([call for call in self.docker()['calls'] if call[0] in ('compose', 'rm')][-1],
                         ['rm', '--force', 'once-id'])
        self.assertEqual(self.docker()['holds'], '')

    def test_no_keys_are_given_out_while_a_container_still_holds_them(self):
        self.docker(stuck=True)
        self.assertEqual(self.run_program('issue', 'factory-x', 'Factory X', fails='docker rm --force software-factory-langfuse-issue'), '')

    def test_a_terminal_that_closes_while_keys_are_issued_leaves_no_container_that_holds_them(self):
        self.docker(hangup=True)
        done = subprocess.run([ROOT / 'src/bin/software-factory-langfuse', 'issue', 'factory-x', 'Factory X'],
                              capture_output=True, text=True, timeout=30, env=self.environment(), start_new_session=True)
        self.assertEqual((done.returncode, done.stdout, self.docker()['holds']), (1, '', ''))

    def test_a_container_of_somebody_else_with_the_name_stays(self):
        self.docker(occupied='theirs')
        self.assertEqual(self.run_program('issue', 'factory-x', 'Factory X', fails='the name is already in use'), '')
        self.assertFalse([call for call in self.docker()['calls'] if call[0] == 'rm'])

    def test_names_that_could_leave_a_query_or_an_option_are_refused(self):
        for args in (('issue', "x'; drop", 'X'), ('issue', 'x', '$(id)'), ('issue', 'x'), ('other',)):
            with self.subTest(args):
                self.run_program(*args, fails='software-factory-langfuse:')
        self.assertEqual(self.docker()['calls'], [])


if __name__ == '__main__':
    unittest.main()
