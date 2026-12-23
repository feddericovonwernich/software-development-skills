"""Connecting a factory in a container to the host's Langfuse (src/sandbox/factory-sandbox, ADR-042)."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support import ROOT
from support.sandbox_docker import copy_run_reader

FACTORY = '0000000a-0000-4000-8000-00000000000a'
# Docker with one container, whose files live in `volume`. `exec` runs the script there, and only by the container's id:
# another container may have taken its name.
DOCKER = f'''#!{sys.executable}
import json, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
state = json.loads((here / 'state.json').read_text())
args = sys.argv[1:]
if args[:2] == ['container', 'inspect']:
    print(json.dumps([dict(Id='the-id', Config=dict(Env=state['env']), State=dict(Running=state['running']),
                           NetworkSettings=dict(Networks={{name: {{}} for name in state['networks']}}))]))
elif args[:2] == ['network', 'inspect']:
    print(json.dumps([dict(Labels=state['networks'][args[2]])]))
elif args[0] == 'exec':
    if args[4] != 'the-id':
        sys.exit('no such container')
    script = args[-1].replace('/factory/', str(here / 'volume') + '/')
    sys.exit(subprocess.run(['sh', '-c', script]).returncode)
'''
# Langfuse as the factory sees it: the project of the keys in the header it is given.
CURL = f'''#!{sys.executable}
import base64, json, pathlib, re, sys
state = json.loads(pathlib.Path(__file__).with_name('state.json').read_text())
if '--noproxy * ' not in ' '.join(sys.argv):
    sys.exit('a proxy could receive the credentials')
try:
    keys = base64.b64decode(re.search('Basic ([^"]*)|$', sys.stdin.read())[1] or '').decode()
except ValueError:
    keys = None
project = state['projects'].get(keys)
if state.get('unreachable'):
    print('\\n000', end='')
    sys.exit(7)
print(json.dumps(dict(data=[dict(id=project)] if project else [])))
print(200 if project else 401, end='')
'''
LANGFUSE = f'''#!{sys.executable}
import json, pathlib, sys
here = pathlib.Path(__file__).parents[2]
with (here / 'langfuse.log').open('a') as log:
    log.write(json.dumps(sys.argv[1:]) + '\\n')
state = json.loads((here / 'state.json').read_text())
if sys.argv[1:2] == ['issue']:
    if state.get('broken'):
        sys.exit(1)
    print(state['new'], end='')
'''


def credentials(keys):
    """What software-factory-langfuse issues; its own test checks that factory-sandbox takes that."""
    encoded = base64.b64encode(keys.encode()).decode()
    return ('export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://localhost:3037/api/public/otel/v1/traces\n'
            f'export OTEL_EXPORTER_OTLP_TRACES_HEADERS=Authorization=Basic%20{encoded},x-langfuse-ingestion-version=4\n'
            'export OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/protobuf\n'
            'export OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=full\n'
            'export OTEL_LOGS_EXPORTER=none\nexport OTEL_METRICS_EXPORTER=none\n')


NEW, HELD = credentials('pk-new:sk-new'), credentials('pk-held:sk-held')
OWN = f'factory-{FACTORY}'


class FactorySandboxTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name, body in (('docker', DOCKER), ('curl', CURL), ('src/bin/software-factory-langfuse', LANGFUSE)):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            path.chmod(0o755)
        (self.root / 'src/sandbox').mkdir()
        (self.root / 'state/software-factory').mkdir(parents=True)
        shutil.copy(ROOT / 'src/sandbox/factory-sandbox', self.root / 'src/sandbox')
        copy_run_reader(self.root)
        shutil.copytree(ROOT / 'src/sandbox/sandboxlib', self.root / 'src/sandbox/sandboxlib',
                        ignore=shutil.ignore_patterns('__pycache__'))
        host = self.root / 'src/sandbox/sandboxlib/host.py'
        host.write_text(host.read_text().replace('ATTEMPTS = 120', 'ATTEMPTS = 1'))
        self.file = self.root / 'volume/home/.local/state/software-factory/telemetry.env'

    def telemetry(self, *options, fails=None, held=None, mode=0o600, **changes):
        if held is not None:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_bytes(held.encode())
            self.file.chmod(mode)
        projects = {'pk-new:sk-new': OWN, **changes.pop('projects', {})}
        state = dict(env=['PATH=/bin', f'FACTORY_ID={FACTORY}'], running=True, projects=projects, new=NEW,
                     networks={'own': {'software-factory.factory': FACTORY}})
        (self.root / 'state.json').write_text(json.dumps({**state, **changes}))
        (self.root / 'langfuse.log').write_text('')
        done = subprocess.run([self.root / 'src/sandbox/factory-sandbox', 'telemetry', 'box', *options], capture_output=True,
                              text=True, timeout=30, env={**os.environ, 'XDG_STATE_HOME': str(self.root / 'state'),
                                                               'PATH': f'{self.root}:{os.environ["PATH"]}'})
        self.assertEqual(done.returncode != 0, bool(fails), done.stderr)
        if fails:
            self.assertIn(fails, done.stderr)
        self.assertNotIn('Basic', done.stdout + done.stderr)
        return [json.loads(line) for line in (self.root / 'langfuse.log').read_text().splitlines()]

    def test_a_new_factory_gets_keys_of_its_own_project_in_a_private_file(self):
        self.assertEqual(self.telemetry(), [[], ['issue', OWN, 'box']])
        self.assertEqual((self.file.read_text(), self.file.stat().st_mode & 0o777), (NEW, 0o600))
        self.assertEqual(self.file.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual([path.name for path in self.file.parent.iterdir()], ['telemetry.env'])

    def test_a_factory_with_its_own_keys_keeps_them_and_langfuse_joins_its_network_again(self):
        self.assertEqual(self.telemetry(held=HELD, projects={'pk-held:sk-held': OWN}), [[]])
        self.assertEqual(self.file.read_text(), HELD)

    def test_credentials_that_are_not_its_own_or_do_not_work_are_replaced_only_when_asked(self):
        # A copied volume holds the original's keys, and a damaged secret keeps the right public key.
        damaged = credentials('pk-held:sk-damaged')
        for held, projects in ((HELD, {'pk-held:sk-held': 'factory-original'}), (HELD, {}), (damaged, {'pk-held:sk-held': OWN}),
                               (HELD.replace('Basic%20', 'Basic%20AAA'), {}), ('unreadable\n', {}), ('', {}),
                               (HELD.replace('http/protobuf', 'grpc'), {'pk-held:sk-held': OWN}),
                               (HELD.replace('\n', '\r\n'), {'pk-held:sk-held': OWN}),
                               (HELD + damaged, {'pk-held:sk-held': OWN})):
            with self.subTest(held=held, projects=projects):
                self.telemetry(held=held, projects=projects, fails='--replace')
                self.assertEqual(self.file.read_bytes(), held.encode())
                self.telemetry('--replace', held=held, projects=projects)
                self.assertEqual(self.file.read_text(), NEW)

    def test_the_keys_never_follow_a_link_or_reuse_a_file(self):
        outside = self.root / 'outside'
        outside.write_text('')
        self.file.parent.mkdir(parents=True)
        self.file.symlink_to(outside)
        self.telemetry(fails='--replace')
        self.telemetry('--replace')
        self.assertEqual((outside.read_text(), self.file.is_symlink(), self.file.read_text()), ('', False, NEW))

    def test_a_file_that_others_can_read_is_replaced_only_when_asked(self):
        self.telemetry(held=HELD, projects={'pk-held:sk-held': OWN}, mode=0o644, fails='--replace')
        self.telemetry('--replace')
        self.assertEqual((self.file.read_text(), self.file.stat().st_mode & 0o777), (NEW, 0o600))

    def test_a_folder_that_is_a_link_is_refused_and_left_as_it_is(self):
        outside = self.root / 'outside'
        outside.mkdir(mode=0o755)
        self.file.parent.parent.mkdir(parents=True)
        self.file.parent.symlink_to(outside)
        self.assertEqual(self.telemetry('--replace', fails='and not a link'), [[]])
        self.assertEqual((list(outside.iterdir()), outside.stat().st_mode & 0o777), ([], 0o755))

    def test_no_keys_are_issued_that_the_factory_could_not_use(self):
        self.assertEqual(self.telemetry(unreachable=True, fails='nothing answers inside the container'), [[]])

    def test_nothing_is_written_when_langfuse_issues_no_keys(self):
        self.telemetry('--replace', held=HELD, broken=True, fails='software-factory-langfuse issue failed')
        self.assertEqual(self.file.read_text(), HELD)

    def test_new_keys_that_do_not_work_from_the_factory_do_not_replace_its_own(self):
        self.telemetry('--replace', held=HELD, projects={'pk-new:sk-new': None}, fails='does not accept the new credentials')
        self.assertEqual(self.file.read_text(), HELD)

    def test_only_a_running_factory_alone_in_its_labelled_network_is_connected(self):
        own = {'software-factory.factory': FACTORY}
        for changes, reason in ((dict(env=['PATH=/bin']), 'no FACTORY_ID'), (dict(env=['FACTORY_ID=a']), 'no FACTORY_ID'),
                                (dict(running=False), 'not running'), (dict(networks={'own': None}), 'one network'),
                                (dict(networks={'own': {'software-factory.factory': 'other'}}), 'one network'),
                                (dict(networks={'own': own, 'other': own}), 'one network')):
            with self.subTest(changes):
                self.assertEqual(self.telemetry(fails=reason, **changes), [])


if __name__ == '__main__':
    unittest.main()
