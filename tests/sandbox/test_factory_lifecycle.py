"""Making, starting, stopping and opening factories in containers (src/sandbox/factory-sandbox, ADR-042)."""
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest

from support import ROOT

PROGRAM = ROOT / 'src/sandbox/factory-sandbox'
sys.path.insert(0, str(PROGRAM.parent))  # As when it runs.
from sandboxlib import ssh
# A Docker whose containers, networks and volumes are what the calls made of them. A container keeps what each of its
# starts printed, and one that is not `ready`, now or `later`, has ended. `interrupts` is a signal that arrives then. `taken` volumes appear just before their creation.
DOCKER = f'''#!{sys.executable}
import json, os, pathlib, sys
path = pathlib.Path(__file__).with_name('docker.json')
state = json.loads(path.read_text())
args = sys.argv[1:]
state['calls'].append(args)
objects = {{'ps': 'container', 'network': 'network', 'volume': 'volume'}}
def options(name):
    return [args[i + 1] for i, arg in enumerate(args) if arg == name]
def listed(kind):
    label = ''.join(options('--filter')).removeprefix('label=')
    found = [n for n, o in state[kind].items() if not label or any(
        one == label or one.startswith(label + '=') for one in o.get('labels', [o['label']]))]
    if any('.Label' in part for part in args):
        found = [state[kind][n]['label'].partition('=')[2] for n in found]
    print('\\n'.join(found))
def begin(found):
    found['running'] = state['ready'] or 'interrupts' in state
    found['starts'].append({{True: 'factory-start: ready id', False: 'factory-start: no luck\\x1b[2J', 'later': 'closing panes',
                             'warned': 'factory-start: a \\x1b]52;warning\\nfactory-start: ready id'}}[state['ready']])
def save():
    fresh = path.with_name('docker.json.new')
    fresh.write_text(json.dumps(state))
    fresh.replace(path)
if args[0] in state.get('fails', []) or {{' '.join(args[:2]), ' '.join(args[:3])}} & set(state.get('fails', [])):
    save()
    sys.exit('refused by the test')
if args[0] == 'info':
    print(json.dumps({{name: {{}} for name in state['runtimes']}}))
elif args[:2] == ['image', 'ls']:
    label = options('--filter')[0].removeprefix('label=').split('=')
    print(*[tag for tag, labels in state['images'].items() if tag == args[-1] and list(labels.items()) == [tuple(label)]])
elif args[:2] == ['image', 'inspect']:
    print(json.dumps([dict(Config=dict(Labels=state['images'][args[2]]))]))
elif args[0] == 'build':
    sys.stdin.buffer.read()
    state['images'][options('--tag')[0]] = dict([options('--label')[0].split('=')])
elif args[0] == 'ps' or args[1] == 'ls':
    listed(objects[args[0]])
elif args[1] == 'create':
    # Docker gives back a volume that exists, as it is.
    made = dict(label=options('--label')[0], labels=options('--label'))
    state[args[0]].setdefault(args[-1], dict(label='') if args[-1] in state.get('taken', []) else made)
    if args[0] == 'network':
        state['network'][args[-1]]['joined'] = state.get('joins', [])
elif args[:2] == ['network', 'disconnect']:
    state['network'][args[3]]['joined'].remove(args[4])
elif args[:2] == ['network', 'rm'] and state['network'][args[2]]['joined']:
    save()
    sys.exit('network in use')
elif args[1] == 'rm' or args[0] == 'rm':
    for name in (arg for arg in args[1:] if arg != 'rm' and not arg.startswith('--')):
        del state['container' if args[0] == 'rm' else args[0]][name]
elif args[0] == 'run' and '--rm' in args:
    pass
elif args[0] == 'run':
    name = options('--name')[0]
    state['container'][name] = dict(label=options('--label')[0], labels=options('--label'),
                                    port=options('--publish')[0].split(':')[1],
                                    image=args[-1], env=options('--env'), network=options('--network')[0], starts=[])
    begin(state['container'][name])
    print(name)
elif args[0] == 'start':
    if not state['container'][args[-1]]['running']:
        begin(state['container'][args[-1]])
elif args[0] == 'stop':
    state['container'][args[-1]]['running'] = False
elif args[0] == 'logs':
    if 'interrupts' in state:
        os.kill(os.getppid(), state['interrupts'])
    starts = state['container'][args[-1]]['starts']
    print(*starts[int(options('--since')[0]) if options('--since') else 0:], sep='\\n', file=sys.stderr)
    if state['ready'] == 'later':
        starts[-1] = 'factory-start: ready id'
elif args[:2] == ['network', 'inspect']:
    found = state['network'][args[2]]
    print(json.dumps([dict(Labels=dict([found['label'].split('=')]), Containers=dict.fromkeys(found['joined'], {{}}))]))
elif args[:2] == ['container', 'inspect']:
    if state.pop('interrupts-inspect', False):
        save()
        os.kill(os.getppid(), 15)
    found = state['container'][args[2]]
    print(json.dumps([dict(
        Id=args[2], Name='/' + args[2], Config=dict(Env=found['env'], Image=found['image']),
        State=dict(Running=found['running'], Status='running' if found['running'] else 'exited',
                   StartedAt=str(len(found['starts']) - 1)),
        HostConfig=dict(PortBindings={{'22/tcp': [dict(HostPort=found['port'])]}} if found['port'] else None),
        NetworkSettings=dict(Networks={{found['network']: {{}}}}))]))
elif args[0] == 'exec' and 'curl' in args[-1]:
    factory, = [v.split('=')[1] for v in state['container'][args[4]]['env'] if v.startswith('FACTORY_ID=')]
    print(json.dumps(dict(data=[dict(id='factory-' + factory)])) + '\\n200', end='')
elif args[0] == 'exec' and 'authorized_keys' in args[-1]:
    state['authorized'] = sys.stdin.read()
elif args[0] == 'exec' and 'ssh_host' in args[-1]:
    print('ssh-ed25519 HOSTKEY root@box')
save()
'''
ISSUED = runpy.run_path(str(PROGRAM))['CONFIGURATION'].pattern.replace('([A-Za-z0-9+/=]+)', 'a2V5cw==')
LANGFUSE = f'''#!{sys.executable}
import json, os, pathlib, signal, sys
state = pathlib.Path(__file__).parents[2] / 'docker.json'
def clean(*_):
    state.with_name('cleaned').touch()
    sys.exit(1)
if sys.argv[1:2] == ['issue']:
    if 'interrupts-issue' in json.loads(state.read_text()):
        signal.signal(signal.SIGTERM, clean)
        os.kill(os.getppid(), signal.SIGTERM)
        signal.pause()
    print({ISSUED!r}, end='')
'''
# The models' logins have tests of their own (test_logins).
LOGINS = '''import contextlib, json, pathlib
from .host import Refused, alone
@contextlib.contextmanager
def approving():
    with alone():  # Before the deletion takes it itself.
        pass
    log.with_name('approving').touch()
    yield
    log.with_name('approving').unlink()
log = pathlib.Path(__file__).with_name('log.json')
def _does(name):
    def called(*given):
        with alone():  # As the real ones: a caller that held it would wait forever.
            done = json.loads(log.read_text()) if log.exists() else []
            log.write_text(json.dumps([*done, [name, *given]]))
        if log.with_name(f'{name}-fails').exists():
            raise Refused('no such login')
        return 'logged in'
    return called
login, resume, pause, forget, models, github = map(_does, ('login', 'resume', 'pause', 'forget', 'models', 'github'))
def pending():
    return ['one token waits']
'''


class FactoryLifecycleTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.library = self.root / 'src/sandbox/sandboxlib'
        for name in ('src/sandbox/Dockerfile', 'src/sandbox/factory-sandbox', 'src/sandbox/factory-start',
                     'src/sandbox/close_panes.py', 'src/bin/factorylib/__init__.py', 'src/bin/factorylib/core.py'):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.root / name)
        shutil.copytree(ROOT / 'src/bin/factorylib/runtime', self.root / 'src/bin/factorylib/runtime',
                        ignore=shutil.ignore_patterns('__pycache__'))
        self.program = self.root / 'src/sandbox/factory-sandbox'
        shutil.copytree(ROOT / 'src/sandbox/sandboxlib', self.library, ignore=shutil.ignore_patterns('__pycache__'))
        (self.library / 'logins.py').write_text(LOGINS)
        with (self.library / 'github.py').open('a') as module:  # Only its login: what `delete` asks of it is real.
            module.write('\n\nfrom .logins import github\ndef login(name, expected=None): return github(name)\n')
        for name, body in (('docker', DOCKER), ('src/bin/software-factory-langfuse', LANGFUSE),
                           ('ssh', f'#!{sys.executable}\nimport json, sys\nprint(json.dumps(sys.argv[1:]))\n')):
            (self.root / name).write_text(body)
            (self.root / name).chmod(0o755)
        self.docker(calls=[], container={}, network={}, volume={}, images={}, runtimes=['runc', 'sysbox-runc'], ready=True)

        self.environment = {**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'), 'PATH': f'{self.root}:{os.environ["PATH"]}'}

    def docker(self, **changes):
        path = self.root / 'docker.json'
        state = {**(json.loads(path.read_text()) if path.exists() else {}), **changes}
        path.write_text(json.dumps(state))
        return state

    def sandbox(self, *args, fails=None, types=''):
        done = subprocess.run([self.program, *args], capture_output=True, text=True, timeout=30, input=types,
                              env=self.environment)
        self.assertEqual(done.returncode != 0, bool(fails), done.stdout + done.stderr)
        if fails:
            self.assertIn(fails, done.stderr)
            self.assertNotIn('Traceback', done.stderr)
        return done.stderr if fails else done.stdout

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
        self.assertEqual([run[run.index(option) + 1] for option in ('--runtime', '--tmpfs', '--memory', '--cpus', '--pids-limit')],
                         ['sysbox-runc', '/run', '8g', '4', '16384'])

    def test_the_volume_gets_the_factorys_id_before_its_first_start_from_a_container_without_a_network(self):
        self.sandbox('create', 'one')
        prepare, start = [call for call in self.docker()['calls'] if call[0] == 'run']
        given = [[part for part in call if part.startswith('FACTORY_ID=')] for call in (prepare, start)]
        self.assertEqual(given[0], given[1])
        self.assertEqual((prepare[prepare.index('--network') + 1], prepare[prepare.index('--volume') + 1]), ('none', 'one:/factory'))
        volume = self.root / 'volume'
        volume.mkdir()
        subprocess.run(['sh', '-c', prepare[-1].replace('/factory/', f'{volume}/')], check=True, env={**os.environ, 'FACTORY_ID': 'id'})
        self.assertEqual([(path.name, path.read_text(), path.stat().st_mode & 0o777) for path in volume.iterdir()],
                         [('factory-id', 'id\n', 0o444)])

    def test_no_container_gets_the_proxies_of_the_hosts_docker(self):
        self.sandbox('create', 'one')
        for call in (call for call in self.docker()['calls'] if call[0] == 'run'):
            for name in ('HTTP_PROXY', 'https_proxy', 'ALL_PROXY', 'no_proxy'):
                self.assertIn(f'{name}=', call)

    def test_a_failed_attempt_leaves_nothing_and_touches_nothing_else(self):
        self.docker(joins=['langfuse-web'])  # A factory of the host that starts meanwhile joins Langfuse to every network.
        self.sandbox('create', 'one')
        before = {kind: self.docker()[kind] for kind in ('container', 'network', 'volume')}
        for changes, reason in ((dict(ready=False), 'two did not start: factory-start: no luck'), (dict(fails=['run']), 'docker run'),
                                (dict(fails=['network create']), 'docker network')):
            with self.subTest(changes):
                self.docker(**changes)
                self.sandbox('create', 'two', fails=reason)
                self.docker(ready=True, fails=[])
                self.assertEqual({kind: self.docker()[kind] for kind in before}, before)

    def test_what_cannot_be_removed_is_told_and_the_rest_goes(self):
        for broken, left in (('network rm', (['two'], [])), ('network ls --quiet', (['two'], [])), ('volume rm two', ([], ['two']))):
            with self.subTest(broken):
                self.docker(ready=False, fails=[broken], network={}, volume={})
                said = self.sandbox('create', 'two', fails='two did not start: factory-start: no luck')
                self.assertIn('remains, with the label software-factory.factory=', said)
                state = self.docker()
                self.assertEqual((state['container'], list(state['network']), list(state['volume'])), ({}, *left))

    def test_an_interruption_while_factories_are_found_is_not_taken_for_one_that_ended(self):
        self.sandbox('create', 'one')
        self.docker(**{'interrupts-inspect': True})
        self.sandbox('create', 'two', fails='interrupted')
        self.assertEqual(list(self.docker()['container']), ['one'])

    def test_an_interrupted_attempt_leaves_nothing(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number):
                self.docker(ready=False, interrupts=number)
                self.sandbox('create', 'two', fails='interrupted')
                self.assertEqual([self.docker()[kind] for kind in ('container', 'network', 'volume')], [{}, {}, {}])

    def test_a_volume_that_somebody_makes_meanwhile_is_neither_used_nor_removed(self):
        self.docker(taken=['one-docker'])
        self.sandbox('create', 'one', fails='somebody else')
        state = self.docker()
        self.assertEqual((state['volume'], state['network']), ({'one-docker': {'label': ''}}, {}))
        self.assertFalse([call for call in state['calls'] if call[0] == 'run'])

    def test_a_factory_that_langfuse_does_not_serve_stays_and_the_refusal_says_how_to_go_on(self):
        (self.root / 'src/bin/software-factory-langfuse').write_text('#!/bin/sh\nexit 1\n')
        self.sandbox('create', 'one', fails='factory-sandbox telemetry one')
        self.assertIn('one', self.docker()['container'])

    def test_an_interruption_while_keys_are_issued_lets_langfuses_program_clean_up(self):
        self.docker(**{'interrupts-issue': True})
        self.sandbox('create', 'one', fails='without Langfuse: interrupted')
        self.assertTrue((self.root / 'cleaned').exists())
        self.assertIn('one', self.docker()['container'])

    def test_an_interruption_the_caller_ignores_stays_ignored(self):
        self.docker(interrupts=signal.SIGHUP)
        done = subprocess.run(['sh', '-c', 'trap "" HUP; exec "$0" create one', self.program], env=self.environment,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stderr), (0, ''))

    def test_names_that_exist_or_would_mislead_are_refused_before_anything_is_made(self):
        self.docker(volume={'old-docker': dict(label='')}, network={'net': dict(label='', joined=[])})
        for name, reason in (('old', 'already a volume called old-docker'), ('net', 'already a network'), ('langfuse', 'a name has'),
                             ('redis', 'a name has'), ('software-factory-langfuse-issue', 'a name has'),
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
        build_context = runpy.run_path(str(self.program))['build_context']
        build_context.__globals__['SOURCE'] = self.root / 'src'  # Its library is already loaded, from the checkout.
        context, _ = build_context()
        with tarfile.open(fileobj=io.BytesIO(context)) as archive:
            names = archive.getnames()
            archive.extractall(self.root / 'image', filter='data')
        copied = {name for name in names if not name.startswith('factorylib/runtime/')}
        self.assertEqual(copied, {'Dockerfile', 'sandbox/factory-start', 'sandbox/close_panes.py', 'factorylib/__init__.py',
                                  'factorylib/core.py'})
        subprocess.run([sys.executable, '-c', 'from factorylib import runtime; runtime.shell_only'], check=True, cwd=self.root / 'image')
        self.docker(images={tag: {'software-factory.factory-image': 'another'}})
        self.sandbox('image')
        self.assertEqual(len([call for call in self.docker()['calls'] if call[0] == 'build']), 2)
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
        self.sandbox('stop', 'one')
        self.docker(ready='later', calls=[])  # What the first start said does not count for this one.
        self.sandbox('start', 'one')
        self.assertEqual(len([call for call in self.docker()['calls'] if call[0] == 'logs']), 2)
        self.docker(ready=False)
        self.sandbox('stop', 'one')
        for _ in range(2):
            self.sandbox('start', 'one', fails='did not start: factory-start: no luck\\x1b[2J')
        self.assertIn('one', self.docker()['volume'])
        for action in ('start', 'stop', 'attach'):
            self.sandbox(action, 'none', fails='no factory called none')

    def test_the_owner_sees_what_a_start_warns_about(self):
        self.docker(ready='warned')
        said = self.sandbox('create', 'one')
        self.assertIn('factory-start: a \\x1b]52;warning\n', said)  # Told, and harmless to this terminal.
        self.assertNotIn('ready id', said)

    def test_a_factory_gets_its_logins_when_it_is_made_and_uses_them_only_while_it_runs(self):
        self.assertIn('logged in\nlogged in\none runs', self.sandbox('create', 'one'))
        self.sandbox('stop', 'one')
        self.sandbox('start', 'one')
        factory = self.docker()['container']['one']['label'].partition('=')[2]
        self.assertIn('one token waits', self.sandbox('list'))
        self.assertIn('one token waits', self.sandbox('delete', 'one', types='one\n'))
        self.assertEqual(json.loads((self.library / 'log.json').read_text()),
                         [['login', 'one'], ['github', 'one'], ['pause', 'one'], ['resume', 'one'], ['forget', 'one', factory]])

    def test_a_factory_without_its_logins_stays_and_the_refusal_says_how_to_go_on(self):
        for name, failing, action, step in (('one', 'login', 'create', 'factory-sandbox login one`'), ('one', 'resume', 'start', 'OMP cannot work in it'),
                                            ('two', 'github', 'create', 'factory-sandbox login two github`')):
            (self.library / f'{failing}-fails').touch()
            self.sandbox(action, name, fails=step)
            self.assertTrue(self.docker()['container'][name]['running'])
            (self.library / f'{failing}-fails').unlink()

    def test_login_gives_every_login_or_only_the_one_that_was_asked_for(self):
        self.sandbox('create', 'one')
        for only, gives in (((), [['login', 'one', None], ['github', 'one']]), (('claude',), [['login', 'one', 'claude']]), (('github',), [['github', 'one']])):
            with self.subTest(only):
                (self.library / 'log.json').unlink()
                self.assertEqual(self.sandbox('login', 'one', *only), 'logged in\n' * len(gives))
                self.assertEqual(json.loads((self.library / 'log.json').read_text()), gives)

    def test_delete_looks_for_the_github_login_also_in_a_stopped_factory_and_names_the_one_it_cannot_revoke(self):
        for name in ('one', 'two'):
            self.sandbox('create', name)
            if name == 'two':
                self.sandbox('stop', name)
            factory = self.docker()['container'][name]['label'].partition('=')[2]
            token = dict(digest='0', made=f'{name}, made today')
            (self.root / 'state/software-factory/sandbox-github.json').write_text(json.dumps(dict(held={factory: [token]}, withdraw=[])))
            self.docker(calls=[])
            self.assertIn(f'Then use `factory-sandbox withdrawn`:\n  {name}, made today', self.sandbox('delete', name, types=f'{name}\n'))
            read, = [call for call in self.docker()['calls'] if 'oauth_token' in call[-1]]
            self.assertEqual((read[0], f'{name}:/factory:ro' in read, 'none' in read[read.index('--log-driver'):][:2] if name == 'two' else None),
                             ('exec', False, None) if name == 'one' else ('run', True, True))

    def test_delete_takes_one_factory_with_its_data_and_only_when_its_name_is_typed(self):
        for name in ('one', 'two'):
            self.sandbox('create', name)
            self.sandbox('attach', name)
        self.docker(volume={**self.docker()['volume'], 'three': dict(label='')})
        whole = self.docker()
        for typed in ('', 'y\n', 'two\n'):
            self.sandbox('delete', 'one', types=typed, fails='one stays as it is')
        # `one-docker` is only a volume of `one`.
        for name in ('three', 'none', 'one-docker'):
            self.sandbox('delete', name, types=f'{name}\n', fails=f'no factory called {name}')
        self.assertEqual([self.docker()[kind] for kind in ('container', 'network', 'volume')],
                         [whole[kind] for kind in ('container', 'network', 'volume')])
        self.docker(fails=['volume rm one'])
        self.sandbox('delete', 'one', types='one\n', fails='repeat `factory-sandbox delete one`')
        self.docker(fails=[])
        self.assertIn('one is deleted', self.sandbox('delete', 'one', types='one\n'))
        state = self.docker()
        self.assertEqual([sorted(state[kind]) for kind in ('container', 'network', 'volume')],
                         [['two'], ['two'], ['three', 'two', 'two-docker']])
        self.sandbox('create', 'shop-docker')
        self.sandbox('delete', 'shop', types='shop\n', fails='no factory called shop')
        self.assertIn('shop-docker', self.docker()['volume'])
        hosts = [path.name for path in (self.root / 'state/software-factory').glob('sandbox-host-*')]
        self.assertEqual(hosts, ['sandbox-host-two'])

    def test_a_container_that_only_prepares_a_volume_is_not_a_factory(self):
        self.docker(container={'busy': dict(label='software-factory.factory=x', port=None, image='i', env=[], network='none',
                                            running=True, starts=['x'])})
        self.assertNotIn('busy', self.sandbox('list'))
        self.sandbox('create', 'one')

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

    def test_a_factory_accepts_this_machines_key_once_and_keeps_the_others(self):
        self.sandbox('create', 'one')
        self.sandbox('attach', 'one')
        key = self.root / 'state/software-factory/sandbox-key'
        public = key.with_suffix('.pub').read_text()
        key.with_suffix('.pub').unlink()
        self.sandbox('attach', 'one')
        self.assertEqual(self.docker()['authorized'], public)
        self.assertEqual((key.stat().st_mode & 0o777, key.parent.stat().st_mode & 0o777), (0o600, 0o700))
        home = self.root / 'home'
        (home / '.ssh').mkdir(parents=True)
        accepted = home / '.ssh/authorized_keys'
        accepted.write_text('another key')
        for _ in range(2):
            subprocess.run(['sh', '-c', ssh.AUTHORIZE], input=public, text=True, check=True,
                           env={**os.environ, 'HOME': str(home)})
        self.assertEqual(accepted.read_text(), f'another key\n{public}')


if __name__ == '__main__':
    unittest.main()
