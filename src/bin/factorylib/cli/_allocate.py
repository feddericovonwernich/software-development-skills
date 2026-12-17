"""Serialized, authoritative allocation of project intake and ticket IDs."""

from contextlib import contextmanager
from datetime import date
import fcntl
import json
import os
from pathlib import Path
import tempfile

import yaml

from ..core import Failure, component, parse_input
from ..planning import (
    IssuedIds, advance_counter, allocate_number, allocation_type, filed_feedback, filing_location, fill_pi_evidence,
    inventory_filename_id, inventory_note_id, issued_id, new_note_body, note_slug, note_template, number_intake,
    policies_support_numbering, require_pi_evidence, require_single_label, require_unfiled, require_unnumbered_intake,
    validate_project,
)
from ..planning.records import parse_metadata, read_note
from .project import project_dir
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
    validate_project(actual)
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
    ids = IssuedIds(key, shared, managed_r)
    consumed = set()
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
            file_id = inventory_filename_id(key, path.stem, path)
            try:
                text = path.read_text(encoding='utf-8')
            except (OSError, UnicodeError) as exc:
                fail(f'Cannot inventory {path}: {exc}')
            identifier, code = inventory_note_id(key, file_id, text, types, path)
            if identifier:
                ids.add(identifier, path)
                if code == 'PI':
                    for value in filed_feedback(text):
                        consumed.update(entry_ids(value))
    for identifier in issued:
        ids.add(identifier, 'external', external=True)
    return ids.found, consumed


def allocate(args, kind):
    root = Path(args.root)
    if Path(args.authority).resolve() != root or not args.compatible:
        fail('Authority must designate this checkout and --compatible must attest complete compatible inventory')
    folder = project_dir(root, args.slug)
    name = args.name.strip()
    slug = note_slug(name)
    project = safe_path(folder, folder / 'project.md')
    with locked(folder):
        before = project.read_bytes()
        metadata, body = read_note(project)
        key = validate_project(metadata)
        policy = folder.parent
        try:
            ticket_rules = (policy / 'TICKETS-CONSTITUTION.md').read_text(encoding='utf-8')
            requirement_rules = (policy / 'REQUIREMENTS-CONSTITUTION.md').read_text(encoding='utf-8')
        except (OSError, UnicodeError) as exc:
            fail(f'Cannot read governing policies: {exc}')
        if not policies_support_numbering(ticket_rules, requirement_rules):
            fail('Governing policies do not support per-type tickets and separate intake numbering')
        types = metadata['ticketTypes']
        shared = 'nextTicketNumber' in metadata
        found, consumed = inventory(folder, key, args.issued, shared, 'R' in types, types)
        code = 'R' if kind == 'intake' else component(args.type)
        epic = allocation_type(kind, code, types)
        existing = None
        if kind == 'intake' and args.existing:
            existing = safe_path(folder, Path(args.existing) if Path(args.existing).is_absolute() else root / args.existing)
            original = existing.read_bytes()
            old_meta, old_body = read_note(existing)
            require_unnumbered_intake(old_meta, old_body, existing.stem, key)
        destination = safe_path(folder, folder / filing_location(kind, epic, metadata, args.slug))
        template_name, id_label = note_template(kind, code, epic)
        template = root / 'obsidian-vault' / 'tickets-system' / 'templates' / template_name
        template_meta, template_body = read_note(template)
        require_single_label(template_body, id_label)
        evidence = None
        if code == 'PI':
            if not args.evidence:
                fail('PI requires --evidence JSON with sanitized observation fields')
            try:
                evidence = parse_input(Path(args.evidence).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                fail('Cannot read PI evidence JSON')
            require_pi_evidence(evidence)
            require_unfiled(consumed, entry_ids(evidence['feedback_entry_ids']))
            template_body = fill_pi_evidence(template_body, evidence)
        number, metadata, shared = allocate_number(kind, code, metadata, found)
        identifier = issued_id(key, code, number)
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
            replace(existing, number_intake(original.decode('utf-8'), identifier), original)
            path = existing
        else:
            template_meta.update({'status': 'Draft', 'projectKey': key, 'created': date.today().isoformat()})
            publish(path, render(template_meta, new_note_body(template_body, id_label, identifier, name, args.slug)))
        metadata = advance_counter(metadata, kind, code, shared, number)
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
