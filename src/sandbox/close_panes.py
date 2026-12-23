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


def _herdr(*args):
    done = subprocess.run(['herdr', *args], capture_output=True, text=True, timeout=10)
    if done.returncode:
        raise SystemExit(f'close-panes: herdr {" ".join(args)}: {(done.stderr or done.stdout).strip() or "refused"}')


def close():
    """Close every restored pane, after giving each of their workspaces a new shell.

    That shell keeps the workspace open, so Herdr neither refuses the last pane of a project whose worktrees are open
    nor forgets the highest number it gave: after another start it numbers new panes from the highest still open, and
    one that took a recorded lane's id would keep that lane from ever reading as missing.
    """
    left = restored()
    for workspace in sorted({pane.partition(':')[0] for pane in left}):
        _herdr('tab', 'create', '--workspace', workspace, '--no-focus')
    for pane in left:
        _herdr('pane', 'close', pane)
        print(f'close-panes: closed {pane}', flush=True)
    # Only the panes it meant to close: a new shell does not read as plain while the user's startup files still run.
    if stuck := [pane for pane in restored() if pane in left]:
        raise SystemExit(f'close-panes: still open: {", ".join(stuck)}')


if __name__ == '__main__':
    sys.exit(close())
