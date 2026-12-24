"""A factory ticket's pinned dispatches: their paths, attempts and launch claims."""

from pathlib import Path

from . import execution
from .._layout import layout
from ..core import Failure, component
from ..delivery.assignment import parse_launch_claim
from ..delivery.ticket import (
    attempt_number, launch_claim, orchestrator, read_ticket_dispatch, require_dispatch_pin, ticket_dispatch_attempt,
)


def _factory_paths(factory_run, run, ticket, attempt=1):
    factory_run = str(Path(factory_run).absolute())
    options = ['factory', run, ticket, factory_run]
    if attempt != 1:
        options += ['--attempt', str(attempt)]
    paths = layout(*options)
    record = Path(paths['record'])
    if record.is_symlink() or not record.is_file():
        raise Failure('delivery_missing', 'Pinned ticket delivery locator is missing or unsafe')
    opened = layout('open', str(record))
    if opened['run'] != run or opened['ticket'] != ticket or opened.get('factory_run') != factory_run:
        raise Failure('delivery_mismatch', 'Pinned ticket locator does not match the requested factory run')
    return paths, opened


_orchestrator = orchestrator


def _dispatches(factory_run, run, ticket):
    paths, opened = _factory_paths(factory_run, run, ticket)
    directory = Path(paths['record']).parent
    found = []
    for path in directory.iterdir():
        attempt = ticket_dispatch_attempt(path.name)
        if attempt is None:
            continue
        expected, _ = _factory_paths(factory_run, run, ticket, attempt)
        if path != Path(expected['dispatch']) or path.is_symlink() or not path.is_file():
            raise Failure('dispatch_invalid', 'Ticket dispatch path is unsafe or inconsistent with layout')
        fields, _ = read_ticket_dispatch(path)
        require_dispatch_pin(fields, run, ticket, attempt)
        assignment = component(fields.get('assignment'))
        owner = orchestrator(fields)
        found.append((attempt, path, fields, assignment, owner, expected, opened))
    return found


def replacement_provenance(dispatches):
    """What every replacement's dispatch carries over: the intake the ticket started from, and what its last attempt waits on.

    A ticket that an earlier release dispatched names neither, and its replacements do not invent them.
    """
    rows = sorted(dispatches, key=lambda row: row[0])
    found = {'dependencies': rows[-1][2].get('dependencies'), 'intake': rows[0][2].get('intake')}
    return {key: value for key, value in found.items() if value is not None}


def _launch(path, expected=None):
    claim = Path(str(path) + '.launch.json')
    if execution.state(path) == 'uncertain':
        return True, True
    if not (claim.is_symlink() or claim.exists()):
        return False, False
    if claim.is_symlink() or not claim.is_file():
        return True, True
    try:
        return True, launch_claim(parse_launch_claim(claim.read_text(encoding='utf-8')), expected)
    except (OSError, UnicodeError, ValueError):
        return True, True


_attempt = attempt_number
