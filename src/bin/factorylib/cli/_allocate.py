"""Serialized, authoritative allocation of project intake and ticket IDs."""

from contextlib import contextmanager
from datetime import date
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile

import yaml

from ..core import Failure, component, parse_input
from ..planning.records import parse_metadata, read_note
from .project import project_dir, validate
from .feedback import entry_ids
from .._records import publish, render


def fail(message):
    raise Failure('allocation_failed', message)


def safe_path(folder, path):
    path = Path(path)
    if not path.is_absolute():
        path = folder / path
    if not path.is_relative_to(folder) or '..' in path.relative_to(folder).parts:
        fail('Path must be inside the project')
    current = folder
    for part in path.relative_to(folder).parts:
        current = current / part
        if current.is_symlink():
            fail(f'Symlink in project path: {current}')
    return path


def replace(path, text, expected):
    if path.read_bytes() != expected:
        fail(f'File changed during allocation: {path}')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            out.write(text)
        os.chmod(temporary, path.stat().st_mode & 0o7777)
        if path.read_bytes() != expected:
            fail(f'File changed during allocation: {path}')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_project(path, metadata, expected):
    # Splice YAML node spans, not a reserialization of the user's document.
    lines = expected.decode('utf-8').splitlines(keepends=True)
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == '---')
    source = ''.join(lines[1:end])
    newline = '\r\n' if lines[0].endswith('\r\n') else '\n'
    edits = []

    def update(node, old, new):
        if old == new:
            return
        if isinstance(old, int):
            edits.append((node.start_mark.index, node.end_mark.index, str(new)))
            return
        if not isinstance(node, yaml.MappingNode):
            fail('Cannot safely update project counters')
        entries = {k.value: (k, v) for k, v in node.value}
        for key in old.keys() & new.keys():
            if old[key] != new[key]:
                update(entries[key][1], old[key], new[key])
        for key in old.keys() - new.keys():
            k, v = entries[key]
            start, stop = k.start_mark.index, v.end_mark.index
            if node.flow_style:
                following = source[stop:].lstrip()
                if following.startswith(','):
                    stop = source.index(',', stop) + 1
                else:
                    start = source.rindex(',', node.start_mark.index, start)
            else:
                # A block collection ends at its next sibling, past intervening comments.
                while isinstance(v, (yaml.MappingNode, yaml.SequenceNode)) and not v.flow_style:
                    v = v.value[-1][1] if isinstance(v, yaml.MappingNode) else v.value[-1]
                start -= k.start_mark.column
                stop = v.end_mark.index
                if source[stop - 1] != '\n':
                    stop = source.find('\n', stop) + 1 or len(source)
            edits.append((start, stop, ''))
        for key in new.keys() - old.keys():
            first = node.value[0][0].start_mark
            value = json.dumps(new[key], ensure_ascii=False)
            suffix = ', ' if node.flow_style else newline + ' ' * first.column
            edits.append((first.index, first.index, f'{key}: {value}{suffix}'))

    update(yaml.compose(source, Loader=yaml.SafeLoader), parse_metadata(source), metadata)
    for start, stop, value in sorted(edits, reverse=True):
        source = source[:start] + value + source[stop:]
    if parse_metadata(source) != metadata:
        fail('Cannot safely patch project metadata')
    replace(path, lines[0] + source + ''.join(lines[end:]), expected)
    actual, _ = read_note(path)
    validate(actual)
    if actual != metadata:
        fail('Project metadata changed unexpectedly after update')
    return path.read_bytes()


@contextmanager
def locked(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def inventory(folder, key, issued, shared, managed_r, types):
    pattern = re.compile(re.escape(key) + r'-([A-Z][A-Z0-9]*)-(\d{3,})')
    found = {}
    suffixes = {}
    consumed = set()
    def add(identifier, source, external=False):
        match = pattern.fullmatch(identifier)
        if not match or int(match.group(2)) < 1:
            fail(f'Invalid issued ID: {identifier}')
        code, number = match.group(1), int(match.group(2))
        identity = (code, number)
        if identity in found and not external:
            fail(f'Duplicate issued ID: {identifier}')
        if shared and (code != 'R' or managed_r) and number in suffixes and suffixes[number] != identity:
            fail(f'Duplicate shared ticket number: {number}')
        found[identity] = source
        if code != 'R' or managed_r:
            suffixes[number] = identity
    def walk_error(error):
        fail(f'Cannot inventory project: {error}')
    for root, dirs, files in os.walk(folder, followlinks=False, onerror=walk_error):
        root = Path(root)
        for name in dirs + files:
            if (root / name).is_symlink():
                fail(f'Symlink in project inventory: {root / name}')
        for name in files:
            path = root / name
            if path.suffix != '.md' or path == folder / 'project.md':
                continue
            filename = re.match(r'^(' + pattern.pattern + r')(?:-|$)', path.stem)
            file_id = filename.group(1) if filename else ''
            if not file_id and re.match(r'^[A-Z][A-Z0-9]*-[A-Z][A-Z0-9]*-\d+(?:-|$)', path.stem):
                fail(f'Invalid filename ID: {path}')
            try:
                text = path.read_text(encoding='utf-8')
            except (OSError, UnicodeError) as exc:
                fail(f'Cannot inventory {path}: {exc}')
            fields = re.findall(r'(?im)^(Request Intake|Ticket|Epic) ID:[ \t]*([^\n]*)', text)
            if len(fields) > 1:
                fail(f'Multiple IDs in {path}')
            ids = [value.strip() for _, value in fields if value.strip().lower() not in ('unallocated', '')]
            if ids and (not pattern.fullmatch(ids[0]) or (fields[0][0].lower() == 'request intake') != (pattern.fullmatch(ids[0]).group(1) == 'R')):
                fail(f'Invalid or inconsistent body ID: {path}')
            body_id = ids[0] if ids else ''
            if file_id and body_id and file_id != body_id:
                fail(f'Filename/body ID conflict: {path}')
            identifier = file_id or body_id
            if identifier:
                match = pattern.fullmatch(identifier)
                code = match.group(1)
                if code != 'R' and code not in types and code != 'PI':
                    fail(f'Unregistered type in {path}')
                if fields and ids and code in types and code != 'R' and fields[0][0].lower() != types[code]['level']:
                    fail(f'ID field does not match type level: {path}')
                add(identifier, path)
                if code == 'PI':
                    for value in re.findall(r'(?im)^[ \t]*-[ \t]+Feedback entry IDs:[ \t]*(.*)$', text):
                        consumed.update(entry_ids(value))
    for identifier in issued:
        add(identifier, 'external', external=True)
    return found, consumed


def allocate(args, kind):
    root = Path(args.root)
    if Path(args.authority).resolve() != root or not args.compatible:
        fail('Authority must designate this checkout and --compatible must attest complete compatible inventory')
    folder = project_dir(root, args.slug)
    name = args.name.strip()
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    if not slug or '\n' in name or '\r' in name:
        fail('Name must contain a single-line title with ASCII letters or digits')
    project = safe_path(folder, folder / 'project.md')
    with locked(folder):
        before = project.read_bytes()
        metadata, body = read_note(project)
        key = validate(metadata)
        policy = folder.parent
        try:
            ticket_rules = (policy / 'TICKETS-CONSTITUTION.md').read_text(encoding='utf-8')
            requirement_rules = (policy / 'REQUIREMENTS-CONSTITUTION.md').read_text(encoding='utf-8')
        except (OSError, UnicodeError) as exc:
            fail(f'Cannot read governing policies: {exc}')
        if ('Per-type' not in ticket_rules or 'nextTicketNumbers' not in ticket_rules
                or 'nextIntakeNumber: 1' not in requirement_rules):
            fail('Governing policies do not support per-type tickets and separate intake numbering')
        types = metadata['ticketTypes']
        shared = 'nextTicketNumber' in metadata
        found, consumed = inventory(folder, key, args.issued, shared, 'R' in types, types)
        code = 'R' if kind == 'intake' else component(args.type)
        if kind == 'ticket' and code == 'R':
            fail('R is reserved for request intakes')
        if kind == 'ticket' and code != 'PI' and code not in types:
            fail('Type must be registered in the project')
        epic = kind == 'ticket' and code != 'PI' and types[code]['level'] == 'epic'
        high = lambda c: max((number for (typ, number) in found if typ == c), default=0)
        existing = None
        if kind == 'intake' and args.existing:
            existing = safe_path(folder, Path(args.existing) if Path(args.existing).is_absolute() else root / args.existing)
            original = existing.read_bytes()
            old_meta, old_body = read_note(existing)
            if old_meta.get('entity') != 'request-intake' or old_meta.get('projectKey') != key:
                fail('Existing note must be a project request intake')
            values = re.findall(r'(?im)^Request Intake ID:[ \t]*([^\n]*)', old_body)
            if len(values) > 1 or (values and values[0].strip().lower() not in ('', 'unallocated')) or re.match(re.escape(key) + r'-R-\d{3,}(?:-|$)', existing.stem):
                fail('Existing intake is already numbered or ambiguous')
        location = metadata.get('intakeFilingLocation', 'intakes') if kind == 'intake' else ('epics' if epic else 'tickets')
        if not isinstance(location, str) or not location:
            fail('Invalid filing location')
        if location.startswith(f'tickets-system/{args.slug}/'):
            location = location[len(f'tickets-system/{args.slug}/'):]
        destination = safe_path(folder, folder / location)
        template_name = 'request-intake-template.md' if kind == 'intake' else ('process-improvement-template.md' if code == 'PI' else ('epic-template.md' if epic else 'ticket-template.md'))
        template = root / 'obsidian-vault' / 'tickets-system' / 'templates' / template_name
        template_meta, template_body = read_note(template)
        id_label = 'Request Intake ID' if kind == 'intake' else ('Epic ID' if epic else 'Ticket ID')
        if len(re.findall(r'(?m)^' + re.escape(id_label) + r':', template_body)) != 1:
            fail(f'Template must contain exactly one {id_label} field')
        evidence = None
        if code == 'PI':
            if not args.evidence:
                fail('PI requires --evidence JSON with sanitized observation fields')
            try:
                evidence = parse_input(Path(args.evidence).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                fail('Cannot read PI evidence JSON')
            required = ('feedback_entry_ids', 'actor_role', 'run_ticket', 'observation', 'impact', 'affected_tool')
            if not isinstance(evidence, dict) or any(not isinstance(evidence.get(k), str) or not evidence[k].strip() or '\n' in evidence[k] or '\r' in evidence[k] or '...' in evidence[k] for k in required):
                fail('PI evidence must contain substantive single-line feedback_entry_ids, actor_role, run_ticket, observation, impact and affected_tool')
            duplicate = consumed & entry_ids(evidence['feedback_entry_ids'])
            if duplicate:
                fail(f'Feedback already filed: {", ".join(sorted(duplicate))}')
            for label, key_name in (('Feedback entry IDs', 'feedback_entry_ids'), ('Actor/role', 'actor_role'), ('Run and ticket', 'run_ticket'), ('Observation', 'observation'), ('Impact', 'impact'), ('Affected instruction or tool', 'affected_tool')):
                template_body, count = re.subn(r'(?m)^([ \t]*- ' + re.escape(label) + r':)[^\n]*', lambda m: m.group(1) + ' ' + evidence[key_name], template_body)
                if count != 1:
                    fail(f'PI template must contain exactly one {label} field')
        if kind == 'intake':
            number = max(metadata.get('nextIntakeNumber', 1), high('R') + 1)
            if 'nextIntakeNumber' not in metadata:
                if 'R' in types:
                    del types['R']
                metadata['nextIntakeNumber'] = high('R') + 1
        else:
            if code == 'PI' and code not in types:
                types[code] = {'name': 'Process Improvement', 'level': 'ticket'}
                if not shared:
                    metadata['nextTicketNumbers'][code] = high(code) + 1
            if shared and 'R' not in types:
                del metadata['nextTicketNumber']
                metadata['nextTicketNumbers'] = {typ: high(typ) + 1 for typ in types}
                shared = False
            if shared:
                number = max(metadata['nextTicketNumber'], max((n for (t, n) in found if t != 'R' or 'R' in types), default=0) + 1)
            else:
                number = max(metadata['nextTicketNumbers'][code], high(code) + 1)
        identifier = f'{key}-{code}-{number:03d}'
        path = existing or destination / f'{identifier}-{slug}.md'
        if not existing and path.exists():
            fail(f'Note already exists: {path}')
        if project.read_bytes() != before:
            fail('Project counters changed during allocation; retry with a fresh inventory')
        if metadata != read_note(project)[0]:
            before = save_project(project, metadata, before)
        if project.read_bytes() != before:
            fail('Project counters changed during allocation; retry with a fresh inventory')
        if existing:
            text = original.decode('utf-8')
            if re.search(r'(?im)^Request Intake ID:', text):
                text = re.sub(r'(?im)^Request Intake ID:[^\n]*', f'Request Intake ID: {identifier}', text, count=1)
            else:
                parts = text.splitlines(keepends=True)
                end = next(i for i in range(1, len(parts)) if parts[i].strip() == '---')
                parts.insert(end + 1, f'Request Intake ID: {identifier}\n')
                text = ''.join(parts)
            replace(existing, text, original)
            path = existing
        else:
            template_meta.update({'status': 'Draft', 'projectKey': key, 'created': date.today().isoformat()})
            template_body = re.sub(r'(?m)^' + id_label + r':[^\n]*', lambda _: f'{id_label}: {identifier}', template_body, count=1)
            template_body = re.sub(r'(?m)^Title:[^\n]*', lambda _: f'Title: {name}', template_body, count=1)
            template_body = re.sub(r'(?m)^Project Note:[^\n]*', lambda _: f'Project Note: [[tickets-system/{args.slug}/project]]', template_body, count=1)
            template_body = re.sub(r'(?im)^([ \t]*(?:- )?Source intake:)[^\n]*', r'\1', template_body, count=1)
            publish(path, render(template_meta, template_body))
        if kind == 'intake':
            metadata['nextIntakeNumber'] = number + 1
        elif shared:
            metadata['nextTicketNumber'] = number + 1
        else:
            metadata['nextTicketNumbers'][code] = number + 1
        try:
            save_project(project, metadata, before)
        except (OSError, Failure) as exc:
            raise Failure('stale_counter', f'Published {path}; counter update failed: {exc}') from exc
        return {'id': identifier, 'path': str(path)}


def intake_create(args):
    return allocate(args, 'intake')


def ticket_create(args):
    return allocate(args, 'ticket')


def register_create(actions, kind):
    action = actions.add_parser('create')
    action.add_argument('slug')
    action.add_argument('name')
    action.add_argument('--authority', required=True)
    action.add_argument('--compatible', action='store_true', required=True)
    action.add_argument('--issued', action='append', default=[])
    if kind == 'intake':
        action.add_argument('--existing')
        action.set_defaults(handler=intake_create)
    else:
        action.add_argument('--type', required=True)
        action.add_argument('--evidence')
        action.set_defaults(handler=ticket_create)
