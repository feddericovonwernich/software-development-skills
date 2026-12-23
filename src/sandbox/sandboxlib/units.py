"""Programs that stay running on the host, as transient units of the operator's systemd. Nothing is installed: they are gone
after a reboot, and `factory-sandbox start` runs them again."""
import hashlib
import os
import shutil

from .host import Refused, run, state_folder


def _is(unit, name):
    return run('systemctl', '--user', 'show', f'--property={name}', '--value', f'{unit}.service').strip()


def _ours(command=''):
    """The description of a unit: whose factories it is for, and the digest of what it runs."""
    return f'factory-sandbox of {state_folder()}: {command and hashlib.sha256(command.encode()).hexdigest()[:16]}'


def keep(unit, command, **environment):
    """Run a command until `end`, again whenever it ends, unless it runs already."""
    description = _ours(repr((command, environment)))
    state = _is(unit, 'ActiveState')
    if state != 'inactive':
        runs = _is(unit, 'Description')
        if not runs.startswith(_ours()):
            raise Refused(f'{unit} already runs something of somebody else. If you can do without it, use '
                          f'`systemctl --user stop {unit}` and repeat this')
        if runs == description and state != 'failed':
            return
        run('systemctl', '--user', 'reset-failed' if state == 'failed' else 'stop', f'{unit}.service')
    program = shutil.which(command[0])
    if not program:
        raise Refused(f'{command[0]} is not installed on this machine')
    # OMP's broker may need 125 seconds to save a login that it is renewing, which is lost if it is killed.
    settings = ('Type=exec', 'Restart=always', 'RestartSec=5', 'StartLimitIntervalSec=0', 'TimeoutStopSec=130', 'UMask=0077',
                'NoNewPrivileges=true')
    run('systemd-run', '--user', '--quiet', '--collect', f'--unit={unit}', f'--description={description}',
        *(f'--property={one}' for one in settings),
        *(f'--setenv={name}={value}' for name, value in {'PATH': os.environ['PATH'], **environment}.items()),
        program, *command[1:])


def end(unit):
    if _is(unit, 'ActiveState') != 'inactive' and _is(unit, 'Description').startswith(_ours()):
        run('systemctl', '--user', 'stop', f'{unit}.service')
