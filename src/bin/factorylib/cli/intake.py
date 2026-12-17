"""Read-only validation of request intake notes."""

import re
from pathlib import Path

from ..core import Failure, component, result
from ..planning.records import read_note
from .project import project_dir


REPLAY_OWNER = 'Replay owner (one delivery ticket or verification-only integration checklist in the decomposition)'


def field(body, name):
    matches = re.findall(r'(?im)^[ \t]*(?:-[ \t]*)?' + re.escape(name) + r':[ \t]*([^\n]*)', body)
    return matches[0].strip() if len(matches) == 1 else ''


def meaningful(value):
    return bool(value and not re.search(r'\.\.\.|…|<[^>]+>|\[[A-Z][A-Z /_-]*\]', str(value)))


def section(body, name):
    match = re.search(r'(?im)^(?:#{1,6}[ \t]+)?' + re.escape(name) + r'[^\n]*:?[ \t]*\n', body)
    if not match:
        return ''
    tail = body[match.end():]
    end = re.search(r'(?m)^(?:#{1,6}\s+|[A-Za-z][^\n]*:\s*$)', tail)
    return tail[:end.start()] if end else tail


def resolve(folder, identifier, label):
    component(identifier)
    matches = []
    for path in folder.rglob('*.md'):
        if path == folder / 'project.md':
            continue
        filename = re.match(r'^([A-Z][A-Z0-9]*-[A-Z][A-Z0-9]*-\d{3,})(?:-|$)', path.stem)
        file_id = filename.group(1) if filename else ''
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
        body_id = field(body, label)
        if file_id == identifier or body_id == identifier:
            if file_id and file_id != body_id and not (label == 'Request Intake ID' and not body_id):
                raise Failure('conflicting_id', f'Filename and body IDs disagree: {path}')
            matches.append((path, metadata, body))
    if len(matches) != 1:
        raise Failure('ambiguous_id' if matches else 'not_found', f'Expected one note for {identifier}, found {len(matches)}')
    return matches[0]


def linked(folder, body, name, directory):
    value = field(body, name)
    match = re.fullmatch(r'\[\[([^\]|#]+)(?:\|[^\]]+)?\]\]', value)
    prefix = f'tickets-system/{folder.name}/' + (f'{directory}/' if directory else '')
    if not match or not match.group(1).startswith(prefix):
        raise Failure('invalid_link', f'{name} must link to a project {directory} note')
    relative = match.group(1)[len(prefix):]
    if not relative or any(part in ('', '.', '..') for part in relative.split('/')):
        raise Failure('invalid_link', f'Invalid {name} link')
    path = folder / directory / (relative if relative.endswith('.md') else relative + '.md')
    if not path.resolve().is_relative_to(folder.resolve()) or not path.is_file() or path.is_symlink():
        raise Failure('invalid_link', f'{name} does not resolve inside the project')
    return path


def validate_source(folder, body, require_demo):
    source = linked(folder, body, 'Source intake', '')
    _, source_body = read_note(source)
    identifier = field(source_body, 'Request Intake ID')
    if not identifier:
        match = re.match(r'^([A-Z][A-Z0-9]*-R-\d{3,})(?:-|$)', source.stem)
        identifier = match[1] if match else ''
    resolved, _, _, violations = validate_note(folder, identifier, require_demo=require_demo)
    if source != resolved:
        violations.append({'code': 'invalid_ticket', 'message': 'Source intake must resolve to the identified intake'})
    return source, violations


def validate_note(folder, identifier, require_demo=True):
    path, meta, body = resolve(folder, identifier, 'Request Intake ID')
    violations = []
    def require(condition, message):
        if not condition:
            violations.append({'code': 'invalid_intake', 'message': message})
    if (folder / 'project.md').is_symlink():
        raise Failure('unsafe_path', 'Project metadata must not be a symlink')
    project_meta, _ = read_note(folder / 'project.md')
    key = project_meta.get('projectKey')
    require(isinstance(key, str) and bool(re.fullmatch(re.escape(key) + r'-R-0*[1-9]\d*', identifier)), 'Intake ID must belong to this project')
    require(meta.get('projectKey') == key, 'Intake projectKey must match project')
    require(field(body, 'Project Note') == f'[[tickets-system/{folder.name}/project]]', 'Project Note must identify this project')
    require(meta.get('entity') == 'request-intake', 'Expected request-intake entity')
    require(meta.get('status') == 'Confirmed', 'Intake frontmatter status must be Confirmed')
    require(field(body, 'Interpretation status') == 'Confirmed', 'Interpretation must be confirmed')
    require(field(body, 'Decomposition decision') == 'Ready', 'Decomposition must be Ready')
    evidence = section(body, 'Confirmation Evidence')
    phrase = field(evidence, 'Confirming phrase/event')
    qa = [field(evidence, name) for name in ('Question asked', 'User answer', 'Confirmed interpretation')]
    require(meaningful(phrase) or all(meaningful(value) for value in qa), 'Explicit confirmation evidence is required')
    require(meaningful(meta.get('source')), 'Source is required')
    for name in ('Title', 'Owner', 'Problem statement', 'Desired outcomes', 'Scope included', 'Scope excluded', 'Confirmation method'):
        require(meaningful(field(body, name)), f'{name} is required')
    for name in ('Conversation Evidence', 'Requirement Atoms', 'Decomposition Proposal', 'Traceability Plan'):
        require(meaningful(section(body, name)), f'{name} is required')
    demo = section(body, 'Demo contract (for delivery intake)')
    if require_demo:
        for name in ('Actor, action, and observable result', 'Approved verification target and exposure (usable before the review gate; separate from release target if needed)', 'Steps or command to replay', 'Decision the result informs', 'First show-or-rescope checkpoint', REPLAY_OWNER):
            require(meaningful(field(demo, name)), f'Demo contract: {name} is required')
    return path, meta, body, violations


def validate(args):
    folder = project_dir(args.root, args.slug)
    identifier = component(args.id)
    path, meta, body, violations = validate_note(folder, identifier)
    return result({'id': identifier, 'path': str(path)}, judgment_required=('Assess whether user evidence confirms the interpreted scope, requirements, decomposition and demo boundaries.',), violations=violations)


def register(parser):
    from ._allocate import register_create
    actions = parser.add_subparsers(required=True)
    register_create(actions, 'intake')
    action = actions.add_parser('validate')
    action.add_argument('slug')
    action.add_argument('id')
    action.set_defaults(handler=validate)
