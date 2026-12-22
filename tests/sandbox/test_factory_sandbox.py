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

FACTORY = '0000000a-0000-4000-8000-00000000000a'
PUBLIC = 'pk-lf-' + 'a' * 64
# Docker with one container, whose files live in `volume`. `exec` runs the script there.
DOCKER = f'''#!{sys.executable}
import json, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
state = json.loads((here / 'state.json').read_text())
args = sys.argv[1:]
if args[:2] == ['container', 'inspect']:
    print(json.dumps([dict(Config=dict(Env=state['env']), State=dict(Running=state['running']),
                           NetworkSettings=dict(Networks={{name: {{}} for name in state['networks']}}))]))
elif args[:2] == ['network', 'inspect']:
    print(json.dumps([dict(Labels=state['networks'][args[2]])]))
elif args[0] == 'exec':
    script = args[-1].replace('/factory/', str(here / 'volume') + '/')
    sys.exit(subprocess.run(['sh', '-c', script]).returncode)
'''
LANGFUSE = f'''#!{sys.executable}
import json, pathlib, sys
here = pathlib.Path(__file__).parents[2]
with (here / 'langfuse.log').open('a') as log:
    log.write(json.dumps(sys.argv[1:]) + '\\n')
state = json.loads((here / 'state.json').read_text())
if sys.argv[1:2] == ['project-of']:
    print(state['projects'].get(sys.argv[2], ''))
elif sys.argv[1:2] == ['issue']:
    if state.get('broken'):
        sys.exit(1)
    print('new credentials')
'''


def credentials(public):
    return f'export H=Authorization=Basic%20{base64.b64encode((public + ":secret").encode()).decode()},x-langfuse-ingestion-version=4\n'


class FactorySandboxTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name, body in (('docker', DOCKER), ('src/bin/software-factory-langfuse', LANGFUSE)):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            path.chmod(0o755)
        (self.root / 'src/sandbox').mkdir()
        shutil.copy(ROOT / 'src/sandbox/factory-sandbox', self.root / 'src/sandbox')
        self.file = self.root / 'volume/home/.local/state/software-factory/telemetry.env'

    def telemetry(self, *options, fails=None, held=None, **changes):
        if held is not None:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(held)
        state = dict(env=['PATH=/bin', f'FACTORY_ID={FACTORY}'], running=True, projects={},
                     networks={'own': {'software-factory.factory': FACTORY}})
        (self.root / 'state.json').write_text(json.dumps({**state, **changes}))
        (self.root / 'langfuse.log').write_text('')
        done = subprocess.run([self.root / 'src/sandbox/factory-sandbox', 'telemetry', 'box', *options], capture_output=True,
                              text=True, timeout=30, env={**os.environ, 'PATH': f'{self.root}:{os.environ["PATH"]}'})
        self.assertEqual(done.returncode != 0, bool(fails), done.stderr)
        if fails:
            self.assertIn(fails, done.stderr)
        self.assertNotIn('credentials\n', done.stdout)
        return [json.loads(line) for line in (self.root / 'langfuse.log').read_text().splitlines()]

    def test_a_new_factory_gets_keys_of_its_own_project_in_a_private_file(self):
        self.assertEqual(self.telemetry(), [[], ['issue', f'factory-{FACTORY}', 'box']])
        self.assertEqual((self.file.read_text(), self.file.stat().st_mode & 0o777), ('new credentials\n', 0o600))
        self.assertEqual(self.file.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual([path.name for path in self.file.parent.iterdir()], ['telemetry.env'])

    def test_a_factory_with_its_own_keys_keeps_them_and_langfuse_joins_its_network_again(self):
        held = credentials(PUBLIC)
        self.assertEqual(self.telemetry(held=held, projects={PUBLIC: f'factory-{FACTORY}'}), [[], ['project-of', PUBLIC]])
        self.assertEqual(self.file.read_text(), held)

    def test_credentials_of_another_project_are_replaced_only_when_asked(self):
        # A copied volume holds the original's keys, and an older factory those of a Langfuse of its own.
        for held, projects in ((credentials(PUBLIC), {PUBLIC: 'factory-original'}), (credentials(PUBLIC), {}),
                               (credentials('pk-other'), {}), ('unreadable\n', {})):
            with self.subTest(held=held, projects=projects):
                self.telemetry(held=held, projects=projects, fails='--replace')
                self.assertEqual(self.file.read_text(), held)
                self.telemetry('--replace', held=held, projects=projects)
                self.assertEqual(self.file.read_text(), 'new credentials\n')

    def test_nothing_is_written_when_langfuse_issues_no_keys(self):
        held = credentials(PUBLIC)
        self.telemetry('--replace', held=held, broken=True, fails='software-factory-langfuse issue failed')
        self.assertEqual(self.file.read_text(), held)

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
