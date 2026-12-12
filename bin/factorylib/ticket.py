"""Ticket readiness inspection and authorized transitions."""

import fcntl
import os
from pathlib import Path
import re
import tempfile

from .core import Failure, component, load_note, result
from .project import project_dir
from .feedback import entry_ids
from .intake import field, linked, meaningful, resolve, section, validate_note


def validate(args, identity_only=False):
    folder = project_dir(args.root, args.slug)
    identifier = component(args.id)
    path, meta, body = resolve(folder, identifier, 'Ticket ID')
    violations = []
    def require(condition, message):
        if not condition:
            violations.append({'code': 'invalid_ticket', 'message': message})
    if (folder / 'project.md').is_symlink():
        raise Failure('unsafe_path', 'Project metadata must not be a symlink')
    project_meta, _ = load_note(folder / 'project.md')
    key = project_meta.get('projectKey')
    match = re.fullmatch(r'([A-Z][A-Z0-9]*)-([A-Z][A-Z0-9]*)-(\d{3,})', identifier)
    require(bool(match and match.group(1) == key and int(match.group(3)) > 0), 'Ticket ID must be a padded positive ID belonging to this project')
    types = project_meta.get('ticketTypes')
    definition = types.get(match.group(2)) if isinstance(types, dict) and match else None
    require(match is not None and match.group(2) != 'R' and isinstance(definition, dict) and definition.get('level') == 'ticket', 'Ticket type must be registered at ticket level')
    require(path.parent == folder / 'tickets' and bool(re.match(re.escape(identifier) + r'(?:-|$)', path.stem)), 'Ticket filename ID must match in the tickets folder')
    require(meta.get('projectKey') == key, 'Ticket projectKey must match project')
    require(meta.get('entity') == 'ticket', 'Expected ticket entity')
    status = meta.get('status')
    is_pi = bool(re.fullmatch(r'[A-Z][A-Z0-9]*-PI-\d{3,}', identifier))
    resumed = getattr(args, 'resume', False) and status in ('In Progress', 'Blocked')
    require(status == 'Ready' or resumed, 'Ticket is not ready for delivery')
    if is_pi or meta.get('queue') == 'process-improvement':
        require(is_pi and meta.get('queue') == 'process-improvement', 'PI type and process-improvement queue must agree')
        require(getattr(args, 'allow_pi', False), 'Process improvement requires an explicit request')
    if identity_only:
        return result({'id': identifier, 'path': str(path)}, judgment_required=('Assess whether the recorded blocker accurately describes the impediment.',), violations=violations)
    for name in ('Title', 'Owner'):
        require(meaningful(field(body, name)), f'{name} is required')
    require(field(body, 'Project Note') == f'[[tickets-system/{folder.name}/project]]', 'Project Note must identify this project')
    story = section(body, 'User Story').strip()
    require(meaningful(story) and bool(re.search(r'(?is)\bAs\s+.+?,\s*I want\s+.+?,\s*so that\s+.+', story)), 'User story must identify actor, behavior and outcome')
    require(meaningful(section(body, 'Constraints/Assumptions')), 'Explicit constraints or assumptions are required')
    ownership = section(body, 'Scope and ownership')
    for name in ('Role', 'Outcome and implementation ownership', 'Excludes / other owners', 'Dependencies', 'Verification'):
        require(meaningful(field(ownership, name)), f'Scope and ownership: {name} is required')
    mode = field(body, 'Traceability Mode')
    require(mode in ('Standalone', 'Epic-Linked'), 'Traceability mode must be Standalone or Epic-Linked')
    if mode == 'Standalone':
        require(not meta.get('epic'), 'Standalone ticket must not have an epic')
        for name in ('Standalone Rationale', 'Standalone Local Success Criterion'):
            require(meaningful(field(body, name)), f'{name} is required')
    elif mode == 'Epic-Linked':
        epic = meta.get('epic')
        require(isinstance(epic, str) and meaningful(epic), 'Epic ID is required')
        require(meaningful(field(body, 'Contribution to Epic Outcome')), 'Epic contribution is required')
        if isinstance(epic, str) and epic:
            try:
                epic_path, epic_meta, _ = resolve(folder, epic, 'Epic ID')
                require(linked(folder, body, 'Parent Epic Note', 'epics') == epic_path and epic_meta.get('entity') == 'epic', 'Parent Epic Note must resolve to the canonical epic')
            except (Failure, OSError) as exc:
                require(False, str(exc))
    scenarios = section(body, 'Acceptance Criteria (Gherkin)')
    parts = re.split(r'(?im)^\s*Scenario(?: Outline)?:\s*', scenarios)[1:]
    require(len(parts) >= 2, 'Happy path and edge/failure/constraint scenarios are required')
    for part in parts:
        for keyword in ('Given', 'When', 'Then'):
            match = re.search(r'(?im)^\s*' + keyword + r'\s+(.+)$', part)
            require(bool(match and meaningful(match.group(1))), f'Each scenario requires a substantive {keyword}')
    checklist = section(body, 'Definition of Ready Checklist')
    checks = re.findall(r'(?m)^\s*-\s*\[([ xX])\]\s*(.+)$', checklist)
    if is_pi:
        evidence = section(body, 'Sanitized Evidence')
        entry_ids(field(evidence, 'Feedback entry IDs'))
        for name in ('Actor/role', 'Run and ticket', 'Observation', 'Impact', 'Affected instruction or tool'):
            require(meaningful(field(evidence, name)), f'Sanitized Evidence: {name} is required')
        _, template = load_note(folder.parent / 'templates/process-improvement-template.md')
        required = re.findall(r'(?m)^- \[ \] (.+)$', section(template, 'Definition of Ready Checklist'))
        require(bool(required) and set(required) <= {text for _, text in checks}, 'Missing PI readiness items')
    else:
        require(len(checks) >= (1 if resumed else 11), 'Missing readiness items')
    require(all(mark.lower() == 'x' and meaningful(text) for mark, text in checks), 'Definition of Ready checklist must be complete')
    try:
        source = linked(folder, body, 'Source intake', '')
        source_meta, source_body = load_note(source)
        intake_id = field(source_body, 'Request Intake ID')
        if not intake_id:
            filename_id = re.match(r'^([A-Z][A-Z0-9]*-R-\d{3,})(?:-|$)', source.stem)
            intake_id = filename_id.group(1) if filename_id else ''
        resolved, _, _, intake_violations = validate_note(folder, intake_id, require_demo=not resumed)
        require(source == resolved, 'Source intake must resolve to the identified intake')
        violations.extend(intake_violations)
    except (Failure, OSError) as exc:
        require(False, f'Invalid source intake: {exc}')
    return result({'id': identifier, 'path': str(path), 'delivery_ready': not violations}, judgment_required=('Assess scenario coverage, scope ownership, sibling overlap, confirmation, demo replay ownership and verification target authorization.',), violations=violations)


def transition(args):
    if not args.authorize or not args.reason or not args.reason.strip():
        raise Failure('authorization_required', 'Explicit authorization and a reason are required')
    identifier = component(args.id)
    folder = project_dir(args.root, args.slug)
    path, _, _ = resolve(folder, identifier, 'Ticket ID')
    if path.is_symlink() or path.absolute() != path.resolve():
        raise Failure('unsafe_path', 'Ticket path must not contain symlinks')
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        original = path.read_bytes()
        metadata, body = load_note(path)
        old = metadata.get('status')
        allowed = {('Ready', 'In Progress'), ('Blocked', 'In Progress'),
                   ('In Progress', 'Blocked'), ('In Progress', 'Done')}
        if (old, args.to) not in allowed:
            raise Failure('invalid_transition', 'Requested ticket transition is not permitted')
        if args.to == 'Blocked' and args.reason not in body:
            raise Failure('blocker_missing', 'Record the blocker reason in the ticket body before blocking')
        if args.to == 'In Progress' and not args.preflight:
            raise Failure('preflight_required', 'Explicit capability preflight attestation is required')
        args.resume = old in ('In Progress', 'Blocked')
        checked = validate(args, identity_only=args.to == 'Blocked')
        if checked['violations']:
            return checked
        if args.to == 'Done':
            if not args.manifest:
                raise Failure('closure_required', 'A verified closure manifest is required')
            from .closure import inspect_manifest
            inspect_manifest(args.manifest, args.root, identifier)
        text = original.decode('utf-8')
        parts = text.splitlines(keepends=True)
        end = next(i for i in range(1, len(parts)) if parts[i].strip() == '---')
        indexes = [i for i in range(1, end) if re.match(r'^status\s*:', parts[i])]
        if len(indexes) != 1:
            raise Failure('invalid_ticket', 'Ticket must have exactly one status field')
        line = parts[indexes[0]]
        ending = '\r\n' if line.endswith('\r\n') else '\n' if line.endswith('\n') else ''
        parts[indexes[0]] = f'status: {args.to}{ending}'
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='wb', dir=path.parent, delete=False) as out:
                temporary = Path(out.name)
                out.write(''.join(parts).encode('utf-8'))
            os.chmod(temporary, path.stat().st_mode & 0o7777)
            if path.read_bytes() != original:
                raise Failure('stale_ticket', 'Ticket changed during transition')
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return result({'id': identifier, 'path': str(path), 'from': old, 'to': args.to,
                       'reason': args.reason}, judgment_required=checked['judgment_required'])
    finally:
        os.close(fd)


def register(parser):
    from ._allocate import register_create
    actions = parser.add_subparsers(required=True)
    register_create(actions, 'ticket')
    action = actions.add_parser('validate')
    action.add_argument('slug')
    action.add_argument('id')
    action.add_argument('--resume', action='store_true')
    action.add_argument('--allow-pi', action='store_true')
    action.set_defaults(handler=validate)
    action = actions.add_parser('transition')
    action.add_argument('slug')
    action.add_argument('id')
    action.add_argument('--to', required=True, choices=('In Progress', 'Blocked', 'Done'))
    action.add_argument('--authorize', action='store_true')
    action.add_argument('--reason', required=True)
    action.add_argument('--preflight', action='store_true')
    action.add_argument('--allow-pi', action='store_true')
    action.add_argument('--manifest')
    action.set_defaults(handler=transition)
