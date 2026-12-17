"""Publish immutable originals for an authorized delivery assignment."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from ..recovery import _progress
from . import _submission
from .._layout import layout
from .._records import publish, render
from ..core import Failure
from ..delivery.assignment import read_dispatch
from ..delivery.gate import read_round
from ..delivery.ticket import read_brief, read_report
from ..planning import read_note
from .evidence import _reject_symlinks
from ..delivery.round import locked, publish_or_recover, replace


_IDENTITY = ("record", "run", "ticket", "gate", "scope", "round", "decision", "binding", "mode",
             "role", "writer", "assignment", "attempt", "outcome")
_ROLES = {"author", "fixer", "verifier", "independent", "contextual-a", "fresh-b"}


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
    if (fields.get("record") != str(Path(record).resolve()) or fields.get("run") != opened["run"] or
            fields.get("ticket") != opened["ticket"] or fields.get("gate") != gate or
            (scope is not None and actual_scope != scope) or
            (scope is None and actual_scope not in ("ticket", "cumulative")) or fields.get("round") != round_number):
        raise Failure("invalid_round", "Round record does not match pinned layout")
    assignments = fields.get("assignments")
    if not isinstance(assignments, list):
        raise Failure("invalid_round", "Round has no assignment ledger")
    matches = [item for item in assignments if isinstance(item, dict) and
               (assignment_id is None or item.get("assignment") == assignment_id) and
               (role is None or item.get("role") == role) and (attempt is None or item.get("attempt") == attempt)]
    if len(matches) != 1:
        raise Failure("assignment_missing", "Destination does not identify exactly one round assignment")
    item = matches[0]
    if item.get("role") not in _ROLES or not isinstance(item.get("attempt"), int) or not isinstance(item.get("writer"), str):
        raise Failure("invalid_assignment", "Round assignment is malformed")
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
    identity = {key: dispatch.get(key) for key in _IDENTITY}
    expected = {"record": str(Path(record).resolve()), "run": opened["run"], "ticket": opened["ticket"],
                "gate": gate, "scope": actual_scope, "round": round_number, "role": item["role"],
                "writer": item["writer"], "assignment": item["assignment"], "attempt": item["attempt"],
                "outcome": paths["outcome"]}
    if not isinstance(item.get('prerequisite'), str) or item['prerequisite'] != dispatch.get('prerequisite'):
        raise Failure('dispatch_identity', 'Dispatch prerequisite differs from the assignment')
    if any(identity.get(key) != value for key, value in expected.items()):
        raise Failure("dispatch_identity", "Dispatch identity conflicts with the round assignment")
    for key in ("decision", "binding", "mode"):
        if identity[key] != fields.get(key):
            raise Failure("dispatch_identity", "Dispatch identity conflicts with the round record")
    if gate in ('tests', 'documentation') and item['role'] in ('author', 'fixer'):
        identity['approved_inputs'] = dispatch.get('approved_inputs')
    if gate == 'code' and item['role'] in ('author', 'fixer'):
        identity['approved_tests'] = dispatch.get('approved_tests')
    return identity, paths


def _report_name(number):
    suffix = '' if number == 1 else f'-{number:02}'
    return f'final-verification-report{suffix}.md'


def require_linked_report(root, brief):
    path = root / _report_name(len(brief.get('reports', [])) + 1)
    if path.exists() or path.is_symlink():
        raise Failure('invalid_report', 'Recover the unlinked report revision before proceeding')


def current_report(opened, brief, *, publishing=False, observations=None):
    root = Path(opened['delivery_root'])
    reports = brief.get('reports', [])
    if not isinstance(reports, list) or any(brief.get(k) != opened[k] for k in ('record', 'run', 'ticket')):
        raise Failure('invalid_report', 'Invalid ticket report index')
    from ..cli.assignment import ownership
    history = ownership(opened, brief)
    current = None
    for number, link in enumerate(reports, 1):
        owner = next(entry['owner'] for entry in reversed(history) if entry['after_reports'] < number)
        path = root / _report_name(number)
        if not isinstance(link, dict) or link.get('path') != path.name or not isinstance(link.get('sha256'), str):
            raise Failure('invalid_report', 'Invalid report revision link')
        layout('verify', root, path, link['sha256'])
        current, body = read_report(path)
        if (any(current.get(k) != opened[k] for k in ('record', 'run', 'ticket')) or not body.strip()
                or current.get('writer') != owner or current.get('status') not in ('COMPLETE', 'BLOCKED')):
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
        return json.loads(_read_body(path))
    except ValueError:
        raise Failure('invalid_source', 'Artifact metadata must be JSON') from None


def _read_evidence(path):
    return [] if path is None else _read_json(path)


def check_report_fields(fields, brief):
    if fields.get('status') != 'COMPLETE':
        return
    if 'attempt' in fields and (type(fields['attempt']) is not int or not brief.get('ownership')
                                or fields['attempt'] != brief['ownership'][-1]['attempt']):
        raise Failure('invalid_report', 'Report attempt differs from the registered ticket owner')
    if fields.keys() & {
            'assignment', 'dispatch', 'dispatch_sha256', 'claim_sha256', 'outcome', 'report', 'report_sha256'}:
        raise Failure('invalid_report', 'Omit ticket handoff fields; submit-ticket derives them from the assignment')


def _publish_report(opened, relative, fields, body):
    from .handoff import _evidence
    from ..delivery.round import validate_history
    root = Path(opened['delivery_root'])
    brief = Path(opened['ticket_run'])
    _reject_symlinks(brief, 'Unsafe ticket brief')
    _evidence(fields.get('evidence', []), root)
    if not body.strip() or fields.get('status') not in ('COMPLETE', 'BLOCKED'):
        raise Failure('invalid_report', 'Report requires a body and COMPLETE or BLOCKED status')
    if fields['status'] == 'COMPLETE' and (not re.fullmatch(r'[0-9a-f]{64}', str(fields.get('closure_sha256', '')))
                                            or not fields.get('checks') or not fields.get('revision')):
        raise Failure('invalid_report', 'Completed report requires revision, checks and closure manifest SHA-256')
    index, brief_body = read_brief(brief)
    validate_history(index)
    check_report_fields(fields, index)
    if fields['status'] == 'BLOCKED':
        from ..recovery.objective import require_blockable
        require_blockable(opened, index, fields.get('decision'))
    current_report(opened, index, publishing=True)
    links = index.setdefault('reports', [])
    owner = index['ownership'][-1]['owner'] if index.get('ownership') else index['owner']
    if fields.get('writer') != owner:
        raise Failure('writer_mismatch', 'Report writer must be the active ticket orchestrator')
    if relative != _report_name(len(links) + 1):
        raise Failure('invalid_report', 'Use the next report revision and pinned writer')
    target = root / relative
    if target.is_symlink():
        raise Failure("unsafe_path", "Artifact destination must not be a symlink")
    from contextlib import nullcontext
    from ..planning.ticket import planning_requirements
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
    if not isinstance(fields, dict) or not report and fields.get("writer") != identity["writer"]:
        raise Failure("writer_mismatch", "Artifact writer must match the assigned or pinned writer")
    if any(key in fields and fields[key] != value for key, value in identity.items()):
        raise Failure("identity_conflict", "Artifact fields conflict with verified identity")
    fields = {**fields, **identity}
    if report:
        with locked(root):
            return _publish_report(opened, relative, fields, body)
    return _publish_outcome(root, paths, fields, body, tree=args.root, sources=(args.fields, args.body))


def _verdict(args):
    from .handoff import _REVIEWERS
    dispatch, paths, root = _submission.registered(args)
    if dispatch['role'] not in _REVIEWERS:
        raise Failure('invalid_dispatch', 'Verdicts require a reviewer dispatch')
    body = _read_body(args.body)
    if not body.strip():
        raise Failure('invalid_verdict', 'Verdict body must not be blank')
    evidence = _read_evidence(args.evidence)
    if not isinstance(evidence, list) or (args.evidence_not_applicable is not None and
                                         (evidence or args.evidence_file or args.evidence_ref or args.authored_evidence)):
        raise Failure('invalid_evidence', 'Supply evidence records or an exception, not both')
    if dispatch['role'] == 'fresh-b' and args.evidence_ref:
        from .handoff import bound_evidence
        allowed = {item['path'] for item in bound_evidence(paths, root)}
        if not allowed.issuperset(args.evidence_ref):
            raise Failure('invalid_evidence', 'Fresh verdict references must come from bound_evidence')
    evidence.extend(_submission.collect(args, root, paths))
    fields = {key: dispatch[key] for key in _IDENTITY}
    fields.update(verdict=args.verdict, status='BLOCKED' if args.verdict == 'BLOCKED' else 'COMPLETE',
                  evidence=evidence)
    if args.evidence_not_applicable is not None:
        fields['evidence_not_applicable'] = args.evidence_not_applicable
    if args.verdict == 'APPROVED':
        fields.update(approved_binding=fields['binding'], approved_decision=fields['decision'])
    return _publish_outcome(root, paths, fields, body, retry=True)


def _publish_outcome(root, paths, fields, body, *, tree=None, sources=(), retry=False):
    from .handoff import _REVIEWERS, _evidence, _validate_verdict
    _submission.check_worker(fields, paths)
    target = Path(paths['outcome'])
    if fields['role'] in _REVIEWERS:
        _validate_verdict(fields, body, root)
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
                _progress.publish_fields(tree, dispatch, fields, sources)
            elif fields['verdict'] == 'APPROVED':
                from .handoff import bound_evidence, check_approval_evidence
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
    action.add_argument('--verdict', choices=('APPROVED', 'REQUEST_CHANGES', 'BLOCKED'), required=True)
    action.add_argument('--body', required=True)
    action.add_argument('--evidence', help='JSON array file of captured evidence records')
    action.add_argument('--evidence-file', type=Path, action='append', default=[])
    action.add_argument('--authored-evidence', type=Path)
    action.add_argument('--evidence-ref', action='append', default=[])
    action.add_argument('--evidence-not-applicable', metavar='REASON')
    action.set_defaults(handler=_verdict)
