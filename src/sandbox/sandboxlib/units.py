"""Programs that stay running on the host, as transient units of the operator's systemd. Nothing is installed: they are gone
after a reboot, and `factory-sandbox start` runs them again."""
import os
import shutil
import subprocess

from .host import Refused, run


def _state(unit):
    return run('systemctl', '--user', 'show', '--property=ActiveState', '--value', f'{unit}.service').strip()


def keep(unit, command, **environment):
    """Run a command until `end`, again whenever it ends, unless it runs already."""
    if _state(unit) in ('active', 'activating', 'reloading'):
        return
    program = shutil.which(command[0])
    if not program:
        raise Refused(f'{command[0]} is not installed on this machine')
    subprocess.run(['systemctl', '--user', 'reset-failed', f'{unit}.service'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    settings = ('Type=exec', 'Restart=always', 'RestartSec=5', 'StartLimitIntervalSec=0', 'UMask=0077', 'NoNewPrivileges=true')
    run('systemd-run', '--user', '--quiet', '--collect', f'--unit={unit}', *(f'--property={one}' for one in settings),
        *(f'--setenv={name}={value}' for name, value in {'PATH': os.environ['PATH'], **environment}.items()),
        program, *command[1:])


def end(unit):
    if _state(unit) != 'inactive':
        run('systemctl', '--user', 'stop', f'{unit}.service')
