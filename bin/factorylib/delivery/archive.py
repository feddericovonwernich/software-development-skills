"""Verify retained coordination history without opening or rebuilding a live pin."""

import os

from ._durable import history
from ..core import Failure, result


def inspect(args):
    if (os.environ.get('SOFTWARE_FACTORY_COMPONENT') not in (None, '', 'factory_orchestrator')
            or os.environ.get('SOFTWARE_FACTORY_WORKER_NAME') or os.environ.get('SOFTWARE_FACTORY_DELIVERY_RECORD')):
        raise Failure('dispatch_identity', 'Only the coordinator or workspace owner may inspect coordination history')
    return result(history(args.root, args.run), judgment_required=(
        'Historical bytes only. Verify authority, actual writers and effects independently; never use as a live pin.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('inspect')
    action.add_argument('run')
    action.set_defaults(handler=inspect)
