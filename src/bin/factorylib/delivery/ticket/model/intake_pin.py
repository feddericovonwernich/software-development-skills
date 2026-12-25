"""The confirmed intake text a factory delivery is built from, which its brief names once and for all (ADR-046)."""
import re

from ....core import Failure

PENDING, PINNED = 'pending', 'pinned'


def pending_intake(identifier):
    return dict(id=identifier, state=PENDING)


def pinned_intake(identifier, digest, *, by_delegate=False):
    """The pin of a text, which the delivery keeps in a file named by its digest. by_delegate: the owner's delegate confirmed it, so a
    new account, key or live service that it names still needs the owner."""
    return dict(id=identifier, state=PINNED, sha256=digest, text=f'intake-{digest}.md', **(dict(delegate=True) if by_delegate else {}))


def brief_intake(brief):
    """What a brief says of its intake: pending, pinned, or None for a delivery from before, or a standalone one."""
    if 'intake' not in brief:
        return None
    found = brief['intake']
    if isinstance(found, dict) and isinstance(found.get('id'), str) and found['id']:
        digest = found.get('sha256')
        if found == pending_intake(found['id']) or (
                isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest)
                and found == pinned_intake(found['id'], digest, by_delegate=found.get('delegate') is True)):
            return found
    raise Failure('invalid_brief', 'The brief names no valid intake')


def awaits_intake(brief):
    """Whether the delivery still waits for its confirmed intake, so that nothing rests on its planning requirements yet."""
    return (brief_intake(brief) or {}).get('state') == PENDING


def require_pinned_intake(brief, what):
    """Refuse any work of a delivery whose owner has not confirmed the text it is to be built from."""
    found = brief_intake(brief)
    if awaits_intake(brief):
        raise Failure('intake_pending', f"The owner has not confirmed the intake {found['id']} yet, so this delivery cannot {what}. Ask the "
                                        'coordinator with `question create`, and pin the text with `factory run pin-intake RECORD` once '
                                        'they confirmed it', {'intake': found})
    return found


def require_pinnable(found, brief):
    """The intake a brief waits for, or None when it is pinned already."""
    if found is None:
        raise Failure('intake_unpinned', 'This delivery started before intakes were pinned, or is a standalone one; it needs no pin')
    if found['state'] == PINNED:
        return None
    if brief.get('rounds'):
        raise Failure('invalid_brief', 'A delivery with rounds waits for its intake')
    return found['id']
