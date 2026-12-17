"""Verify retained coordination history without opening or rebuilding a live pin."""

import os

from ._durable import history
from ..core import result
from ..delivery.ticket import require_coordinator


def inspect(args):
    require_coordinator(os.environ)
    return result(history(args.root, args.run), judgment_required=(
        'Historical bytes only. Verify authority, actual writers and effects independently; never use as a live pin.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('inspect')
    action.add_argument('run')
    action.set_defaults(handler=inspect)
