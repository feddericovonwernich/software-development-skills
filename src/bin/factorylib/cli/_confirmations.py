"""Whether the owner confirmed an intake as it reads now: the ledger behind every such answer (ADR-046)."""
import hashlib
from pathlib import Path

from . import _durable, _ledger
from ..core import Failure, component
from ..planning import (
    answered, confirmation_answer, field, intake_text, link_target, parse_confirmation_event, parse_confirmation_request, read_note, replay_owner, source_intake_id, text_digest,
)
from .project import project_dir


def events(root, slug):
    """Every confirmation and withdrawal of the project's intakes, in order, each confirmation with the request the owner answered."""
    damaged = Failure('invalid_confirmations', 'The ledger of confirmed intakes is damaged; none counts as confirmed until it is reconciled')
    folder = _ledger.folder(root, 'intakes', slug)
    found = _ledger.events(folder, parse_confirmation_event, damaged)
    for event in found:
        if event['kind'] == 'confirmation' and not answered(event, requested(folder, event['request']), slug):
            raise damaged
    return found


def requested(folder, key):
    """The request with this key, whose bytes the key names; None when there is none or it changed."""
    path = folder / 'requests' / f'{component(key)}.json' if folder else None
    if path is None or not path.is_file():
        return None
    raw = _durable._read(path, private=True)
    return parse_confirmation_request(raw) if hashlib.sha256(raw).hexdigest() == key else None


def seen(path, raw):
    """What these bytes of an intake's note say: its ID and title, the text its owner confirms, who replays its demo, and their digest."""
    _, body = read_note(path, raw=raw)
    text = intake_text(raw)
    return dict(path=path, id=source_intake_id(body, Path(path).stem), title=field(body, 'Title'), text=text, replay_owner=replay_owner(body),
                text_sha256=text_digest(text), sha256=hashlib.sha256(raw).hexdigest())


def source(root, slug, ticket):
    """The ticket's source intake as this planning checkout has it."""
    from .intake import linked, resolve
    folder = project_dir(root, slug)
    path = linked(folder, resolve(folder, ticket, 'Ticket ID')[2], 'Source intake', '')
    return seen(path, path.read_bytes())


def answer(root, slug, intake):
    """The one answer about a text: `intake` has its `id` and `text`."""
    return confirmation_answer(events(root, slug), slug, intake['id'], intake['text'])


def require(found):
    """Refuse a text the owner has not confirmed, saying who can and how."""
    if found['answer'] != 'confirmed':
        raise Failure('confirmation_required', f"{found['reason']}. {found['next']}", {'intake': found})
    return found
