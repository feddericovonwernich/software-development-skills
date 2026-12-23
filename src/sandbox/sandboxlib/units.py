"""Programs that stay running on the host, as transient units of the operator's systemd. Nothing is installed: they are gone
after a reboot, and `factory-sandbox start` runs them again."""
import hashlib
import os
import shutil
import subprocess

from .host import Refused, run

OURS = 'factory-sandbox '  # Begins the description of each unit; the digest of what it runs follows.


def _is(unit, name):
    return run('systemctl', '--user', 'show', f'--property={name}', '--value', f'{unit}.service').strip()


def keep(unit, command, **environment):
    """Run a command until `end`, again whenever it ends, unless it runs already."""
    description = OURS + hashlib.sha256(repr((command, environment)).encode()).hexdigest()[:16]
    if _is(unit, 'ActiveState') not in ('inactive', 'failed'):
        if _is(unit, 'Description') != description:
            raise Refused(f'{unit} already runs something else, perhaps of another version of factory-sandbox. If you can do '
                          f'without it, use `systemctl --user stop {unit}` and repeat this')
        return
    program = shutil.which(command[0])
    if not program:
        raise Refused(f'{command[0]} is not installed on this machine')
    subprocess.run(['systemctl', '--user', 'reset-failed', f'{unit}.service'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # OMP's broker may need 125 seconds to save a login that it is renewing, which is lost if it is killed.
    settings = ('Type=exec', 'Restart=always', 'RestartSec=5', 'StartLimitIntervalSec=0', 'TimeoutStopSec=130', 'UMask=0077',
                'NoNewPrivileges=true')
    run('systemd-run', '--user', '--quiet', '--collect', f'--unit={unit}', f'--description={description}',
        *(f'--property={one}' for one in settings),
        *(f'--setenv={name}={value}' for name, value in {'PATH': os.environ['PATH'], **environment}.items()),
        program, *command[1:])


def end(unit):
    if _is(unit, 'ActiveState') != 'inactive' and _is(unit, 'Description').startswith(OURS):
        run('systemctl', '--user', 'stop', f'{unit}.service')
