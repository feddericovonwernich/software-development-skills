"""The factory's own readers of a project's records, for a decision that this machine takes about them (ADR-047)."""
import sys

from .host import SOURCE, Refused


def readers():
    """How a note's status, a delivery's unresolved effects and a waiting restart are read, for signs()."""
    code = str(SOURCE / 'bin')
    if code not in sys.path:
        sys.path.append(code)
    try:
        from factorylib.cli import _restart
        from factorylib.cli.hold import holds_at
        from factorylib.core import Failure
        from factorylib.planning import read_note
    except ModuleNotFoundError as reason:
        raise Refused(f'this needs the prerequisites of the factory on this machine (handbook/install-and-update.md): {reason}') from None

    def status(raw):
        try:
            return str(read_note(None, raw=raw)[0].get('status'))
        except Failure as reason:
            raise ValueError(str(reason)) from None

    def effects(run):
        try:
            return [hold['attempt'] for hold in holds_at(run) if hold['state'] != 'resolved']
        except Failure as reason:
            raise ValueError(f'the external effects of {run}: {reason}') from None

    def waits(root, ticket, _):
        try:
            return _restart.waits(root, ticket)
        except Failure as reason:
            raise ValueError(f'the restart of {ticket}: {reason}') from None
    return dict(read=status, effects=effects, waits=waits)
