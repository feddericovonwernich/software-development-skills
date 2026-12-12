"""Check an independently reviewed round against its expected binding."""

from pathlib import Path
import re

from ._layout import layout
from .core import Failure, result


def check(args):
    from .review import check_round
    if not re.fullmatch(r'[0-9a-f]{64}', args.binding):
        raise Failure('invalid_binding', 'Expected a lowercase SHA-256 binding')
    fields = check_round(Path(args.round_file).absolute(), args.binding)
    layout('open', fields['record'], '--worktree', args.root)
    return result(fields, judgment_required=('Determine whether the reviewed decision and scope cover the intended gate.',))


def register(parser):
    action = parser.add_subparsers(required=True).add_parser('check')
    action.add_argument('round_file')
    action.add_argument('--binding', required=True)
    action.set_defaults(handler=check)
