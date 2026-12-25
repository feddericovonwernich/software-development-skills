"""Publish immutable originals for an authorized delivery assignment."""

import hashlib
from pathlib import Path, PurePosixPath
import re

from . import _progress
from . import _submission
from .._layout import layout
from .._records import publish, render
from ..core import Failure, parse_input
from ..delivery.assignment import (
    CHECKER, LANES, OUTCOME_IDENTITY, check_approval_evidence, check_findings, check_gap_reasons, checks_bound_references,
    dispatch_identity, merge_identity, read_dispatch, require_bound_references, require_evidence_or_exception,
    require_reviewer, ruling_fields, select_assignment, verdict_fields,
)
from ..delivery.gate import VERDICTS, is_checked, read_round, round_matches
from ..delivery.ticket import (
    read_brief, read_report, report_attempt_valid, report_closes, report_final, report_index_valid, report_link_valid,
    report_omits_handoff, report_owner, report_valid, ticket_owner,
)
from ..planning import read_note
from .evidence import _reject_symlinks
from .round import locked, publish_or_recover, replace


_IDENTITY = OUTCOME_IDENTITY
_ROLES = set(LANES)


def _assignment(record, worktree, gate, scope, round_number, assignment_id=None, role=None, attempt=None):
    options = ["paths", record, gate, str(round_number)]
    if scope == "plan" or (scope and re.fullmatch(r"slice-[0-9]{2,6}", scope)):
        options += ["--scope", scope]
    info = layout(*options, "--worktree", worktree)
    round_path = Path(info["round"])
    if round_path.is_symlink() or not round_path.is_file():
        raise Failure("invalid_round", "Pinned round record is unavailable")
    fields, _ = read_round(round_path)
    opened = layout("open", record, "--worktree", worktree)
    actual_scope = fields.get("scope")
    if not round_matches(fields, str(Path(record).resolve()), opened["run"], opened["ticket"], gate, scope, round_number):
        raise Failure("invalid_round", "Round record does not match pinned layout")
    assignments = fields.get("assignments")
    if not isinstance(assignments, list):
        raise Failure("invalid_round", "Round has no assignment ledger")
    item = select_assignment(assignments, assignment_id, role, attempt)
    opts = ["paths", record, gate, str(round_number)]
    if scope == "plan" or (scope and re.fullmatch(r"slice-[0-9]{2,6}", scope)):
        opts += ["--scope", scope]
    opts += ["--role", item["role"], "--attempt", str(item["attempt"]), "--worktree", worktree]
    paths = layout(*opts)
    dispatch_path = Path(paths["dispatch"])
    if (item.get("dispatch") != str(dispatch_path) or item.get("outcome") != paths["outcome"] or
            not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))) or
            dispatch_path.is_symlink() or not dispatch_path.is_file()):
        raise Failure("invalid_assignment", "Round assignment does not match its canonical dispatch")
    content = dispatch_path.read_bytes()
    if hashlib.sha256(content).hexdigest() != item["sha256"]:
        raise Failure("dispatch_digest", "Dispatch no longer matches its recorded digest")
    dispatch, _ = read_dispatch(dispatch_path)
    pinned = {"record": str(Path(record).resolve()), "run": opened["run"], "ticket": opened["ticket"],
              "gate": gate, "scope": actual_scope, "round": round_number, "outcome": paths["outcome"]}
    return dispatch_identity(dispatch, item, pinned, fields), paths


def _report_name(number):
    suffix = '' if number == 1 else f'-{number:02}'
    return f'final-verification-report{suffix}.md'


def require_linked_report(root, brief):
    path = root / _report_name(len(brief.get('reports', [])) + 1)
    if path.exists() or path.is_symlink():
        raise Failure('invalid_report', 'Recover the unlinked report revision before proceeding')


def owner_reports(opened, brief):
    """The current ticket owner's linked reports, oldest first, and the identity its BLOCKED handoff would carry.

    Its reports are those after its ownership's report boundary; a standalone owner has no handoff identity.
    """
    observations = []
    current_report(opened, brief, publishing=True, observations=observations)
    from ._ticket_ownership import ownership
    owner = ownership(opened, brief)[-1]
    return [report for _, report in observations[owner.get('after_reports', 0):]], owner_identity(opened, owner)


def owner_identity(opened, owner):
    """The handoff_identity of this ownership entry: its assigned outcome path and its launch claim's digest."""
    from ..delivery.ticket import handoff_identity
    if not owner.get('dispatch'):
        return None
    outcome = layout('factory', opened['run'], opened['ticket'], opened['factory_run'], '--attempt',
                     owner['attempt'])['outcome']
    claim = Path(owner['dispatch'] + '.launch.json')
    claimed = hashlib.sha256(claim.read_bytes()).hexdigest() if claim.is_file() and not claim.is_symlink() else None
    return handoff_identity(owner, outcome, claimed)


def current_report(opened, brief, *, publishing=False, observations=None):
    root = Path(opened['delivery_root'])
    reports = brief.get('reports', [])
    if not report_index_valid(brief, opened):
        raise Failure('invalid_report', 'Invalid ticket report index')
    from ._ticket_ownership import ownership
    history = ownership(opened, brief)
    current = None
    for number, link in enumerate(reports, 1):
        owner = report_owner(history, number)
        path = root / _report_name(number)
        if not report_link_valid(link, path.name):
            raise Failure('invalid_report', 'Invalid report revision link')
        layout('verify', root, path, link['sha256'])
        current, body = read_report(path)
        if not report_valid(current, body, opened, owner):
            raise Failure('invalid_report', 'Invalid verification report identity or disposition')
        from .handoff import _evidence
        _evidence(current.get('evidence', []), root)
        if observations is not None:
            observations.append((link.get('after_rounds', 0), current))
    if not publishing:
        require_linked_report(root, brief)
    return current


def _read_body(path):
    path = Path(path)
    _reject_symlinks(path, "Artifact source contains a symlink")
    if not path.is_file():
        raise Failure("invalid_source", "Artifact source must be a regular file")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise Failure("invalid_source", "Cannot read artifact source") from None


def _read_json(path):
    try:
        return parse_input(_read_body(path))
    except ValueError:
        raise Failure('invalid_source', 'Artifact metadata must be JSON') from None


def _read_evidence(path):
    return [] if path is None else _read_json(path)


def check_report_fields(fields, brief):
    if not report_attempt_valid(fields, brief):
        raise Failure('invalid_report', 'Report attempt differs from the registered ticket owner')
    if not report_omits_handoff(fields):
        raise Failure('invalid_report', 'Omit ticket handoff fields; submit-ticket derives them from the assignment')


def _publish_report(opened, relative, fields, body, *, handoff=False, admitted=False):
    from .handoff import _evidence
    from .round import validate_history
    root = Path(opened['delivery_root'])
    brief = Path(opened['ticket_run'])
    _reject_symlinks(brief, 'Unsafe ticket brief')
    _evidence(fields.get('evidence', []), root)
    if not report_final(fields, body):
        raise Failure('invalid_report', 'Report requires a body and COMPLETE or BLOCKED status')
    if not report_closes(fields):
        raise Failure('invalid_report', 'Completed report requires revision, checks and closure manifest SHA-256')
    index, brief_body = read_brief(brief)
    validate_history(index)
    check_report_fields(fields, index)
    if fields['status'] == 'BLOCKED' and not admitted:  # block-ticket recovering its own unlinked handoff.
        from .objective import require_blockable
        require_blockable(opened, index, fields.get('decision'), closure=True)
    from ..delivery.ticket import require_generic_report, require_no_handoff
    reports, identity = owner_reports(opened, index)
    require_no_handoff(reports, identity, 'report')
    if not handoff:  # Only block-ticket writes a handoff's fields.
        require_generic_report(fields, identity)
    links = index.setdefault('reports', [])
    if fields.get('writer') != ticket_owner(index):
        raise Failure('writer_mismatch', 'Report writer must be the active ticket orchestrator')
    if relative != _report_name(len(links) + 1):
        raise Failure('invalid_report', 'Use the next report revision and pinned writer')
    target = root / relative
    if target.is_symlink():
        raise Failure("unsafe_path", "Artifact destination must not be a symlink")
    from contextlib import nullcontext
    from .ticket import planning_requirements
    planning = planning_requirements(opened)
    ticket = Path(planning['path']) if planning else None
    # Serialize the final status check and report revision with ticket transition.
    with locked(ticket.parent.parent) if ticket else nullcontext():
        if ticket and read_note(ticket)[0].get('status') == 'Done':
            raise Failure('invalid_report', 'Done freezes the authorized verification report')
        digest = publish_or_recover(target, render(fields, body))
        links.append({'path': relative, 'sha256': digest, 'after_rounds': len(index['rounds'])})
        replace(brief, index, brief_body)
    return links[-1]


def _publish(args):
    opened = layout("open", args.record, "--worktree", args.root)
    root = Path(opened['delivery_root'])
    relative = args.relative_dest
    target = root / relative
    report = re.fullmatch(r'final-verification-report(?:-[0-9]{2,})?\.md', relative)
    if report:
        identity = {key: opened[key] for key in ('record', 'run', 'ticket')}
    else:
        parts = PurePosixPath(relative).parts
        index = next((i for i, part in enumerate(parts) if re.fullmatch(r"round-[0-9]{2,}", part)), -1)
        if (PurePosixPath(relative).is_absolute() or index not in (1, 2) or index + 1 >= len(parts) or
                any(part in ("", ".", "..") for part in parts)):
            raise Failure("invalid_path", "Artifact destination must be an assigned round outcome")
        gate, scope = parts[0], parts[1] if index == 2 else None
        tail = parts[index + 1:]
        if scope and scope != "plan" and not re.fullmatch(r"slice-[0-9]{2,6}", scope):
            raise Failure("invalid_path", "Invalid round scope")
        if tail[0] == "review" and len(tail) == 4:
            lane, attempt_part, filename = "/".join(tail[:2]), tail[2], tail[3]
            role = tail[1]
        elif tail[0] in ("author", "fixer", "verifier", "independent") and len(tail) == 3:
            lane, attempt_part, filename = tail[0], tail[1], tail[2]
            role = tail[0]
        else:
            raise Failure("invalid_path", "Artifact destination must be a registered assignment outcome")
        if role not in _ROLES or not re.fullmatch(r"attempt-[0-9]{2,}", attempt_part):
            raise Failure("invalid_path", "Invalid assignment lane or attempt")
        expected_name = "verdict.md" if lane.startswith("review/") else "outcome.md"
        if filename != expected_name:
            raise Failure("invalid_artifact", "Only the lane's immutable outcome or verdict can be published")
        identity, paths = _assignment(args.record, args.root, gate, scope, int(parts[index][6:]),
                                      role=role, attempt=int(attempt_part[8:]))
        if target != Path(paths["outcome"]):
            raise Failure("invalid_path", "Artifact is outside the assigned outcome path")
    fields = _read_json(args.fields)
    body = _read_body(args.body)
    fields = merge_identity(fields, identity, report)
    if report:
        with locked(root):
            return _publish_report(opened, relative, fields, body)
    return _publish_outcome(root, paths, fields, body, tree=args.root, sources=(args.fields, args.body))


def _verdict(args):
    dispatch, paths, root = _submission.registered(args)
    require_reviewer(dispatch['role'])
    if dispatch['role'] == CHECKER:
        raise Failure('invalid_dispatch', 'A checker submits a ruling (artifact ruling), never a verdict')
    body = _read_body(args.body)
    if not body.strip():
        raise Failure('invalid_verdict', 'Verdict body must not be blank')
    evidence = _read_evidence(args.evidence)
    require_evidence_or_exception(evidence, args.evidence_not_applicable,
                                  bool(args.evidence_file or args.evidence_ref or args.authored_evidence))
    if checks_bound_references(dispatch['role'], args.evidence_ref):
        from .handoff import bound_evidence
        require_bound_references(args.evidence_ref, {item['path'] for item in bound_evidence(paths, root)})
    evidence.extend(_submission.collect(args, root, paths))
    fields = verdict_fields(dispatch, args.verdict, evidence, args.evidence_not_applicable)
    if args.findings is not None:
        fields['findings'] = _read_json(args.findings)
    return _publish_outcome(root, paths, fields, body, retry=True)


def _ruling(args):
    """Publish a checker's ruling: one state for everything its dispatch owes (ADR-051, ADR-052)."""
    dispatch, paths, root = _submission.registered(args)
    if dispatch['role'] != CHECKER:
        raise Failure('invalid_dispatch', 'Only the checker of a round submits a ruling')
    body = _read_body(args.body)
    if not body.strip():
        raise Failure('invalid_verdict', 'A ruling needs a short summary as its body')
    fields = ruling_fields(dispatch, {key: dispatch[key] for key in _IDENTITY}, _read_json(args.items),
                           args.issues and _read_json(args.issues))
    return _publish_outcome(root, paths, fields, body, retry=True)


def _review_fields(paths, fields):
    """The findings or items of a review publication in their one form, whichever way it came in (A4)."""
    if fields['role'] == CHECKER:
        dispatch, _ = read_dispatch(Path(paths['dispatch']))
        return fields.update(ruling_fields(dispatch, {}, fields.get('items'), fields.get('issues')))
    if is_checked(read_round(Path(paths['round']))[0]):
        fields['findings'] = check_findings(fields.get('verdict'), fields.get('findings'))
    elif fields.pop('findings', []) != []:  # Some harnesses fill in every optional field, so an empty list says nothing.
        raise Failure('invalid_verdict', 'This round has no checker: put your findings in the body')


def _publish_outcome(root, paths, fields, body, *, tree=None, sources=(), retry=False):
    from .handoff import _REVIEWERS, _evidence, _validate_verdict
    _submission.check_worker(fields, paths)
    target = Path(paths['outcome'])
    if fields['role'] in _REVIEWERS:
        _review_fields(paths, fields)
        _validate_verdict(fields, body, root, paths['dispatch'], 'findings' in fields)
    if target.is_symlink():
        raise Failure("unsafe_path", "Artifact destination must not be a symlink")
    current = root
    for part in target.relative_to(root).parts[:-1]:
        current /= part
        if current.is_symlink():
            raise Failure("unsafe_path", "Artifact destination contains a symlink")
        current.mkdir(exist_ok=True)
    try:
        with locked(Path(paths['round']).parent):
            _submission.active(paths)
            if fields['role'] not in _REVIEWERS:
                dispatch, _ = read_dispatch(Path(paths['dispatch']))
                if 'impediment' in fields:
                    _evidence(fields.get('evidence', []), root)
                if 'gap_reasons' in fields:
                    fields['gap_reasons'] = check_gap_reasons(dispatch, fields['gap_reasons'])
                _progress.publish_fields(tree, dispatch, fields, sources)
            elif fields['verdict'] == 'APPROVED':
                from .handoff import bound_evidence
                check_approval_evidence(fields, bound_evidence(paths, root))
            text = render(fields, body)
            from ._publication import publish_outcome
            if not retry and target.exists():
                raise FileExistsError(target)
            publish_outcome(root, paths, fields, text)
    except FileExistsError:
        raise Failure("already_exists", "Published artifacts are immutable") from None
    except OSError:
        raise Failure("artifact_write", "Artifact publication failed") from None
    result = {'path': target.relative_to(root).as_posix(), 'outcome': str(target),
              'status': fields.get('status'), 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest()}
    if fields['role'] in _REVIEWERS:
        result['verdict'] = fields['verdict']
    else:
        result.update({key: fields[key] for key in ('disposition', 'progress', 'impediment') if key in fields})
    return result


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("publish")
    action.add_argument("record", type=Path)
    action.add_argument("relative_dest")
    action.add_argument("--fields", required=True)
    action.add_argument("--body", required=True)
    action.set_defaults(handler=_publish)

    action = actions.add_parser('verdict')
    action.add_argument('dispatch', type=Path)
    action.add_argument('--verdict', choices=VERDICTS, required=True)
    action.add_argument('--body', required=True)
    action.add_argument('--evidence', help='JSON array file of captured evidence records')
    action.add_argument('--evidence-file', type=Path, action='append', default=[])
    action.add_argument('--authored-evidence', type=Path)
    action.add_argument('--evidence-ref', action='append', default=[])
    action.add_argument('--evidence-not-applicable', metavar='REASON')
    action.add_argument('--findings', type=Path, help='JSON array file of the findings of a verdict in a checked round')
    action.set_defaults(handler=_verdict)

    action = actions.add_parser('ruling', help="a checker's states for the findings of a checked round")
    action.add_argument('dispatch', type=Path)
    action.add_argument('--items', type=Path, required=True, help='JSON array file with one item per state')
    action.add_argument('--issues', type=Path, help='JSON array file of the issues a last look writes for the items that stay')
    action.add_argument('--body', required=True)
    action.set_defaults(handler=_ruling)
