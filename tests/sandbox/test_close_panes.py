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
elif (kind, action) == ('tab', 'create'):
    workspace = rest[rest.index('--workspace') + 1]
    number = 1 + max(int(k.split(':p')[1]) for k in panes if k.startswith(workspace + ':'))
    panes[f'{workspace}:p{number}'] = dict(shell=not any(v.get('slow_startup') for v in panes.values()))
    state.write_text(json.dumps(panes))
elif action == 'close':
    pane, = rest
    last = sum(k.split(':')[0] == pane.split(':')[0] for k in panes) == 1
    if panes[pane].get('stuck') or last and any(k.startswith(panes[pane].get('worktree', 'none')) for k in panes):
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

    def test_only_shells_stay_and_every_workspace_keeps_one_numbered_after_its_closed_panes(self):
        lane = dict(session={'source': 'herdr:omp'}, shell=True)
        # Herdr restores a Claude Code lane without its agent or session, as a plain shell: w2:p1 here.
        done, left = self.close(w1_p1=dict(lane, worktree='w2'), w2_p1=dict(shell=True), w2_p2=lane, w3_p1=dict(agent='claude'),
                                w4_p1=dict(shell=True))
        self.assertEqual((done.returncode, left), (0, ['w1:p2', 'w2:p1', 'w2:p3', 'w3:p2', 'w4:p1']), done.stderr)

    def test_a_pane_that_cannot_be_closed_fails_and_is_named(self):
        done, left = self.close(w1_p1=dict(session={'source': 'herdr:omp'}, stuck=True))
        self.assertIn('w1:p1', left)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('pane close w1:p1: refused', done.stderr)

    def test_a_new_shell_whose_startup_files_still_run_does_not_fail_the_start(self):
        done, left = self.close(w1_p1=dict(session={'source': 'herdr:omp'}), w2_p1=dict(shell=True, slow_startup=True))
        self.assertEqual((done.returncode, left), (0, ['w1:p2', 'w2:p1']), done.stderr)

    def test_nothing_restored_closes_nothing(self):
        done, left = self.close(w1_p1=dict(shell=True))
        self.assertEqual((done.returncode, left, done.stdout), (0, ['w1:p1'], ''))


if __name__ == '__main__':
    unittest.main()
