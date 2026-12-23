"""Reaching a factory over SSH: this machine's key, the host key that Docker shows, and nothing of the operator's settings."""
import os

from .host import Refused, alone, container_of, in_factory, port_of, run, state_folder

AUTHORIZE = '''set -e
umask 077
key=$(cat)
mkdir -p ~/.ssh
grep -qsxF -- "$key" ~/.ssh/authorized_keys || printf '\\n%s\\n' "$key" >> ~/.ssh/authorized_keys
'''


def ssh_key():
    """This machine's key for its factories. Nothing else accepts it."""
    key = state_folder() / 'sandbox-key'
    if not key.exists():
        with alone():
            if not key.exists():
                run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'software-factory', '-f', key)
    return key


def reach(name):
    """The SSH command to a running factory, up to its destination. Docker carries this machine's key in and the
    container's host key out."""
    found = container_of(name)
    if not found['State']['Running']:
        raise Refused(f'{name} is stopped; use `factory-sandbox start {name}`')
    key = ssh_key()
    known = key.with_name(f'sandbox-host-{name}')
    in_factory(found['Id'], AUTHORIZE, input=run('ssh-keygen', '-y', '-f', key))
    host_key = run('docker', 'exec', found['Id'], 'cat', '/factory/ssh/ssh_host_ed25519_key.pub').split()[:2]
    fresh = known.with_name(f'{known.name}.{os.getpid()}')
    fresh.write_text(f'{name} {" ".join(host_key)}\n')
    fresh.replace(known)
    options = [f'IdentityFile={key}', 'IdentitiesOnly=yes', f'UserKnownHostsFile={known}', f'HostKeyAlias={name}',
               'StrictHostKeyChecking=yes', 'ServerAliveInterval=15']
    # None of the operator's own SSH settings, such as a forwarded agent, applies to a factory.
    return ['ssh', '-F', '/dev/null', *(part for option in options for part in ('-o', option)), '-p', str(port_of(found))]
