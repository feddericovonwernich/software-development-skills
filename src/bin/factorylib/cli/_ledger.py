"""The owner's decisions of a project: append-only events in private folders of the clone, and the one lock they share."""
from contextlib import contextmanager
import json
import os
from pathlib import Path

from . import _durable
from ..core import Failure, component

WAIT = 20  # Seconds. Another command's push can hold the lock for long, and a launch waits a minute at most.


def folder(root, kind, slug, *, create=False):
    """A project's private folder for one kind of decision, shared by every worktree of the clone; None outside a Git checkout."""
    base = _durable.store(Path(root), create=create)
    if base is None:
        return None
    return _durable._private(_durable._private(base / kind, create) / component(slug), create)


def event_name(sequence):
    return f'event-{sequence:06}.json'


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':')).encode()


def events(path, parse, damaged):
    """Every event of a ledger, in order; damaged is the refusal when one is missing or out of place."""
    if path is None or not path.is_dir():
        return []
    names = sorted(name for name in os.listdir(path) if name.startswith('event-'))
    if names != [event_name(number) for number in range(1, len(names) + 1)]:
        raise damaged
    return [parse(_durable._read(path / name, private=True), number) for number, name in enumerate(names, 1)]


def append(path, event):
    _durable._publish(path / event_name(event['sequence']), encode(event))


@contextmanager
def held(root, slug, *, wait=None):
    """Hold both ledgers of a project still. The lock is the permissions' folder, also in a project that never had any."""
    from .round import locked
    path = folder(root, 'permissions', slug, create=True)
    with locked(path, wait=wait):
        yield path
