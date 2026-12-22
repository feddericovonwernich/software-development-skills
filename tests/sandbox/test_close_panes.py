"""Closing what Herdr restored from an earlier start of a factory's container (src/sandbox/close_panes.py, ADR-042)."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support import ROOT

HERDR = '''#!/usr/bin/env python3
import json, pathlib, sys
state = pathlib.Path(__file__).with_name('state.json')
panes = json.loads(state.read_text())
kind, action, *rest = sys.argv[1:]
if action == 'list':
    rows = [dict(pane_id=k, workspace_id=k.split(':')[0], **({'agent_session': v['session']} if v.get('session') else {}))
            for k, v in panes.items()]
    print(json.dumps({'result': {kind + 's': rows if kind == 'pane' else [r for r in rows if panes[r['pane_id']].get('agent')]}}))
elif action == 'process-info':
    pane = rest[1]
    group = 7 if panes[pane].get('shell') else 8
    print(json.dumps({'result': {'process_info': dict(pane_id=pane, shell_pid=7, foreground_process_group_id=group,
                                                       foreground_processes=[dict(pid=group)])}}))
elif action == 'close':
    pane, = rest
    if panes[pane].get('stuck') or any(k in panes for k in panes[pane].get('after', [])):
        sys.exit('refused')
    del panes[pane]
    state.write_text(json.dumps(panes))
'''


class ClosePanesTest(unittest.TestCase):
    def close(self, **panes):
        with TemporaryDirectory() as folder:
            herdr, state = Path(folder) / 'herdr', Path(folder) / 'state.json'
            herdr.write_text(HERDR)
            herdr.chmod(0o755)
            state.write_text(json.dumps({key.replace('_', ':'): value for key, value in panes.items()}))
            done = subprocess.run([sys.executable, '-B', ROOT / 'src/sandbox/close_panes.py'], capture_output=True, text=True,
                                  timeout=60, env=dict(os.environ, HERDR_ENV='1', PYTHONPATH=str(ROOT / 'src/bin'),
                                                       PATH=f'{folder}:{os.environ["PATH"]}'))
            return done, sorted(json.loads(state.read_text()))

    def test_only_plain_shells_stay_and_worktrees_close_before_their_project(self):
        lane = dict(session={'source': 'herdr:omp'}, shell=True)
        done, left = self.close(w1_p1=dict(lane, after=['w2:p1', 'w2:p2']), w1_p2=dict(shell=True), w2_p1=lane,
                                w2_p2=dict(agent='claude'))
        self.assertEqual((done.returncode, left), (0, ['w1:p2']), done.stderr)

    def test_a_pane_that_cannot_be_closed_fails_and_is_named(self):
        done, left = self.close(w1_p1=dict(session={'source': 'herdr:omp'}, stuck=True), w1_p2=dict(agent='omp'))
        self.assertEqual(left, ['w1:p1'])
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('w1:p1: refused', done.stderr)

    def test_nothing_restored_closes_nothing(self):
        done, left = self.close(w1_p1=dict(shell=True))
        self.assertEqual((done.returncode, left, done.stdout), (0, ['w1:p1'], ''))


if __name__ == '__main__':
    unittest.main()
