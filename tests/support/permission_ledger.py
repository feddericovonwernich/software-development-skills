"""The ledger an owner's approved form leaves, for cases about something other than the approval itself (ADR-045)."""
import json
from pathlib import Path
import subprocess


def record_grant(root, run, tickets, *names, checks=(), slug='demo'):
    """Append one ticket grant to the project's private ledger, as `permission apply` publishes it."""
    common = subprocess.run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=root, check=True,
                            capture_output=True, text=True).stdout.strip()
    folder = Path(common)
    for part in ('software-factory', 'v1', 'permissions', slug):
        folder /= part
        folder.mkdir(mode=0o700, exist_ok=True)
    sequence = len(list(folder.glob('event-*.json'))) + 1
    event = dict(schema=1, sequence=sequence, kind='grant', tickets=list(tickets), run=run, permissions=list(names),
                 checks=sorted(checks), request=f'{sequence:064}', approval=dict(session='owner', call='1', result='1'),
                 before=None, record=None)
    path = folder / f'event-{sequence:06}.json'
    path.write_text(json.dumps(event))
    path.chmod(0o400)
