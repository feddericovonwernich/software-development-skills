"""The ledger an owner's approved form leaves, for cases about something other than the approval itself (ADR-045)."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.planning import intake_text, source_intake_id


def record_grant(root, run, tickets, *names, checks=(), slug='demo'):
    """Append one ticket grant to the project's private ledger, as `permission apply` publishes it."""
    folder = _folder(root, 'permissions', slug)
    sequence = len(list(folder.glob('event-*.json'))) + 1
    intakes = {}
    if 'next-ticket' in names:
        intakes = {ticket: dict(id=source_intake(Path(root), slug, ticket)['id'], title='') for ticket in tickets}
        record_confirmation(root, tickets, slug)
    event = dict(schema=1, intakes=intakes, sequence=sequence, kind='grant', tickets=list(tickets), run=run, permissions=list(names),
                 checks=sorted(checks), request=f'{sequence:064}', approval=dict(session='owner', call='1', result='1'),
                 before=None, record=None)
    path = folder / f'event-{sequence:06}.json'
    path.write_text(json.dumps(event))
    path.chmod(0o400)


def record_confirmation(root, tickets, slug='demo'):
    """Append the owner's confirmation of the intakes these tickets come from, as `intake confirm-apply` publishes it."""
    folder = _folder(root, 'intakes', slug)
    sequence = len(list(folder.glob('event-*.json'))) + 1
    rows = {intake['id']: intake for intake in (source_intake(Path(root), slug, ticket) for ticket in tickets)}
    raw = json.dumps(dict(slug=slug, run='run-1', ledger=sequence - 1, intakes=list(rows.values()), harness='omp', session='owner', offset=0,
                          nonce=str(sequence), pages=1)).encode()
    requests = folder / 'requests'
    requests.mkdir(mode=0o700, exist_ok=True)
    request = requests / f'{hashlib.sha256(raw).hexdigest()}.json'
    request.write_bytes(raw)
    request.chmod(0o400)
    event = dict(schema=1, sequence=sequence, kind='confirmation', request=request.stem, run='run-1',
                 approvals=[dict(session='owner', call='1', result='1')], intakes=list(rows.values()))
    path = folder / f'event-{sequence:06}.json'
    path.write_text(json.dumps(event))
    path.chmod(0o400)


def _folder(root, kind, slug):
    common = subprocess.run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=root, check=True,
                            capture_output=True, text=True).stdout.strip()
    folder = Path(common)
    for part in ('software-factory', 'v1', kind, slug):
        folder /= part
        folder.mkdir(mode=0o700, exist_ok=True)
    return folder


def source_intake(root, slug, ticket):
    """The ID, title and confirmable text of the intake the ticket starts from."""
    vault = root / 'obsidian-vault'
    note, = (vault / 'tickets-system' / slug / 'tickets').glob(f'{ticket}*.md')
    link = re.search(r'(?m)^Source intake: \[\[([^\]]+)\]\]', note.read_text())[1]
    raw = (vault / f'{link}.md').read_bytes()
    return dict(id=source_intake_id(raw.decode(), Path(link).stem), title='', text=intake_text(raw))
