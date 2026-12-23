"""Making, starting, stopping and opening factories in containers (src/sandbox/factory-sandbox, ADR-042)."""
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest

from support import ROOT

PROGRAM = ROOT / 'src/sandbox/factory-sandbox'
# A Docker whose containers, networks and volumes are what the calls made of them. `says` is what a container prints, and
# one that does not say it is ready has ended.
DOCKER = f'''#!{sys.executable}
import json, pathlib, sys
path = pathlib.Path(__file__).with_name('docker.json')
state = json.loads(path.read_text())
args = sys.argv[1:]
state['calls'].append(args)
objects = {{'ps': 'container', 'network': 'network', 'volume': 'volume'}}
def options(name):
    return [args[i + 1] for i, arg in enumerate(args) if arg == name]
def listed(kind):
    label = ''.join(options('--filter')).removeprefix('label=')
    found = {{n: o for n, o in state[kind].items() if not label or o['label'].startswith(label)}}
    print('\\n'.join(found))
def save():
    path.write_text(json.dumps(state))
if args[0] in state.get('fails', []) or ' '.join(args[:2]) in state.get('fails', []):
    save()
    sys.exit('refused by the test')
if args[0] == 'info':
    print(json.dumps({{name: {{}} for name in state['runtimes']}}))
elif args[:2] == ['image', 'ls']:
    print(*[tag for tag in state['images'] if tag == args[-1]])
elif args[:2] == ['image', 'inspect']:
    print(json.dumps([dict(Config=dict(Labels=state['images'][args[2]]))]))
elif args[0] == 'build':
    sys.stdin.buffer.read()
    state['images'][options('--tag')[0]] = dict([options('--label')[0].split('=')])
elif args[0] == 'ps' or args[1] == 'ls':
    listed(objects[args[0]])
elif args[1] == 'create':
    state[args[0]][args[-1]] = dict(label=options('--label')[0])
elif args[1] == 'rm' or args[0] == 'rm':
    for name in args[2:]:
        del state['container' if args[0] == 'rm' else args[0]][name]
elif args[0] == 'run' and '--rm' in args:
    state['prepared'] = sys.stdin.read()
elif args[0] == 'run':
    state['container'][options('--name')[0]] = dict(
        label=options('--label')[0], running=state['ready'], port=options('--publish')[0].split(':')[1], image=args[-1],
        env=options('--env'), network=options('--network')[0])
elif args[0] in ('start', 'stop'):
    state['container'][args[-1]]['running'] = args[0] == 'start' and state['ready']
elif args[0] == 'logs':
    print('factory-start: ready id' if state['ready'] else 'factory-start: no luck', file=sys.stderr)
elif args[:2] == ['network', 'inspect']:
    print(json.dumps([dict(Labels=dict([state['network'][args[2]]['label'].split('=')]))]))
elif 'inspect' in args[:2]:
    print(json.dumps([dict(
        Id=name, Name='/' + name, Config=dict(Env=found['env'], Image=found['image']),
        State=dict(Running=found['running'], Status='running' if found['running'] else 'exited', StartedAt='now'),
        HostConfig=dict(PortBindings={{'22/tcp': [dict(HostPort=found['port'])]}}),
        NetworkSettings=dict(Networks={{found['network']: {{}}}})) for name, found in state['container'].items()
        if name in args]))
elif args[0] == 'exec' and 'curl' in args[-1]:
    factory = state['container'][args[4]]['env'][0].split('=')[1]
    print(json.dumps(dict(data=[dict(id='factory-' + factory)])) + '\\n200', end='')
elif args[0] == 'exec' and 'ssh_host' in args[-1]:
    print('ssh-ed25519 HOSTKEY root@box')
save()
'''
ISSUED = runpy.run_path(str(PROGRAM))['CONFIGURATION'].pattern.replace('([A-Za-z0-9+/=]+)', 'a2V5cw==')
LANGFUSE = f'''#!{sys.executable}
import sys
if sys.argv[1:2] == ['issue']:
    print({ISSUED!r}, end='')
'''


class FactoryLifecycleTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ('src/sandbox/Dockerfile', 'src/sandbox/factory-sandbox', 'src/sandbox/factory-start',
                     'src/sandbox/close_panes.py', 'src/bin/factorylib/__init__.py', 'src/bin/factorylib/core.py'):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.root / name)
        shutil.copytree(ROOT / 'src/bin/factorylib/runtime', self.root / 'src/bin/factorylib/runtime',
                        ignore=shutil.ignore_patterns('__pycache__'))
        self.program = self.root / 'src/sandbox/factory-sandbox'
        for name, body in (('docker', DOCKER), ('src/bin/software-factory-langfuse', LANGFUSE),
                           ('ssh', f'#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n')):
            (self.root / name).write_text(body)
            (self.root / name).chmod(0o755)
        self.docker(calls=[], container={}, network={}, volume={}, images={}, runtimes=['runc', 'sysbox-runc'], ready=True)

    def docker(self, **changes):
        path = self.root / 'docker.json'
        state = {**(json.loads(path.read_text()) if path.exists() else {}), **changes}
        path.write_text(json.dumps(state))
        return state

    def sandbox(self, *args, fails=None):
        done = subprocess.run([self.program, *args], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                              env={**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'),
                                   'PATH': f'{self.root}:{os.environ["PATH"]}'})
        self.assertEqual(done.returncode != 0, bool(fails), done.stdout + done.stderr)
        if fails:
            self.assertIn(fails, done.stderr)
            self.assertNotIn('Traceback', done.stderr)
        return done.stdout

    def test_a_new_factory_has_its_own_network_volumes_and_port_and_only_the_host_reaches_it(self):
        self.sandbox('create', 'one')
        self.sandbox('create', 'two')
        state = self.docker()
        self.assertEqual((sorted(state['volume']), sorted(state['network'])),
                         (['one', 'one-docker', 'two', 'two-docker'], ['one', 'two']))
        labels = {name: {state[kind][name]['label'] for kind in ('container', 'network', 'volume')} for name in ('one', 'two')}
        self.assertEqual([len(found) for found in labels.values()], [1, 1])
        self.assertNotEqual(labels['one'], labels['two'])
        self.assertNotEqual(state['container']['one']['port'], state['container']['two']['port'])
        run, = [call for call in state['calls'] if call[:4] == ['run', '--detach', '--name', 'one']]
        self.assertNotIn('--privileged', run)
        self.assertEqual([run[i + 1] for i, part in enumerate(run) if part == '--volume'],
                         ['one:/factory', 'one-docker:/var/lib/docker'])
        self.assertTrue(run[run.index('--publish') + 1].startswith('127.0.0.1:'))
        self.assertEqual((run[run.index('--runtime') + 1], run[run.index('--tmpfs') + 1]), ('sysbox-runc', '/run'))

    def test_the_volume_gets_the_public_key_and_the_private_one_stays_private(self):
        self.sandbox('create', 'one')
        key = self.root / 'state/software-factory/sandbox-key'
        self.assertEqual(self.docker()['prepared'], key.with_suffix('.pub').read_text())
        self.assertEqual((key.stat().st_mode & 0o777, key.parent.stat().st_mode & 0o777), (0o600, 0o700))

    def test_a_failed_attempt_leaves_nothing_and_touches_nothing_else(self):
        self.sandbox('create', 'one')
        before = {kind: self.docker()[kind] for kind in ('container', 'network', 'volume')}
        for changes, reason in ((dict(ready=False), 'two did not start: factory-start: no luck'), (dict(fails=['run']), 'docker run'),
                                (dict(fails=['network create']), 'docker network')):
            with self.subTest(changes):
                self.docker(**changes)
                self.sandbox('create', 'two', fails=reason)
                self.docker(ready=True, fails=[])
                self.assertEqual({kind: self.docker()[kind] for kind in before}, before)

    def test_a_factory_that_langfuse_does_not_serve_stays_and_the_refusal_says_how_to_go_on(self):
        (self.root / 'src/bin/software-factory-langfuse').write_text('#!/bin/sh\nexit 1\n')
        self.sandbox('create', 'one', fails='factory-sandbox telemetry one')
        self.assertIn('one', self.docker()['container'])

    def test_names_that_exist_or_would_mislead_are_refused_before_anything_is_made(self):
        self.docker(volume={'old-docker': dict(label='')}, network={'net': dict(label='')})
        for name, reason in (('old', 'already a volume called old-docker'), ('net', 'already a network'), ('langfuse', 'a name has'),
                             ('Up', 'a name has'), ('-x', ''), ('a b', 'a name has')):
            with self.subTest(name):
                self.sandbox('create', name, fails=reason or 'factory-sandbox')
        self.docker(runtimes=['runc'])
        self.sandbox('create', 'one', fails='install Sysbox')
        self.assertFalse([call for call in self.docker()['calls'] if call[0] == 'run' or 'create' in call])

    def test_the_image_is_built_once_from_the_start_program_and_the_runtime_adapters_only(self):
        tag = self.sandbox('image').strip()
        self.assertEqual(self.sandbox('image').strip(), tag)
        self.assertEqual(len([call for call in self.docker()['calls'] if call[0] == 'build']), 1)
        context, _ = runpy.run_path(str(self.program))['build_context']()
        names = tarfile.open(fileobj=io.BytesIO(context)).getnames()
        copied = {name for name in names if not name.startswith('factorylib/runtime/')}
        self.assertEqual(copied, {'Dockerfile', 'sandbox/factory-start', 'sandbox/close_panes.py', 'factorylib/__init__.py',
                                  'factorylib/core.py'})
        with (self.root / 'src/sandbox/factory-start').open('a') as program:
            program.write('# changed\n')
        self.assertNotEqual(self.sandbox('image').strip(), tag)

    def test_an_image_of_the_project_must_come_from_this_checkouts(self):
        tag = self.sandbox('image').strip()
        images = self.docker()['images']
        self.docker(images={**images, 'project:1': images[tag], 'other:1': {}})
        self.sandbox('create', 'one', '--image', 'other:1', fails=f'FROM {tag}')
        self.sandbox('create', 'one', '--image', 'project:1')
        self.assertEqual(self.docker()['container']['one']['image'], 'project:1')

    def test_stop_and_start_keep_the_factory(self):
        self.sandbox('create', 'one')
        self.sandbox('stop', 'one')
        self.assertIn('exited', self.sandbox('list'))
        self.sandbox('attach', 'one', fails='factory-sandbox start one')
        self.assertIn('one runs', self.sandbox('start', 'one'))
        self.assertIn('already runs', self.sandbox('start', 'one'))
        self.docker(ready=False)
        self.sandbox('stop', 'one')
        self.sandbox('start', 'one', fails='did not start: factory-start: no luck')
        self.assertIn('one', self.docker()['volume'])
        for action in ('start', 'stop', 'attach'):
            self.sandbox(action, 'none', fails='no factory called none')

    def test_attach_trusts_only_the_key_docker_shows_and_none_of_the_operators_ssh_settings(self):
        self.sandbox('create', 'one')
        port = self.docker()['container']['one']['port']
        for command, sent in (((), 'herdr'), (('bash',), 'bash'), (('git status; ls',), 'git status; ls'),
                              (('--', 'echo', 'a  b'), "echo 'a  b'")):
            with self.subTest(command):
                call = json.loads(self.sandbox('attach', 'one', *command))
                self.assertEqual((call[:2], call[-3:]), (['-F', '/dev/null'], ['factory@127.0.0.1', '--', sent]))
                self.assertEqual(call[call.index('-p') + 1], port)
                self.assertIn('StrictHostKeyChecking=yes', call)
        known, = [part.split('=')[1] for part in call if part.startswith('UserKnownHostsFile=')]
        self.assertEqual(Path(known).read_text(), 'one ssh-ed25519 HOSTKEY\n')


if __name__ == '__main__':
    unittest.main()
