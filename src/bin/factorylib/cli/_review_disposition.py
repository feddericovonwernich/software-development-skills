"""Record the coordinator's disposition of a rejecting verdict (ADR-017)."""
import hashlib
from pathlib import Path

from .._records import publish
from ..core import Failure, component, result
from ..delivery.gate import (
    DISPOSITIONS, REVIEWERS, check_disposition, disposition_path, is_checked, read_disposition, render_disposition,
    technical_digest,
)
from ..delivery.ticket import read_brief, recorded_ownership
from .handoff import _round, _validate, retained_inputs
from .round import locked


def _question(path):
    if path is None:
        return None
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path or not path.is_file():
        raise Failure('invalid_disposition', 'Give the canonical path of the recorded owner question')
    return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def dispose(args):
    path = Path(args.round_file).absolute()
    component(args.assignment)
    _, _, opened, _ = _round(path, args.root)
    root = Path(opened['delivery_root'])
    with locked(root), locked(path.parent):
        fields, _, opened, tree = _round(path, args.root)
        item = next((row for row in fields['assignments']
                     if (row['assignment'], row['attempt']) == (args.assignment, args.attempt)), None)
        if not item or item['role'] not in REVIEWERS or not item.get('outcome_sha256'):
            raise Failure('disposition_not_rejection', 'Dispose of an accepted reviewer verdict of this round')
        verdict, digest = _validate(path, args.assignment, args.attempt, tree)
        inspection = retained_inputs(fields, root)
        brief, _ = read_brief(Path(opened['ticket_run']))
        request = dict(verdict_sha256=digest, round=fields['round'], binding=fields['binding'],
                       technical_sha256=technical_digest(inspection['inputs']) if inspection else None,
                       disposition=args.disposition, reason=args.reason, finding_refs=list(args.finding),
                       decided_by=recorded_ownership(brief)[0][-1]['owner'], question=_question(args.question))
        existing = read_disposition(item['outcome'])
        record = check_disposition(request, verdict, existing, is_checked(fields))
        target = disposition_path(item['outcome'])
        if existing is None:
            publish(target, render_disposition(record))
    return result(dict(record, path=str(target)), judgment_required=(
        'The disposition routes the rejection. It neither approves the decision nor overrules the verdict.',))


def register(actions):
    action = actions.add_parser('dispose')
    action.add_argument('round_file')
    action.add_argument('--assignment', required=True)
    action.add_argument('--attempt', type=int, required=True)
    action.add_argument('--disposition', choices=DISPOSITIONS, required=True)
    action.add_argument('--reason', required=True)
    action.add_argument('--finding', action='append', default=[], help='Original finding reference, repeatable')
    action.add_argument('--question', help='The recorded owner question an external hold waits on')
    action.set_defaults(handler=dispose)
