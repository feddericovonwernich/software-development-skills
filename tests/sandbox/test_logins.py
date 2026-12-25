"""The models' logins of factories in containers (src/sandbox/sandboxlib/logins.py, ADR-042)."""
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from support import ROOT
from support.sandbox_docker import copy_run_reader

ONE, TWO = '0000000a-0000-4000-8000-00000000000a', '0000000b-0000-4000-8000-00000000000b'
SHIPPED = ['openai-codex/gpt-6.1-terra', 'openai-codex/gpt-6.2-sol']
# Docker with the factories of `state.json`; what runs in one sees its own folder of `volumes` as /factory.
DOCKER = f'''#!{sys.executable}
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
factories = json.loads((here / 'state.json').read_text())['factories']
args = sys.argv[1:]
if '.Label' in args[-1]:
    print(factories['one'] if args[0] == 'ps' else '')
elif args[0] == 'ps':
    print('\\n'.join(factories))
elif args[:2] == ['container', 'inspect']:
    print(json.dumps([dict(Id=name, Name='/' + name, Config=dict(Env=['FACTORY_ID=' + factories[name]], Image='i'),
                           State=dict(Running=True, Status='running'),
                           HostConfig=dict(PortBindings={{'22/tcp': [dict(HostPort='14200')]}}),
                           NetworkSettings=dict(Networks={{name: {{}}}})) for name in args[2:]]))
elif args[:2] == ['network', 'inspect']:
    print(json.dumps([dict(Labels={{'software-factory.factory': factories[args[2]]}})]))
elif args[:2] == ['exec', args[1]] and args[-1].endswith('.pub'):
    print('ssh-ed25519 HOSTKEY root@box')
elif args[0] == 'exec':
    volume = here / 'volumes' / args[4]
    sys.exit(subprocess.run(['sh', '-c', args[-1].replace('/factory/', f'{{volume}}/')],
                            env={{**os.environ, 'HOME': f'{{volume}}/home'}}).returncode)
'''
# The gateway as a factory sees it: it reads the clients the host wrote. The log keeps how many each request found.
CURL = f'''#!{sys.executable}
import hashlib, json, pathlib, re, sys
here = pathlib.Path(__file__).parent
served = json.loads((here / 'state.json').read_text())['served']
clients = json.loads((here / 'state/software-factory/sandbox-clients.json').read_text())
digest = hashlib.sha256(re.search('Bearer ([^"]*)', sys.stdin.read())[1].encode()).hexdigest()
with (here / 'requests').open('a') as log:
    log.write(f'{{len(clients)}}\\n')
for client in clients.values():
    if client['tokenSha256'] == digest:
        print(json.dumps(dict(data=[dict(id=model) for model in client['models'] if model in served])) + '\\n200', end='')
        break
else:
    print('\\n401', end='')
'''
UNITS = f'''#!{sys.executable}
import json, pathlib, sys
path = pathlib.Path(__file__).with_name('units.json')
units = json.loads(path.read_text())
args = sys.argv[1:]
if pathlib.Path(__file__).name == 'systemd-run':
    unit, = [arg.partition('=')[2] for arg in args if arg.startswith('--unit=')]
    units[unit + '.service'] = args
    with path.with_name('started').open('a') as log:
        log.write(unit + '\\n')
    meanwhile = path.with_name('meanwhile')  # What somebody else does while the forward opens.
    if 'forward' in unit and meanwhile.exists():
        exec(meanwhile.read_text())
        meanwhile.unlink()
elif path.with_name('systemd-fails').exists():
    sys.exit('no session')
elif '--property=Description' in args:
    print(*[arg.partition('=')[2] for arg in units.get(args[-1], []) if arg.startswith('--description=')])
elif 'show' in args:
    print('active' if args[-1] in units else 'inactive')
elif 'stop' in args:
    del units[args[-1]]
path.write_text(json.dumps(units))
'''
OMP = '''#!/bin/sh
[ ! -e "$(dirname "$0")/omp-fails" ] || exit 1
echo "$3: $4" >> "$HOME/.omp/agent/config.yml"
'''
CLAUDE = '''
def check():
    pass

def obtain():
    from .host import Refused, state_folder
    if (state_folder() / 'cancel').exists():
        raise Refused('no token')
    count = state_folder() / 'count'
    count.write_text((count.read_text() if count.exists() else '') + 'A')
    return 'sk-ant-oat01-' + count.read_text() * 60
'''


class Healthy(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_):
        pass


class LoginsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        server = ThreadingHTTPServer(('127.0.0.1', 0), Healthy)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        program = self.root / 'src/sandbox'
        shutil.copytree(ROOT / 'src/sandbox', program, ignore=shutil.ignore_patterns('__pycache__'))
        copy_run_reader(self.root)
        logins = (program / 'sandboxlib/logins.py').read_text()
        for port in ('3038', '3039'):
            logins = logins.replace(f"'127.0.0.1:{port}'", f"'127.0.0.1:{server.server_port}'")
        (program / 'sandboxlib/logins.py').write_text(logins.replace('range(30)', 'range(2)').replace('time.sleep(1)', 'pass'))
        (program / 'sandboxlib/claude_token.py').write_text(CLAUDE)
        cli = f"#!/bin/sh\necho '{json.dumps(dict(ok=True, data=dict(omp=[*SHIPPED, 'local/other'], claude=[])))}'\n"
        for name, body in (('docker', DOCKER), ('curl', CURL), ('systemctl', UNITS), ('systemd-run', UNITS), ('omp', OMP),
                           ('herdr', '#!/bin/sh\ncat "$HOME/agents"\n'), ('pgrep', '#!/bin/sh\n[ ! -e "$HOME/broken" ] || exit 3\n[ -e "$HOME/agents" ]\n'), ('src/bin/factory', cli)):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text(body)
            (self.root / name).chmod(0o755)
        (self.root / 'units.json').write_text('{}')
        self.state(factories={'one': ONE, 'two': TWO}, served=SHIPPED)
        for name in ('one', 'two'):
            (self.root / 'volumes' / name / 'home').mkdir(parents=True)

    def state(self, **changes):
        path = self.root / 'state.json'
        path.write_text(json.dumps({**(json.loads(path.read_text()) if path.exists() else {}), **changes}))

    def sandbox(self, *args, fails=None, types=''):
        done = subprocess.run([self.root / 'src/sandbox/factory-sandbox', *args], capture_output=True, text=True, timeout=30, input=types,
                              env={**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'), 'PATH': f'{self.root}:{os.environ["PATH"]}'})
        self.assertEqual(done.returncode != 0, bool(fails), done.stdout + done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        self.assertFalse('sk-ant' in done.stdout + done.stderr)
        self.assertIn(fails or '', done.stderr)
        return done.stdout

    def home(self, name, path):
        return self.root / 'volumes' / name / 'home' / path

    def host(self, name):
        return json.loads((self.root / 'state/software-factory' / name).read_text())

    def token(self, name):
        return self.home(name, '.omp/agent/models.yml').read_text().split('apiKey: ')[1].strip()

    def clients(self):
        """The digest and the models of each client, by factory."""
        return {client.split('.')[0]: (entry['tokenSha256'], entry['models']) for client, entry in self.host('sandbox-clients.json').items()}

    def map(self, *names, project='shop'):
        cli = self.home('one', f'../work/{project}/.software-factory/bin/factory')
        cli.parent.mkdir(parents=True, exist_ok=True)
        cli.write_text(f"#!/bin/sh\necho '{json.dumps(dict(ok=bool(names), data=dict(omp=names) if names else {}))}'\n")
        cli.chmod(0o755)

    def test_each_factory_has_a_client_of_its_own_and_the_host_keeps_only_its_digest(self):
        for name in ('one', 'two'):
            self.assertIn(', '.join(SHIPPED), self.sandbox('login', name, 'omp'))
        digests = {ONE: self.token('one'), TWO: self.token('two')}
        self.assertEqual(self.clients(), {factory: (hashlib.sha256(token.encode()).hexdigest(), SHIPPED)
                                          for factory, token in digests.items()})
        kept = ''.join(path.read_text() for path in (self.root / 'state/software-factory').iterdir())
        for token in digests.values():
            self.assertFalse(token in kept or token in (self.root / 'units.json').read_text())
        self.assertEqual(self.home('one', '.omp/agent/models.yml').stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / 'state/software-factory/sandbox-clients.json').stat().st_mode & 0o777, 0o600)

    def test_the_gateway_listens_only_on_this_machine_and_each_factory_reaches_it_by_its_own_forward(self):
        for name in ('one', 'two', 'one'):
            self.sandbox('login', name, 'omp')
        units = json.loads((self.root / 'units.json').read_text())
        self.assertEqual(sorted(units), [f'software-factory-{name}.service' for name in ('broker', 'forward-one', 'forward-two', 'gateway')])
        for name in ('broker', 'gateway'):
            self.assertTrue([part for part in units[f'software-factory-{name}.service'] if part.startswith('--bind=127.0.0.1:')])
        forward = units['software-factory-forward-one.service']
        self.assertTrue(forward[forward.index('-R') + 1].startswith('127.0.0.1:'))
        self.assertIn('StrictHostKeyChecking=yes', forward)
        self.assertIn('--property=TimeoutStopSec=130', units['software-factory-broker.service'])  # Or it can lose the host's login.
        self.assertEqual(len((self.root / 'started').read_text().split()), 4)  # The third login found them running.

    def test_a_new_client_works_before_the_old_one_goes_and_keeps_its_models(self):
        self.sandbox('login', 'one', 'omp')
        old = self.token('one')
        path = self.root / 'state/software-factory/sandbox-clients.json'
        (name, entry), = self.host('sandbox-clients.json').items()
        path.write_text(json.dumps({name: {**entry, 'models': SHIPPED[:1]}}))
        (self.root / 'requests').unlink()
        self.sandbox('login', 'one', 'omp')
        self.assertEqual((self.root / 'requests').read_text().split(), ['2'])
        self.assertNotEqual(self.token('one'), old)
        self.assertEqual(self.clients(), {ONE: (hashlib.sha256(self.token('one').encode()).hexdigest(), SHIPPED[:1])})
        self.assertEqual(len(self.host('sandbox-clients.json')), 1)

    def test_a_login_that_would_open_no_model_changes_nothing(self):
        self.sandbox('login', 'one', 'omp')
        before = self.token('one'), self.host('sandbox-clients.json')
        self.state(served=[])
        self.sandbox('login', 'one', 'omp', fails=f'does not offer {", ".join(SHIPPED)}')
        self.assertEqual((self.token('one'), self.host('sandbox-clients.json')), before)

    def test_a_model_that_is_gone_does_not_keep_a_client_that_may_have_leaked(self):
        self.sandbox('login', 'one', 'omp')
        old = self.token('one')
        self.state(served=SHIPPED[:1])
        self.assertIn(f'does not offer {SHIPPED[1]}', self.sandbox('login', 'one', 'omp'))
        self.assertEqual(self.clients(), {ONE: (hashlib.sha256(self.token('one').encode()).hexdigest(), SHIPPED)})
        self.assertNotEqual(self.token('one'), old)

    def test_a_login_that_was_cut_is_completed_by_the_next(self):
        self.sandbox('login', 'one', 'omp')
        (self.root / 'omp-fails').touch()
        self.sandbox('login', 'one', 'omp', fails='docker exec failed')
        self.assertIn(hashlib.sha256(self.token('one').encode()).hexdigest(),
                      [entry['tokenSha256'] for entry in self.host('sandbox-clients.json').values()])
        (self.root / 'omp-fails').unlink()
        self.map(*SHIPPED, 'openai-codex/gpt-9')
        self.sandbox('models', 'one', types='yes\n', fails='no finished OMP login')  # The old client would get them too.
        self.sandbox('login', 'one', 'omp')
        self.assertEqual(len(self.host('sandbox-clients.json')), 1)

    def test_no_login_changes_while_an_agent_is_open(self):
        self.home('one', 'agents').write_text(json.dumps(dict(result=dict(agents=[dict(agent='omp')]))))
        self.sandbox('login', 'one', fails='1 agents open')
        self.home('one', 'agents').write_text('something else')
        self.sandbox('login', 'one', fails='does not say')
        self.home('one', 'agents').write_text('{"result": {"agents": null}}')
        self.sandbox('login', 'one', fails='does not say')
        self.home('one', 'agents').unlink()
        self.home('one', 'broken').touch()
        self.sandbox('login', 'one', fails='docker exec failed')
        self.home('one', 'broken').unlink()
        self.home('one', 'agents').mkdir()  # Herdr runs and does not answer.
        self.sandbox('login', 'one', fails='docker exec failed')
        self.assertFalse(self.home('one', '.omp').exists())

    def test_a_start_brings_the_gateway_back_and_writes_the_configuration_again(self):
        self.sandbox('login', 'one', 'omp')
        models, config = (self.home('one', f'.omp/agent/{name}.yml') for name in ('models', 'config'))
        written = models.read_text()
        self.assertEqual(sorted(config.read_text().splitlines()),
                         ['dev.autoqaConsent: denied', 'providers.deltaTunnel: false', 'setupVersion: 3'])
        config.write_text('dev:\n  autoqaConsent: granted\n')
        models.write_text(written.replace('pi-native', 'other'))
        (self.root / 'units.json').write_text('{}')
        self.assertEqual(self.call('resume', 'one'), '')
        self.assertEqual(models.read_text(), written)
        self.assertNotIn('denied', config.read_text())  # The owner allowed it.
        self.assertEqual(len(json.loads((self.root / 'units.json').read_text())), 3)

    def test_a_login_that_ends_while_a_start_connects_is_not_undone(self):
        self.sandbox('login', 'one', 'omp')
        new = 'b' * 64
        clients = json.dumps({f'{ONE}.new': dict(tokenSha256=hashlib.sha256(new.encode()).hexdigest(), models=SHIPPED)})
        models = self.home('one', '.omp/agent/models.yml')
        (self.root / 'units.json').write_text('{}')
        (self.root / 'meanwhile').write_text(
            f"pathlib.Path({str(self.root / 'state/software-factory/sandbox-clients.json')!r}).write_text({clients!r})\n"
            f"pathlib.Path({str(models)!r}).write_text({models.read_text().replace(self.token('one'), new)!r})\n")
        self.assertEqual(self.call('resume', 'one'), '')
        self.assertEqual(self.token('one'), new)

    def test_the_client_of_another_factory_never_gets_a_forward(self):
        # A copied volume holds it.
        self.sandbox('login', 'two', 'omp')
        models = self.home('one', '.omp/agent/models.yml')
        models.parent.mkdir(parents=True)
        models.write_text(self.home('two', '.omp/agent/models.yml').read_text())
        self.assertIn('factory-sandbox login one omp', self.call('resume', 'one'))
        self.assertNotIn('software-factory-forward-one', (self.root / 'started').read_text())
        self.map(*SHIPPED)
        clients = self.root / 'state/software-factory/sandbox-clients.json'
        whole = json.loads(clients.read_text())
        clients.write_text(json.dumps({**whole, f'{ONE}.old': dict(tokenSha256='0' * 64, models=SHIPPED[:1])}))
        self.sandbox('models', 'one', types='yes\n', fails='no login of its own')
        clients.write_text(json.dumps(whole))
        gone = self.root / 'gone'
        (self.root / 'meanwhile').write_text(f'pathlib.Path({str(gone)!r}).write_text(str(not pathlib.Path({str(models)!r}).exists()))')
        self.state(served=[])
        self.sandbox('login', 'one', 'omp', fails='does not offer')
        self.assertEqual((gone.read_text(), models.exists()), ('True', False))

    def test_the_owner_decides_which_models_of_the_map_a_factory_may_use(self):
        self.map(*SHIPPED)
        self.sandbox('models', 'one', fails='factory-sandbox login one omp')
        self.sandbox('login', 'one', 'omp')
        self.assertIn('may already use', self.sandbox('models', 'one'))
        new = 'openai-codex/gpt-6.3-astra'
        self.map(new)
        self.state(served=[*SHIPPED, new])
        self.sandbox('models', 'one', types='y\n', fails='stay as they are')
        self.assertEqual(self.clients()[ONE][1], SHIPPED)
        self.assertIn(new, self.sandbox('models', 'one', types='yes\n'))
        self.assertEqual(self.clients()[ONE][1], [*SHIPPED, new])  # One that the map no longer names stays.

    def test_a_login_that_is_cut_while_the_owner_decides_gets_no_model_for_its_old_client(self):
        self.sandbox('login', 'one', 'omp')
        new = 'openai-codex/gpt-6.3-astra'
        self.map(*SHIPPED, new)
        self.state(served=[*SHIPPED, new])
        path = self.root / 'state/software-factory/sandbox-clients.json'
        two = {**self.host(path.name), f'{ONE}.new': dict(tokenSha256='0' * 64, models=SHIPPED)}
        with subprocess.Popen([self.root / 'src/sandbox/factory-sandbox', 'models', 'one'], text=True, stdin=subprocess.PIPE,
                              stderr=subprocess.PIPE, env={**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'),
                                                           'PATH': f'{self.root}:{os.environ["PATH"]}'}) as asked:
            while (line := asked.stderr.readline()) and 'also names' not in line:
                pass
            path.write_text(json.dumps(two))
            self.assertIn('changed meanwhile', asked.communicate('yes\n', timeout=30)[1])
        self.assertEqual(self.host(path.name), two)

    def test_a_model_the_gateway_does_not_offer_is_not_added_and_each_refusal_says_so(self):
        self.sandbox('login', 'one', 'omp')
        self.map(*SHIPPED, 'openai-codex/gpt-9')
        self.sandbox('models', 'one', types='yes\n', fails='does not offer openai-codex/gpt-9')
        self.assertEqual(self.clients()[ONE][1], SHIPPED)
        (self.root / 'curl').rename(self.root / 'moved')
        (self.root / 'curl').write_text('#!/bin/sh\necho not-json; printf 200\n')
        (self.root / 'curl').chmod(0o755)
        self.sandbox('models', 'one', types='yes\n', fails='nothing usable')
        self.assertEqual(self.clients()[ONE][1], SHIPPED)
        (self.root / 'moved').rename(self.root / 'curl')
        self.map(*SHIPPED)
        self.state(served=SHIPPED[:1])
        self.sandbox('models', 'one', fails=f'does not offer {SHIPPED[1]}')

    def test_a_project_in_the_home_and_one_without_omp_answer_too(self):
        self.sandbox('login', 'one', 'omp')
        self.map(*SHIPPED, project='../home/shop')
        self.assertIn('may already use', self.sandbox('models', 'one'))
        cli = self.home('one', 'shop/.software-factory/bin/factory')
        cli.write_text("#!/bin/sh\necho '" + json.dumps(dict(ok=True, data=dict(claude=['claude-opus-5-5']))) + "'\n")
        self.sandbox('models', 'one')

    def test_a_map_cannot_ask_for_a_whole_provider_or_write_on_the_terminal(self):
        self.sandbox('models', 'one', fails='no project of one')
        self.sandbox('login', 'one', 'omp')
        for wrong, reason in (('openai-codex/*', 'openai-codex/*'), ('anthropic/claude-opus-5-5', 'uses OMP only with openai-codex'),
                              ('openai-codex/\x1b[2J', '\\x1b[2J')):
            with self.subTest(wrong):
                self.map(*SHIPPED, wrong)
                self.sandbox('models', 'one', types='yes\n', fails=reason)
        self.map(*SHIPPED)
        self.map(project='broken')
        self.sandbox('models', 'one', types='yes\n', fails='no project of one')
        self.assertEqual(self.clients()[ONE][1], SHIPPED)

    def test_the_claude_token_is_only_in_the_factory_and_the_old_one_waits_for_its_owner(self):
        self.assertIn('for a year', self.sandbox('login', 'one', 'claude'))
        held = self.home('one', '.config/software-factory/claude.token')
        first, day = held.read_text().split()
        self.assertEqual((held.stat().st_mode & 0o777, len(day)), (0o600, 10))
        self.assertIn('No Claude Code token', self.sandbox('withdrawn'))
        self.assertIn('Withdraw these', self.sandbox('login', 'one', 'claude'))
        self.assertNotEqual(held.read_text().split()[0], first)
        record = self.host('sandbox-claude.json')
        self.assertEqual((list(record['held']), len(record['withdraw'])), ([ONE], 1))
        self.assertNotIn('sk-ant', json.dumps(record))
        self.sandbox('withdrawn', fails='they stay on the list')
        self.assertEqual(self.sandbox('withdrawn', types='yes\n'), 'Noted\n')
        self.assertEqual(self.host('sandbox-claude.json')['withdraw'], [])

    def test_a_token_is_noted_before_it_exists_and_one_in_use_is_never_named_to_withdraw(self):
        folder = self.home('one', '.config/software-factory')
        folder.parent.mkdir()
        for kept in (0, 1):  # Without a token yet, and with one.
            with self.subTest(kept):
                (self.root / 'state/software-factory').mkdir(parents=True, exist_ok=True)
                (self.root / 'state/software-factory/cancel').touch()
                self.sandbox('login', 'one', 'claude', fails='no token')  # Perhaps it was approved: only its owner can tell.
                record = self.host('sandbox-claude.json')
                self.assertEqual((len(record['held']), record['unfinished'], len(record['withdraw'])), (kept, {}, 1))
                (self.root / 'state/software-factory/cancel').unlink()
                # Cut between the factory and the record: either may be the one in use.
                if kept:
                    folder.rename(folder.with_name('moved'))
                folder.write_text('in the way')
                self.sandbox('login', 'one', 'claude', fails='docker exec failed')
                record = self.host('sandbox-claude.json')
                self.assertEqual((len(record['held']), len(record['unfinished'][ONE]), len(record['withdraw'])), (kept, 1, 1))
                self.assertIn('has not finished. If it was cut, repeat', self.sandbox('list'))
                folder.unlink()
                self.assertNotIn('not finished', self.sandbox('login', 'one', 'claude'))
                record = self.host('sandbox-claude.json')
                self.assertEqual((len(record['held']), record['unfinished'], len(record['withdraw'])), (1, {}, 2 + kept))
                self.sandbox('withdrawn', types='yes\n')

    def test_one_approval_at_a_time(self):
        lock = self.root / 'state/software-factory/sandbox-claude.lock'
        lock.parent.mkdir(parents=True)
        with lock.open('w') as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            for args in (('login', 'one', 'claude'), ('delete', 'one')):
                self.sandbox(*args, types='one\n', fails='under way in another terminal')
        self.assertEqual(self.token_of_a_deleted_factory(), 'one is another factory now; repeat this\n')
        self.assertFalse((lock.with_name('sandbox-claude.json')).exists())

    def token_of_a_deleted_factory(self):
        """What a login says that had found the factory before somebody deleted it and made another of its name."""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from sandboxlib import host, logins\n"
                "try: logins._claude('one', 'one', sys.argv[2])\nexcept host.Refused as reason: print(reason)")
        return subprocess.run([sys.executable, '-c', code, self.root / 'src/sandbox', TWO], capture_output=True, text=True,
                              env={**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'),
                                   'PATH': f'{self.root}:{os.environ["PATH"]}'}).stdout

    def test_a_unit_of_somebody_else_is_neither_used_nor_stopped(self):
        for whose in ('mine', 'factory-sandbox of /another/state: 0123456789abcdef'):
            theirs = {f'software-factory-{name}.service': [f'--description={whose}'] for name in ('broker', 'gateway')}
            (self.root / 'units.json').write_text(json.dumps(theirs))
            self.sandbox('login', 'one', 'omp', fails='software-factory-broker already runs something of somebody else')
            self.call('forget', 'one', ONE)
            self.assertEqual(json.loads((self.root / 'units.json').read_text()), theirs)

    def test_a_unit_of_an_earlier_version_is_replaced(self):
        self.sandbox('login', 'one', 'omp')
        units = json.loads((self.root / 'units.json').read_text())
        name = 'software-factory-gateway.service'
        old = [part[:-16] + '0' * 16 if part.startswith('--description=') else part for part in units[name]]
        (self.root / 'units.json').write_text(json.dumps({**units, name: old}))
        self.assertEqual(self.call('resume', 'one'), '')
        self.assertEqual(json.loads((self.root / 'units.json').read_text()), units)

    def test_a_factory_can_be_deleted_without_systemd(self):
        self.sandbox('login', 'one', 'omp')
        (self.root / 'systemd-fails').touch()
        self.assertIn('may still run', self.call('forget', 'one', ONE))
        self.assertEqual(self.clients(), {})

    def call(self, what, *given):
        """What `start` and `delete` ask of the logins, and what they print about it."""
        code = ('import sys; sys.path.insert(0, sys.argv[1]); from sandboxlib import host, logins\n'
                'try: getattr(logins, sys.argv[2])(*sys.argv[3:])\nexcept host.Refused as reason: print(reason, file=sys.stderr)')
        done = subprocess.run([sys.executable, '-c', code, self.root / 'src/sandbox', what, *given], capture_output=True, text=True,
                              env={**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'), 'PATH': f'{self.root}:{os.environ["PATH"]}'})
        self.assertNotIn('Traceback', done.stderr)
        return done.stderr

    def test_what_is_left_of_a_deleted_factory_is_its_claude_token_to_withdraw(self):
        for name in ('one', 'two'):
            for only in ('omp', 'claude'):
                self.sandbox('login', name, only)
        for name, factory, units in (('one', ONE, ['broker', 'forward-two', 'gateway']), ('two', TWO, [])):
            self.call('forget', name, factory)
            self.assertNotIn(factory, self.clients())
            self.assertEqual(sorted(json.loads((self.root / 'units.json').read_text())),
                             [f'software-factory-{unit}.service' for unit in units])
        record = self.host('sandbox-claude.json')
        self.assertEqual((record['held'], [given.split(',')[0] for given in record['withdraw']]), ({}, ['one', 'two']))


if __name__ == '__main__':
    unittest.main()
