"""When the last look at what the reviews left open is due, and which one counts now (ADR-052).

It rules on one subject: the product as closure compares it, and the open items with the rulings that left them. While both
are what it ruled on, it is each item's latest statement (open_items). Once either changed it counts for nothing.
"""
import hashlib
import json

from ....core import Failure
from ...assignment import STAYS
from .bindings import technical_digest


def _delivered(gate, inputs):
    """What closure compares of one decision: the bytes of its tests, its snapshot, or its commit."""
    if gate == 'tests':
        return technical_digest(inputs) or [item['sha256'] for item in inputs['artifact']]
    if 'snapshot' not in inputs:
        return inputs.get('revision')
    artifacts = {item['path']: item['sha256'] for item in inputs['artifact']}
    return {name: entry and [entry['mode'], artifacts[entry['artifact']]] for name, entry in inputs['snapshot'].items()}


def look_subject(decisions, items):
    """The digest of what a last look rules on. decisions: {(gate, scope): inputs} of the current approvals that closure
    binds; items: the open items as the gates left them, before any last look."""
    content = {f'{gate}/{scope}': _delivered(gate, inputs) for (gate, scope), inputs in decisions.items()
               if gate in ('code', 'final', 'documentation') or gate == 'tests' and scope != 'plan'}
    left = sorted([entry['item']['id'], entry['ruling']] for entry in items)
    return hashlib.sha256(json.dumps(dict(content=content, items=left), sort_keys=True).encode()).hexdigest()


def current_look(looks, subject):
    """The last accepted look that ruled on this subject, or None. looks: [{round, sha256, subject, items, issues}]."""
    return next((look for look in reversed(looks) if look['subject'] == subject), None)


def check_look_due(items, looks, subject):
    """Refuse a last look that has nothing to decide, or that was made."""
    held = [entry['item'] for entry in items if entry['item']['state'] not in STAYS]
    if held:
        names = ', '.join(f"{item['id']} [{item['state']}]" for item in held)
        raise Failure('look_not_due', f'{names}: only a ruling of its decision settles these, and the last look comes after it')
    if not items:
        raise Failure('look_not_due', 'The reviews left nothing open: the ticket closes without a last look')
    if current_look(looks, subject):
        raise Failure('look_not_due', 'The last look at this product and these items is accepted already')
