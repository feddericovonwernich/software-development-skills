"""Read-only runtime routing for the native launcher and continuity watcher."""
from pathlib import Path

from . import _runtime
from ..core import Failure
from ..delivery.assignment import COMPONENTS, process_seat


def locate(args):
    refs = {k: v for k, v in (('id', args.id), ('path', args.path), ('harness', args.harness)) if v is not None}
    if (not _runtime._PANE.fullmatch(args.pane) or not all(refs.values())
            or args.path is not None and not Path(args.path).is_absolute()):
        raise Failure('runtime_identity', 'Expected a runtime pane and canonical session references')
    view = _runtime.snapshot()
    status, pane = _runtime.locate(view, args.pane, refs, args.root)
    return dict(status=status, pane=pane, agent=view[1][pane] if status not in ('unknown', 'missing') else None)


def seat(args):
    """The model seat a factory process starts with (the launcher reads its model from factory-models.json)."""
    if args.component not in COMPONENTS:
        raise Failure('runtime_identity', 'Expected a factory process component')
    return dict(seat=process_seat(args.component, args.gate))


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('seat')
    action.add_argument('component')
    action.add_argument('--gate', default='')
    action.set_defaults(handler=seat)
    action = actions.add_parser('locate')
    action.add_argument('pane')
    action.add_argument('--id')
    action.add_argument('--path')
    action.add_argument('--harness', choices=_runtime.HARNESSES, help='the agent harness of the session (default omp)')
    action.set_defaults(handler=locate)
