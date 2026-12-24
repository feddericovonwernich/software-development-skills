"""Request intake notes: finding and validating them."""

from ..core import Failure, component, result
from ..planning import (
    field, filename_id, intake_violations, link_target, note_matches, only_note, source_intake_id,
)
from ..planning.records import read_note
from .project import project_dir


def resolve(folder, identifier, label):
    component(identifier)
    matches = []
    for path in folder.rglob('*.md'):
        if path == folder / 'project.md':
            continue
        file_id = filename_id(path.stem)
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()):
            if file_id == identifier:
                raise Failure('unsafe_path', f'Unsafe note path: {path}')
            continue
        try:
            metadata, body = read_note(path)
        except (Failure, OSError):
            if file_id == identifier:
                raise
            continue
        if note_matches(identifier, file_id, field(body, label), label, path):
            matches.append((path, metadata, body))
    return only_note(matches, identifier)


def linked(folder, body, name, directory):
    path = folder / directory / link_target(field(body, name), folder.name, name, directory)
    if not path.resolve().is_relative_to(folder.resolve()) or not path.is_file() or path.is_symlink():
        raise Failure('invalid_link', f'{name} does not resolve inside the project')
    return path


def validate_source(folder, body, require_demo):
    source = linked(folder, body, 'Source intake', '')
    _, source_body = read_note(source)
    resolved, _, _, violations = validate_note(folder, source_intake_id(source_body, source.stem), require_demo=require_demo)
    if source != resolved:
        violations.append({'code': 'invalid_ticket', 'message': 'Source intake must resolve to the identified intake'})
    return source, violations


def validate_note(folder, identifier, require_demo=True):
    path, meta, body = resolve(folder, identifier, 'Request Intake ID')
    if (folder / 'project.md').is_symlink():
        raise Failure('unsafe_path', 'Project metadata must not be a symlink')
    project_meta, _ = read_note(folder / 'project.md')
    return path, meta, body, intake_violations(identifier, meta, body, project_meta, folder.name, require_demo)


def validate(args):
    folder = project_dir(args.root, args.slug)
    identifier = component(args.id)
    path, meta, body, violations = validate_note(folder, identifier)
    from . import _confirmations
    # What delivery asks on top of a valid note: whether the owner confirmed exactly this text (ADR-046).
    try:
        confirmation = _confirmations.answer(args.root, args.slug, _confirmations.seen(path, path.read_bytes()))
    except Failure as exc:
        if exc.details.get('store') != 'missing':  # A project outside a planning checkout has no ledger; its notes can still be checked.
            raise
        confirmation = dict(id=identifier, answer='unconfirmed', sha256=None, reason=f'No ledger can be read here: {exc}', next='')
    return result({'id': identifier, 'path': str(path), 'confirmation': confirmation}, judgment_required=('Assess whether user evidence confirms the interpreted scope, requirements, decomposition and demo boundaries.',), violations=violations)


def register(parser):
    from ._allocate import register_create
    actions = parser.add_subparsers(required=True)
    register_create(actions, 'intake')
    action = actions.add_parser('validate')
    action.add_argument('slug')
    action.add_argument('id')
    action.set_defaults(handler=validate)
    from ._confirm import register as register_confirm
    register_confirm(actions)
