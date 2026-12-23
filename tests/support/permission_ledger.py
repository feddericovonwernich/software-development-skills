"""The ledger an owner's approved form leaves, for cases about something other than the approval itself (ADR-045)."""
import hashlib
import json
from pathlib import Path
import re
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
    intakes = {ticket: _source_intake(Path(root), slug, ticket) for ticket in tickets} if 'next-ticket' in names else {}
    event = dict(schema=1, intakes=intakes, sequence=sequence, kind='grant', tickets=list(tickets), run=run, permissions=list(names),
                 checks=sorted(checks), request=f'{sequence:064}', approval=dict(session='owner', call='1', result='1'),
                 before=None, record=None)
    path = folder / f'event-{sequence:06}.json'
    path.write_text(json.dumps(event))
    path.chmod(0o400)


def _source_intake(root, slug, ticket):
    """What the owner's form names of the intake the ticket starts from."""
    vault = root / 'obsidian-vault'
    note, = (vault / 'tickets-system' / slug / 'tickets').glob(f'{ticket}*.md')
    link = re.search(r'(?m)^Source intake: \[\[([^\]]+)\]\]', note.read_text())[1]
    return dict(id=Path(link).stem, title='', sha256=hashlib.sha256((vault / f'{link}.md').read_bytes()).hexdigest())
