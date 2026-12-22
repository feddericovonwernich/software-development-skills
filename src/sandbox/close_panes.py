"""Close the panes Herdr restored from an earlier start of this factory's container (ADR-042).

Their processes ended with that start, but Herdr still reports their sessions, so `locate` cannot answer that a lane
is `missing`. The container's start runs this once, before anyone can connect. A copy of a factory never runs it:
its original may still be working. Plain shells stay, and which panes those are is the factory's own answer.
"""
import subprocess
import sys
import time

from factorylib import runtime

SETTLE_SECONDS = 5


def restored():
    """The panes that are not plain shells. A shell that is still starting gets a moment to show itself."""
    deadline = time.monotonic() + SETTLE_SECONDS
    while True:
        view = runtime.snapshot()
        if view is not None:
            panes, agents = view
            left = [pane for pane, row in panes.items() if pane in agents or not runtime.shell_only(pane, row)]
            if all(pane in agents or panes[pane].get('agent') or panes[pane].get('agent_session') for pane in left):
                return left
        if time.monotonic() >= deadline:
            if view is None:
                raise SystemExit('close-panes: Herdr did not list its panes')
            return left
        time.sleep(0.2)


def close():
    """Close every restored pane. Herdr refuses a project's last pane while its worktrees are open, so those go first."""
    left = restored()
    while left:
        refused = {}
        for pane in left:
            done = subprocess.run(['herdr', 'pane', 'close', pane], capture_output=True, text=True, timeout=10)
            if done.returncode:
                refused[pane] = (done.stderr or done.stdout).strip()
            else:
                print(f'close-panes: closed {pane}', flush=True)
        if len(refused) == len(left):
            raise SystemExit('close-panes: ' + '; '.join(f'{pane}: {reason}' for pane, reason in refused.items()))
        left = restored()


if __name__ == '__main__':
    sys.exit(close())
