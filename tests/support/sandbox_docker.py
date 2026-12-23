"""A Docker whose running factories have their files in a folder here, so that what `docker exec` gets runs for real."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support import ROOT

PROGRAM = ROOT / 'src/sandbox/factory-sandbox'
DOCKER = f'''#!{sys.executable}
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parents[1]
state = json.loads((here / 'docker.json').read_text())
args = sys.argv[1:]
with (here / 'calls').open('a') as calls:
    calls.write(json.dumps(args) + chr(10))
def described(name):
    if name not in state['factories']:
        sys.exit('No such container')
    one = state['factories'][name]
    return dict(Id=name, Name='/' + name, Config=dict(Env=['FACTORY_ID=0000000a-0000-4000-8000-00000000000a'], Image=one.get('image', 'i')),
                State=dict(Running=one.get('running', True), Status='running' if one.get('running', True) else 'exited'),
                HostConfig=dict(PortBindings={{'22/tcp': [dict(HostPort='14200')]}}), NetworkSettings=dict(Networks={{name: {{}}}}))
if args[0] == 'ps':
    print('\\n'.join(state['factories']))
elif args[:2] == ['container', 'inspect']:
    print(json.dumps([described(args[2])]))
elif args[:2] == ['network', 'inspect']:
    print(json.dumps([dict(Labels={{'software-factory.factory': '0000000a-0000-4000-8000-00000000000a'}})]))
elif args[0] == 'exec':
    name = next(i for i, part in enumerate(args) if part in state['factories'])
    inside = here / 'factories' / args[name]
    command = [part.replace('/factory/', str(inside) + '/') for part in args[name + 1:]]
    environment = dict(os.environ, HOME=str(inside / 'home'), FACTORY_NAME=args[name], PATH=str(here / 'inside') + ':' + os.environ['PATH'])
    done = subprocess.run(command, env=environment, cwd=inside)
    sys.exit(done.returncode)
'''
# The Herdr of each factory: its agents, and what the screen of a pane shows.
HERDR = f'''#!{sys.executable}
import json, os, pathlib, sys
state = json.loads((pathlib.Path(__file__).parents[1] / 'docker.json').read_text())['factories'][os.environ['FACTORY_NAME']]
if sys.argv[1:3] == ['agent', 'list'] and state.get('agents') is not None:
    print(json.dumps(dict(result=dict(agents=state['agents']))))
elif sys.argv[1:3] == ['agent', 'read'] and sys.argv[3] in state.get('screens', {{}}):
    print(state['screens'][sys.argv[3]])
else:
    sys.exit('no answer')
'''


def copy_run_reader(root):
    """The one module of factorylib that factory-sandbox reads, for a fixture that copies the program to root."""
    target = root / 'src/bin/factorylib/delivery/ticket/runs.py'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / target.relative_to(root), target)


class SandboxFixture(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='sandbox-')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        for name, body in (('bin/docker', DOCKER), ('inside/herdr', HERDR), ('inside/pgrep', '#!/bin/sh\nexit 0\n')):
            self.script(name, body)
        self.environment = {**os.environ, 'XDG_STATE_HOME': str(self.base / 'state'), 'PATH': f'{self.base}/bin:{os.environ["PATH"]}'}
        self.factories()

    def script(self, name, body):
        path = self.base / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)

    def factories(self, **factories):
        (self.base / 'docker.json').write_text(json.dumps(dict(factories=factories)))
        for name in factories:
            for folder in ('home', 'work'):
                self.inside(name, folder).mkdir(parents=True, exist_ok=True)

    def inside(self, name, path):
        return self.base / 'factories' / name / path

    def sandbox(self, *args, fails=None):
        done = subprocess.run([PROGRAM, *map(str, args)], capture_output=True, text=True, timeout=60, env=self.environment,
                              umask=0o022)  # That of `docker exec`, whatever this machine's is.
        self.assertEqual(done.returncode != 0, bool(fails), done.stdout + done.stderr)
        self.assertNotIn('Traceback', done.stderr)
        if fails:
            self.assertIn(fails, done.stderr)
        return done.stderr if fails else done.stdout

    def empty(self, name):
        shutil.rmtree(self.inside(name, 'work'))
        self.inside(name, 'work').mkdir()
