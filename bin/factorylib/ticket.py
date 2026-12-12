"""Read-only delivery readiness inspection."""

import re

from .core import Failure, component, load_note, result
from .project import project_dir
from .intake import field, linked, meaningful, resolve, section, validate_note


def validate(args):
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
    require(len(checks) >= (1 if resumed else 11) and all(mark.lower() == 'x' and meaningful(text) for mark, text in checks), 'Definition of Ready checklist must be complete')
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
