"""How the verifier itself judges the answers of an owner's delegate, without the factory's own decision (ADR-053).

Each one names a delegation in the project's ledger, given to that person, that lists the kind of the answer. Whether it was still
in force at that moment cannot be read back: an answer has no time of its own.
"""
import json
from pathlib import Path
import subprocess

from verification.delivery import note
from verification.reviews import CHECKER

MOST_ROUNDS = 5


def _ledger(planning, kind, slug):
    common = subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=planning, text=True, timeout=10)
    folder = Path(common.strip()) / 'software-factory/v1' / kind / slug
    return [json.loads(path.read_bytes()) for path in sorted(folder.glob('event-*.json'))]


def _risky(brief):
    """The items about private data, security or lost data, as (the ruling that holds them, their id)."""
    return {(row['outcome_sha256'], item['id']) for path in brief['rounds'] for row in note(path)['assignments']
            if row['role'] == CHECKER and row.get('outcome_sha256') for item in note(row['outcome'])['items'] if item['data_risk']}


def _answer_kinds(event, risky):
    if event['kind'] == 'rounds':
        return ['review-rounds'] if event['rounds'] <= MOST_ROUNDS else None
    if event['kind'] in ('item', 'leftover'):
        return ['data-risk'] if (event['ruling'], event['item']) in risky else ['items' if event['kind'] == 'item' else 'leftovers']
    return None


def _permission_kinds(event):
    return ['ticket-permissions', *(['items'] if 'decide' in event['permissions'] else [])] if event['tickets'] else None


def _given(brief, root, planning, slug):
    """Every recorded answer as (what it is, its approval, the kinds it needs or None where only the owner can give it, whether it
    names the delegate)."""
    risky = _risky(brief)
    for path in sorted((Path(root) / 'owner-answers').glob('event-*.json')):
        event = json.loads(path.read_bytes())
        # An answer by a decision of the factory rests on a delegate's permission, and keeps only which delegation that was.
        yield f"answer {event['sequence']}", event.get('approval'), _answer_kinds(event, risky), 'decision' not in event
    for path in sorted((Path(root) / 'retries').glob('*/record-*.md')):
        event = note(path)
        if event.get('disposition') == 'reset':
            yield f'reset {path.parent.name}', event['approval'], ['budgets'], True
    for event in _ledger(planning, 'permissions', slug):
        if event['kind'] == 'grant':
            yield f"permission {event['sequence']}", event['approval'], _permission_kinds(event), True
    for event in _ledger(planning, 'intakes', slug):
        for approval in event.get('approvals', ()):
            yield f"intake confirmation {event['sequence']}", approval, ['intakes'], True


def delegated(brief, root):
    """The answers that a delegate gave, each refused unless the owner's delegation covers it."""
    ticket = Path(brief['planning']['path'])
    slug, planning = ticket.parent.parent.name, ticket.parent
    named = {event['sequence']: event for event in _ledger(planning, 'delegations', slug) if event['kind'] == 'delegation'}
    found = []
    for what, approval, kinds, named_here in _given(brief, root, planning, slug):
        by = (approval or {}).get('delegate')
        if by is None:
            continue
        owner = named.get(by['delegation'])
        if kinds is None or owner is None or by.get('name') != (owner['name'] if named_here else None) or not set(kinds) <= set(owner['answers']):
            raise ValueError(f"{what}: no delegation of the owner covers it")
        found.append(what)
    return found
