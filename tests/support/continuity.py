"""Structured Herdr agents and the bindings that pin them to a run."""
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from support.handoff import digest


def bind(dispatch, pane, session):
    dispatch = Path(dispatch)
    claim = Path(str(dispatch) + '.launch.json')
    host = Path(str(dispatch) + '.launch.host.json')
    host.write_text(json.dumps(dict(pane=pane, workspace=pane.split(':')[0], id=session,
                                    claim_sha256=digest(claim), dispatch_sha256=digest(dispatch))))
    return claim, host


def agent(pane, session, writer, status, cwd):
    fingerprint = hashlib.sha256(json.dumps([writer, pane], separators=(',', ':')).encode()).hexdigest()[:12]
    return dict(pane_id=pane, workspace_id=pane.split(':')[0], name=f'{writer[:19]}-{fingerprint}',
                cwd=str(cwd), agent_status=status,
                agent_session=dict(source='herdr:omp', agent='omp', kind='id', value=session))


class StructuredHerdr:
    def install_snapshot(self):
        bin_dir = Path(self.enterContext(TemporaryDirectory(prefix='continuity-herdr-')))
        self.snapshot = bin_dir / 'snapshot.json'
        herdr = bin_dir / 'herdr'
        herdr.write_text(f'''#!{sys.executable}
import json, pathlib, sys
args = sys.argv[1:]
snapshot = json.loads(pathlib.Path(__file__).with_name('snapshot.json').read_text())
if args[:3] == ['pane', 'process-info', '--pane']:
    row, = (p for p in snapshot['panes'] if p['pane_id'] == args[3])
    print(json.dumps(dict(result=dict(process_info=row.get('process_info')))))
    sys.exit()
assert args in [['pane', 'list'], ['agent', 'list']], args
key = 'panes' if args[0] == 'pane' else 'agents'
print(json.dumps({{'result': {{key: snapshot[key]}}}}))
''')
        herdr.chmod(0o700)
        self.enterContext(patch.dict(os.environ, HERDR_ENV='1', PATH=f'{bin_dir}:{os.environ["PATH"]}'))

    def observe(self, *agents, extra_panes=()):
        self.snapshot.write_text(json.dumps(dict(agents=agents, panes=[*agents, *extra_panes])))
