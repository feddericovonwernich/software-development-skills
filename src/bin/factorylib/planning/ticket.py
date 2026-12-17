"""Ticket readiness inspection and authorized transitions."""

from contextlib import nullcontext
import os
from pathlib import Path
import re
import tempfile

import yaml

from ..core import Failure, UniqueSafeLoader, component, load_note, result
from .records import parse_unique_metadata, read_note
from .project import project_dir
from ..handoffs.feedback import entry_ids
from .intake import REPLAY_OWNER, field, linked, meaningful, resolve, section, validate_source


ROLES = ('Delivery', 'Integration checklist')
_ID = re.compile(r'([A-Z][A-Z0-9]*)-([A-Z][A-Z0-9]*)-(\d{3,})')


def _project(folder):
    if (folder / 'project.md').is_symlink():
        raise Failure('unsafe_path', 'Project metadata must not be a symlink')
    return read_note(folder / 'project.md')[0]


def _registered_type(project, code, level):
    types = project.get('ticketTypes')
    definition = types.get(code) if isinstance(types, dict) else None
    return code != 'R' and isinstance(definition, dict) and definition.get('level') == level


def _replay_tickets(owner, project):
    # A wiki link identifies its target note, not its directories, slug, heading or alias.
    def target(link):
        match = re.match(_ID.pattern + r'(?=-|$)', Path(link[1]).stem)
        return f' {match[0]} ' if match else ' '

    text = re.sub(r'\[\[([^]|#]+)(?:[|#][^]]*)?\]\]', target, owner)
    return {m[0] for m in re.finditer(r'(?<![A-Za-z0-9])' + _ID.pattern + r'(?![A-Za-z0-9])', text)
            if m[1] == project.get('projectKey') and _registered_type(project, m[2], 'ticket') and m[3].strip('0')}


def planning_requirements(opened):
    root, identifier = Path(opened['planning_root']), opened['ticket']
    vault = root / 'obsidian-vault/tickets-system'
    matches = [path for path in vault.glob(f'*/tickets/{identifier}*.md')
               if path.stem == identifier or path.stem.startswith(identifier + '-')]
    if not matches:
        return None
    if len(matches) != 1:
        raise Failure('ambiguous_id', 'Expected a unique planning ticket for this delivery')
    folder = project_dir(root, matches[0].parent.parent.name)
    path, _, body = resolve(folder, identifier, 'Ticket ID')
    role = field(section(body, 'Scope and ownership'), 'Role')
    if path != matches[0] or path.resolve() != path or role not in ROLES:
        raise Failure('invalid_ticket', 'Expected a canonical ticket and ownership role')
    source = linked(folder, body, 'Source intake', '')
    _, intake = read_note(source)
    owner = field(section(intake, 'Demo contract (for delivery intake)'), REPLAY_OWNER)
    owners = _replay_tickets(owner, _project(folder))
    return {'path': str(path), 'role': role, 'source': str(source), 'replay_owner': owner,
            'replay_required': owners == {identifier}}


def check_planning(opened, brief, ticket_path=None):
    planning = planning_requirements(opened)
    if planning != brief.get('planning') or (ticket_path and (not planning or planning['path'] != str(ticket_path))):
        raise Failure('invalid_route', 'Planning ticket or replay ownership differs from the pinned requirements')
    if planning and brief['routes']:
        active = brief['routes'][-1]
        if (active['checklist'] != (planning['role'] == 'Integration checklist') or
                planning['replay_required'] and not active['replay_required']):
            raise Failure('invalid_route', 'Route conflicts with ticket ownership or required replay')


def validate(args, identity_only=False):
    folder = project_dir(args.root, args.slug)
    identifier = component(args.id)
    path, meta, body = resolve(folder, identifier, 'Ticket ID')
    violations = []
    def require(condition, message):
        if not condition:
            violations.append({'code': 'invalid_ticket', 'message': message})
    project_meta = _project(folder)
    key = project_meta.get('projectKey')
    match = _ID.fullmatch(identifier)
    require(bool(match and match.group(1) == key and int(match.group(3)) > 0), 'Ticket ID must be a padded positive ID belonging to this project')
    require(match is not None and _registered_type(project_meta, match.group(2), 'ticket'), 'Ticket type must be registered at ticket level')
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
    require(field(ownership, 'Role') in ROLES, 'Role must be Delivery or Integration checklist')
    for name in ('Outcome and implementation ownership', 'Excludes / other owners', 'Dependencies', 'Verification'):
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
                parent = _ID.fullmatch(epic)
                require(parent and parent[1] == key and parent[3].isascii() and parent[3].strip('0')
                        and _registered_type(project_meta, parent[2], 'epic'),
                        'Parent ID must be a padded positive epic ID registered in this project')
                epic_path, epic_meta, _ = resolve(folder, epic, 'Epic ID')
                require(linked(folder, body, 'Parent Epic Note', 'epics') == epic_path
                        and epic_path.parent == folder / 'epics'
                        and re.fullmatch(re.escape(epic) + r'-[a-z0-9]+(?:-[a-z0-9]+)*', epic_path.stem)
                        and epic_meta.get('entity') == 'epic' and epic_meta.get('projectKey') == key,
                        'Parent Epic Note must resolve to the canonical project epic')
            except (Failure, OSError) as exc:
                require(False, str(exc))
    scenarios = section(body, 'Acceptance Criteria (Gherkin)')
    parts = re.split(r'(?im)^[ \t]*Scenario(?: Outline)?:[ \t]*', scenarios)[1:]
    require(len(parts) >= 2, 'Happy path and edge/failure/constraint scenarios are required')
    for part in parts:
        steps = re.findall(r'(?im)^[ \t]*(Given|When|Then|And|But)(?:[ \t]+(.*))?$', part)
        require({'given', 'when', 'then'} <= {word.lower() for word, _ in steps},
                'Each scenario requires Given, When and Then')
        for word, text in steps:
            require(meaningful(text.strip()), f'Each {word} requires substantive text on the same line')
    checklist = section(body, 'Definition of Ready Checklist')
    checks = re.findall(r'(?m)^[ \t]*-[ \t]*\[([ xX])\][ \t]*(.*)$', checklist)
    if is_pi:
        evidence = section(body, 'Sanitized Evidence')
        entry_ids(field(evidence, 'Feedback entry IDs'))
        for name in ('Actor/role', 'Run and ticket', 'Observation', 'Impact', 'Affected instruction or tool'):
            require(meaningful(field(evidence, name)), f'Sanitized Evidence: {name} is required')
    name = 'process-improvement' if is_pi else 'ticket'
    template_path = folder.parent / 'templates' / f'{name}-template.md'
    if template_path.resolve() != template_path:
        raise Failure('unsafe_path', 'Readiness template must not contain symlinks')
    _, template = read_note(template_path)
    required = re.findall(r'(?m)^- \[ \] (.+)$', section(template, 'Definition of Ready Checklist'))
    require(bool(required) and {s.strip() for s in required} <= {text.strip() for _, text in checks},
            'Missing required readiness items')
    require(all(mark.lower() == 'x' and meaningful(text.strip()) for mark, text in checks),
            'Definition of Ready checklist must be complete')
    try:
        _, intake_violations = validate_source(folder, body, require_demo=not resumed)
        violations.extend(intake_violations)
    except (Failure, OSError) as exc:
        require(False, f'Invalid source intake: {exc}')
    return result({'id': identifier, 'path': str(path), 'delivery_ready': not violations}, judgment_required=('Assess scenario coverage, scope ownership, sibling overlap, confirmation, demo replay ownership and verification target authorization.',), violations=violations)


def _blocking_pin(root, ticket, recovery):
    from .._layout import _helper, layout
    from ..delivery.journal import _open

    assigned = os.environ.get('SOFTWARE_FACTORY_DELIVERY_RECORD')
    runs = root / _helper['RUNS']
    if runs.resolve() != runs:
        raise Failure('unsafe_path', 'Expected a canonical planning run directory')
    record = None
    # Only inspect the exact planning locator, never search delivery trees or rank runs by age.
    for run in runs.iterdir() if runs.is_dir() else ():
        if recovery and run.name != recovery['successor']:
            continue
        factory = run / 'factory'
        directory = factory / ticket
        if run.is_symlink() or factory.is_symlink() or directory.is_symlink():
            continue
        candidate = directory / 'delivery.json'
        if not os.path.lexists(candidate):
            continue
        index = factory / 'factory-run.md'
        layout('factory', run.name, ticket, index)
        if not candidate.is_file():
            raise Failure('invalid_layout', 'Expected a regular planning delivery record')
        journal = _open(index, {'run': run.name}, allow_legacy=True)
        if journal:
            history = journal[2].get(ticket)
            if not history or history[-1].get('record') != str(candidate):
                raise Failure('dispatch_identity', 'Delivery record differs from the planning journal')
            if history[-1].get('handoff', {}).get('outcome_status') == 'COMPLETE':
                continue
        if record:
            raise Failure('dispatch_identity', 'Reconcile multiple planning pins for this ticket')
        record = str(candidate)
    if record and assigned and assigned != record:
        raise Failure('dispatch_identity', 'Use the pinned planning delivery record')
    if not (record or assigned):
        return None
    opened = layout('open', record or assigned)
    if opened['ticket'] != ticket or opened['planning_root'] != str(root):
        raise Failure('dispatch_identity', 'Use the pinned ticket and planning checkout')
    return opened


def transition(args):
    if not args.authorize or not args.reason or not args.reason.strip():
        raise Failure('authorization_required', 'Explicit authorization and a reason are required')
    identifier = component(args.id)
    folder = project_dir(args.root, args.slug)
    path, _, _ = resolve(folder, identifier, 'Ticket ID')
    from ..recovery.recovery import planning_branch, require_access
    recovery = require_access(args.root, identifier, os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
    if recovery and recovery['planning'].get('branch') != planning_branch(args.root):
        raise Failure('invalid_recovery', 'Return to the authorized successor planning branch')
    if path.is_symlink() or path.absolute() != path.resolve():
        raise Failure('unsafe_path', 'Ticket path must not contain symlinks')
    from ..delivery.round import locked
    opened = _blocking_pin(args.root, identifier, recovery) if args.to == 'Blocked' else None
    delivery = locked(Path(opened['delivery_root'])) if opened else nullcontext()
    with delivery, locked(folder):
        original = path.read_bytes()
        metadata, body = read_note(path)
        old = metadata.get('status')
        if not isinstance(old, str) or old not in ('Draft', 'Ready', 'In Progress', 'Blocked', 'Done', 'Cancelled'):
            raise Failure('invalid_ticket', 'Expected a canonical ticket status')
        allowed = {('Ready', 'In Progress'), ('Blocked', 'In Progress'),
                   ('In Progress', 'Blocked'), ('In Progress', 'Done')}
        if (old, args.to) not in allowed:
            raise Failure('invalid_transition', 'Requested ticket transition is not permitted')
        if args.to == 'Blocked' and args.reason not in body:
            raise Failure('blocker_missing', 'Record the blocker reason in the ticket body before blocking')
        if opened:
            from ..recovery.objective import require_blockable
            brief = Path(opened['ticket_run'])
            if brief.is_symlink() or not brief.is_file():
                raise Failure('brief_missing', 'Expected the original delivery brief')
            fields, _ = load_note(brief)
            if fields.get('record') != opened['record']:
                raise Failure('dispatch_identity', 'Delivery brief differs from the planning pin')
            require_blockable(opened, fields, args.reason)
        if args.to == 'In Progress' and not args.preflight:
            raise Failure('preflight_required', 'Explicit capability preflight attestation is required')
        args.resume = old in ('In Progress', 'Blocked')
        checked = validate(args, identity_only=args.to == 'Blocked')
        if checked['violations']:
            return checked
        if args.to == 'Done':
            if not args.manifest:
                raise Failure('closure_required', 'A verified closure manifest is required')
            from ..review.closure import inspect_manifest
            closure = inspect_manifest(args.manifest, args.root, identifier, path)
        text = original.decode('utf-8')
        parts = text.splitlines(keepends=True)
        end = next(i for i in range(1, len(parts)) if parts[i].strip() == '---')
        header = ''.join(parts[1:end])
        document = yaml.compose(header, Loader=UniqueSafeLoader)
        values = [v for k, v in document.value if k.value == 'status']
        if len(values) != 1 or not isinstance(values[0], yaml.ScalarNode):
            raise Failure('invalid_ticket', 'Expected an explicit scalar status')
        node = values[0]
        start, stop = node.start_mark.index, node.end_mark.index
        if node.style in ('|', '>'):
            # Keep the block header (including comments), indentation and line endings.
            start = header.index('\n', start) + 1
            start += len(header[start:stop]) - len(header[start:stop].lstrip())
            stop = len(header[:stop].rstrip())
        proposed = header[:start] + args.to + header[stop:]
        if args.to == 'Done':
            metadata['verificationReportSha256'] = closure['report_sha256']
            newline = '\r\n' if header.endswith('\r\n') else '\n'
            proposed += f"verificationReportSha256: '{closure['report_sha256']}'{newline}"
        try:
            updated = parse_unique_metadata(proposed)
        except yaml.YAMLError:
            raise Failure('invalid_ticket', 'Cannot safely replace the status scalar') from None
        if updated != {**metadata, 'status': args.to}:
            raise Failure('invalid_ticket', 'Transition would alter other ticket metadata')
        parts[1:end] = [proposed]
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
