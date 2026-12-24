"""Ticket readiness inspection and authorized transitions."""

from contextlib import nullcontext
import os
from pathlib import Path
import tempfile

import yaml

from ..core import Failure, UniqueSafeLoader, component, result
from ..delivery.ticket import awaits_intake, read_brief, require_no_handoff, require_pinned_intake
from ..planning import (
    REPLAY_OWNER, RESUMABLE, ROLES, admit_planning, admit_transition, canonical_epic_violations, checklist_violations,
    epic_parent_violations, field, journal_pin, names_ticket, parent_epic, pi_evidence_violations,
    pi_feedback_entries, planning_ticket, readiness_template, replay_required, require_authorization, require_brief_pin,
    require_closure, require_pin_identity, require_preflight, require_recovery_branch, resumes, scenario_violations,
    section, single_pin, blocking_record, ticket_content_judgments, ticket_content_violations, ticket_identity_violations,
    ticket_type, wiki_links,
)
from ..planning.records import parse_unique_metadata, read_note
from .project import project_dir
from .feedback import entry_ids
from .intake import linked, resolve, validate_source


def _project(folder):
    if (folder / 'project.md').is_symlink():
        raise Failure('unsafe_path', 'Project metadata must not be a symlink')
    return read_note(folder / 'project.md')[0]


def planning_requirements(opened):
    root, identifier = Path(opened['planning_root']), opened['ticket']
    vault = root / 'obsidian-vault/tickets-system'
    found = planning_ticket([path for path in vault.glob(f'*/tickets/{identifier}*.md')
                             if names_ticket(path.stem, identifier)])
    if found is None:
        return None
    folder = project_dir(root, found.parent.parent.name)
    path, _, body = resolve(folder, identifier, 'Ticket ID')
    role = field(section(body, 'Scope and ownership'), 'Role')
    if path != found or path.resolve() != path or role not in ROLES:
        raise Failure('invalid_ticket', 'Expected a canonical ticket and ownership role')
    source = linked(folder, body, 'Source intake', '')
    _, intake = read_note(source)
    owner = field(section(intake, 'Demo contract (for delivery intake)'), REPLAY_OWNER)
    stems = {link: Path(link).stem for link in wiki_links(owner)}
    return {'path': str(path), 'role': role, 'source': str(source), 'replay_owner': owner,
            'replay_required': replay_required(owner, stems, _project(folder), identifier)}


def check_planning(opened, brief, ticket_path=None):
    """The planning requirements as they are now, once they match the brief."""
    planning = planning_requirements(opened)
    admit_planning(planning, brief, ticket_path, waiting=awaits_intake(brief))
    return planning


def validate(args, identity_only=False):
    folder = project_dir(args.root, args.slug)
    identifier = component(args.id)
    path, meta, body = resolve(folder, identifier, 'Ticket ID')
    project_meta = _project(folder)
    key = project_meta.get('projectKey')
    # The PI template and evidence follow the type the note was allocated as, as allocation's template does.
    is_pi = ticket_type(identifier) == 'PI'
    resumed = resumes(meta.get('status'), getattr(args, 'resume', False))
    violations = ticket_identity_violations(identifier, path.stem, path.parent == folder / 'tickets', meta, project_meta,
                                            resumed=resumed, allow_pi=getattr(args, 'allow_pi', False))
    if identity_only:
        return result({'id': identifier, 'path': str(path)}, judgment_required=('Assess whether the recorded blocker accurately describes the impediment.',), violations=violations)
    violations.extend(ticket_content_violations(body, meta, folder.name))
    epic = parent_epic(body, meta)
    if epic:
        try:
            violations.extend(epic_parent_violations(epic, project_meta))
            epic_path, epic_meta, _ = resolve(folder, epic, 'Epic ID')
            violations.extend(canonical_epic_violations(
                linked(folder, body, 'Parent Epic Note', 'epics') == epic_path and epic_path.parent == folder / 'epics',
                epic, epic_path.stem, epic_meta, key))
        except (Failure, OSError) as exc:
            violations.append({'code': 'invalid_ticket', 'message': str(exc)})
    violations.extend(scenario_violations(body))
    if is_pi:
        entry_ids(pi_feedback_entries(body))
        violations.extend(pi_evidence_violations(body))
    template_path = folder.parent / 'templates' / readiness_template(is_pi)
    if template_path.resolve() != template_path:
        raise Failure('unsafe_path', 'Readiness template must not contain symlinks')
    _, template = read_note(template_path)
    violations.extend(checklist_violations(body, template))
    try:
        _, intake_violations = validate_source(folder, body, require_demo=not resumed)
        violations.extend(intake_violations)
    except (Failure, OSError) as exc:
        violations.append({'code': 'invalid_ticket', 'message': f'Invalid source intake: {exc}'})
    return result({'id': identifier, 'path': str(path), 'delivery_ready': not violations}, judgment_required=('Assess scenario coverage, scope ownership, sibling overlap, confirmation, demo replay ownership and verification target authorization.',) + ticket_content_judgments(body), violations=violations)


def _blocking_pin(root, ticket, recovery):
    from .._layout import RUNS, layout
    from .journal import _open

    assigned = os.environ.get('SOFTWARE_FACTORY_DELIVERY_RECORD')
    runs = root / RUNS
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
            if journal_pin(journal[2].get(ticket), str(candidate)):
                continue
        record = single_pin(record, str(candidate))
    pinned = blocking_record(record, assigned)
    if not pinned:
        return None
    opened = layout('open', pinned)
    require_pin_identity(opened, ticket, root)
    return opened


def write_status(path, original, metadata, to, report_sha256=None):
    """Replace only the status scalar of the ticket whose bytes were original; Done also pins the report digest."""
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
    proposed = header[:start] + to + header[stop:]
    expected = {**metadata, 'status': to}
    if report_sha256 is not None:
        expected['verificationReportSha256'] = report_sha256
        newline = '\r\n' if header.endswith('\r\n') else '\n'
        # Double-quoted, as Markdown formatters write YAML strings, so the project's formatter keeps it (#183).
        proposed += f'verificationReportSha256: "{report_sha256}"{newline}'
    try:
        updated = parse_unique_metadata(proposed)
    except yaml.YAMLError:
        raise Failure('invalid_ticket', 'Cannot safely replace the status scalar') from None
    if updated != expected:
        raise Failure('invalid_ticket', 'Transition would alter other ticket metadata')
    parts[1:end] = [proposed]
    replace_note(path, original, ''.join(parts).encode('utf-8'))


def replace_note(path, original, raw):
    """Replace a note whose bytes were original, whole or not at all."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            out.write(raw)
        os.chmod(temporary, path.stat().st_mode & 0o7777)
        if path.read_bytes() != original:
            raise Failure('stale_ticket', 'Ticket changed during transition')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def transition(args):
    require_authorization(args.authorize, args.reason)
    identifier = component(args.id)
    folder = project_dir(args.root, args.slug)
    path, _, _ = resolve(folder, identifier, 'Ticket ID')
    from .recovery import planning_branch, require_access
    recovery = require_access(args.root, identifier, os.environ.get('SOFTWARE_FACTORY_RUN_ID'))
    if recovery:
        require_recovery_branch(recovery, planning_branch(args.root))
    if path.is_symlink() or path.absolute() != path.resolve():
        raise Failure('unsafe_path', 'Ticket path must not contain symlinks')
    from .round import locked
    # Blocking and resuming serialize with block-ticket on the delivery (ADR-036).
    opened = _blocking_pin(args.root, identifier, recovery) if args.to in ('Blocked', 'In Progress') else None
    delivery = locked(Path(opened['delivery_root'])) if opened else nullcontext()
    with delivery, locked(folder):
        original = path.read_bytes()
        metadata, body = read_note(path)
        old = metadata.get('status')
        admit_transition(old, args.to, args.reason, body)
        brief = Path(opened['ticket_run']) if opened else None
        if brief and args.to == 'Blocked':
            from .objective import require_blockable
            if brief.is_symlink() or not brief.is_file():
                raise Failure('brief_missing', 'Expected the original delivery brief')
            fields, _ = read_brief(brief)
            require_brief_pin(fields, opened)
            require_blockable(opened, fields, args.reason)
        elif brief:
            if not os.path.lexists(brief):
                raise Failure('brief_missing', 'The ticket owner first runs `factory run init`, which says what the delivery is built from')
            if brief.is_symlink() or not brief.is_file():
                raise Failure('brief_missing', 'Expected the original delivery brief')
            fields, _ = read_brief(brief)
            require_brief_pin(fields, opened)
            from .artifact import owner_reports, require_linked_report
            require_linked_report(Path(opened['delivery_root']), fields)  # Recover an interrupted revision first.
            require_no_handoff(*owner_reports(opened, fields), 'In Progress')
            require_pinned_intake(fields, 'start')
        require_preflight(args.to, args.preflight)
        args.resume = old in RESUMABLE
        checked = validate(args, identity_only=args.to == 'Blocked')
        if checked['violations']:
            return checked
        require_closure(args.to, args.manifest)
        if args.to == 'Done':
            from .closure import inspect_manifest
            closure = inspect_manifest(args.manifest, args.root, identifier, path)
        write_status(path, original, metadata, args.to, closure['report_sha256'] if args.to == 'Done' else None)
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
    from ._blocked_status import register_reconcile
    register_reconcile(actions)
    from ._restart import register as register_restart
    register_restart(actions)
