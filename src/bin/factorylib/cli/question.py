"""Publish and answer immutable ticket-wide factory questions."""

from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from .._layout import layout, validation_pass
from .._records import publish, render
from ._ticket_dispatches import _dispatches, _factory_paths, _orchestrator, replacement_provenance
from ._ticket_inspection import inspect_ticket
from ._ticket_ownership import ownership
from ..core import Failure, component, result
from ..delivery.ticket import kept_start, read_brief, read_ticket_dispatch
from ..planning import (
    answer_source_conflicts, binding_sequence, canonical_sequence, check_original, digest, latest_attempt, next_sequence,
    question_entry, replacement_conflicts, require_active_asker, require_answered_questions, require_body,
    require_current_owner, require_earlier_attempt, require_plain_draft, sequence_file,
)
from ..planning.records import read_note
from .evidence import _reject_symlinks


def _context(factory_run, run, ticket, assignment, writer, answering=False):
    component(run)
    component(ticket)
    assignment, writer = component(assignment), component(writer)
    paths, _ = _factory_paths(factory_run, run, ticket)
    entry = question_entry(_dispatches(factory_run, run, ticket), assignment, writer, answering)
    return paths, assignment, writer, entry[0], entry[4]


def _questions(paths):
    directory = Path(paths['record']).parent
    if directory.is_symlink() or not directory.is_dir():
        raise Failure('question_missing', 'Pinned ticket directory is unavailable')
    return directory


@contextmanager
def _locked(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        with validation_pass():
            yield
    finally:
        os.close(descriptor)


def _body(path):
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise Failure('invalid_body', 'Question or answer body must be a regular file')
    try:
        content = source.read_bytes().decode('utf-8')
    except (OSError, UnicodeError):
        raise Failure('invalid_body', 'Question or answer body must be readable UTF-8') from None
    require_body(content)
    return content


def _sequence_files(directory):
    questions, answers = set(), set()
    for path in directory.iterdir():
        match = sequence_file(path.name)
        if not match:
            continue
        if path.is_symlink() or not path.is_file():
            raise Failure('question_corrupt', 'Question directory contains an unsafe or malformed original')
        kind, digits = match
        (questions if kind == 'question' else answers).add(canonical_sequence(digits))
    require_answered_questions(questions, answers)
    return questions, answers


def _publish(path, fields, body):
    text = render(fields, body)
    publish(path, text)
    return digest(text)


def _original(path, kind, expected):
    if path.is_symlink() or not path.is_file():
        raise Failure(f'{kind}_missing', f'{kind.capitalize()} original is missing or unsafe')
    raw = path.read_bytes()
    fields, body = read_note(path, raw=raw)
    check_original(kind, fields, body, expected)
    return fields, hashlib.sha256(raw).hexdigest()


def create(args):
    paths, assignment, writer, attempt, _ = _context(
        args.factory_run, args.run, args.ticket, args.assignment, args.writer)
    require_active_asker(os.environ, attempt, assignment, writer)
    body = _body(args.body)
    body_digest = digest(body)
    directory = _questions(paths)
    with _locked(directory):
        questions, _ = _sequence_files(directory)
        sequence = next_sequence(questions)
        path = directory / f'question-{sequence:02d}.md'
        fields = {'run': args.run, 'ticket': args.ticket, 'assignment': assignment,
                  'attempt': attempt, 'writer': writer, 'sequence': sequence,
                  'status': 'QUESTION', 'question_sha256': body_digest}
        file_digest = _publish(path, fields, body)
    return result({'question': str(path), 'sequence': sequence,
                   'body_sha256': body_digest, 'file_sha256': file_digest},
                  judgment_required=('Assess the question scope, held and independent work, and the authority required for any answer.',))


def answer(args):
    paths, assignment, writer, attempt, question_writer = _context(
        args.factory_run, args.run, args.ticket, args.assignment, args.writer, answering=True)
    directory = _questions(paths)
    body = _body(args.body)
    body_digest = digest(body)
    with _locked(directory):
        question_path = directory / f'question-{args.sequence:02d}.md'
        answer_path = directory / f'answer-{args.sequence:02d}.md'
        if answer_path.is_symlink() or answer_path.exists():
            raise Failure('answer_exists', 'Answer original already exists; never replace it')
        identity = {'run': args.run, 'ticket': args.ticket, 'assignment': assignment,
                    'attempt': attempt, 'sequence': args.sequence}
        _, question_digest = _original(question_path, 'question', {
            **identity, 'writer': question_writer, 'status': 'QUESTION'})
        fields = {**identity, 'writer': writer, 'question': str(question_path),
                  'question_sha256': question_digest, 'answer_sha256': body_digest}
        file_digest = _publish(answer_path, fields, body)
    return result({'answer': str(answer_path), 'sequence': args.sequence,
                   'question_file_sha256': question_digest, 'body_sha256': body_digest, 'file_sha256': file_digest},
                  judgment_required=('Verify answer source and authority; recording an answer does not authorize implementation or establish user confirmation.',))


def _answer_binding(fields, opened, sequence):
    directory = _questions(opened)
    question_path = directory / f'question-{sequence:02d}.md'
    answer_path = directory / f'answer-{sequence:02d}.md'
    identity = {'run': opened['run'], 'ticket': opened['ticket'], 'sequence': sequence}
    question, question_digest = _original(question_path, 'question', {**identity, 'status': 'QUESTION'})
    attempt = question['attempt']
    require_earlier_attempt(fields, attempt)
    # Resolve the selected attempt afresh, including when ownership revalidates history.
    paths = layout('factory', opened['run'], opened['ticket'], opened['factory_run'], '--attempt', attempt)
    source = Path(paths['dispatch'])
    if source.is_symlink() or not source.is_file():
        raise Failure('dispatch_missing', 'Source dispatch for the selected answer is missing or unsafe')
    prior, _ = read_ticket_dispatch(source)
    assignment = component(prior.get('assignment'))
    if (answer_source_conflicts(prior, attempt, opened, paths['outcome'], str(source), question, assignment)
            or question.get('writer') != _orchestrator(prior) or replacement_conflicts(fields, prior, assignment)):
        raise Failure('answer_mismatch', 'Question or replacement identity conflicts with the source dispatch')
    _, answer_digest = _original(answer_path, 'answer', {
        **identity, 'assignment': assignment, 'attempt': attempt, 'writer': prior['writer'],
        'question': str(question_path), 'question_sha256': question_digest})
    return {'sequence': sequence, 'question': str(question_path), 'question_file_sha256': question_digest,
            'answer': str(answer_path), 'answer_file_sha256': answer_digest}


def validate_answer_binding(fields, opened):
    """Recheck retained originals, including historical dispatches after ownership changes."""
    binding = fields.get('answer_binding')
    sequence = binding_sequence(binding)
    if sequence is None or binding != _answer_binding(fields, opened, sequence):
        raise Failure('answer_mismatch', 'Replacement answer binding does not match the pinned originals')


def bind_answer(args):
    opened = layout('open', args.record)
    if not opened['factory_run'] or opened['planning_root'] != str(args.root):
        raise Failure('invalid_layout', 'Bind answers from the pinned factory planning checkout')
    draft = Path(args.dispatch_draft)
    _reject_symlinks(draft, 'Dispatch draft must not use symlinks')
    if not draft.is_file():
        raise Failure('invalid_draft', 'Expected a regular Markdown dispatch draft')
    fields, body = read_ticket_dispatch(draft, raw=draft.read_bytes())
    require_plain_draft(fields, body)
    scope = {key: opened[key] for key in ('factory_run', 'run', 'ticket')}
    with _locked(_questions(opened)):
        attempts = _dispatches(**scope)
        from ._session_names import replacement_owner
        number = max((row[0] for row in attempts), default=0) + 1
        owner = replacement_owner(opened, opened['ticket'], number, attempts)  # ADR-044: the factory names it.
        if any(fields.get(key, owner) != owner for key in ('orchestrator', 'assignment')):
            raise Failure('dispatch_identity', f'The factory names the replacement owner {owner}: '
                          'omit orchestrator and assignment from the draft')
        fields.update(orchestrator=owner, assignment=owner)
        latest = latest_attempt(attempts, fields)
        brief_path = Path(opened['ticket_run'])
        if brief_path.is_symlink():
            raise Failure('invalid_brief', 'Unsafe ticket brief')
        if brief_path.exists():
            brief, _ = read_brief(brief_path)
            require_current_owner(brief, opened, ownership(opened, brief)[-1], latest[0])
        request = SimpleNamespace(**scope, root=args.root, attempt=latest[0] + 1, worktree=opened['worktree'])
        if 'recovery' in latest[2]:
            fields['recovery'] = latest[2]['recovery']
        fields = {**kept_start(latest[2]), **fields, **replacement_provenance(attempts)}
        ticket = inspect_ticket(request, draft_fields=fields)
        path = Path(ticket['dispatch'])
        if any(os.path.lexists(p) for p in (path, str(path) + '.launch.json', ticket['outcome'])):
            raise Failure('dispatch_exists', 'Replacement dispatch, claim or outcome already exists')
        fields['answer_binding'] = _answer_binding(fields, opened, args.sequence)
        file_digest = _publish(path, fields, body)
    return result({'dispatch': str(path), 'file_sha256': file_digest, 'answer_binding': fields['answer_binding'],
                   'orchestrator': owner},
                  judgment_required=('Verify authority and applicability independently; binding an answer does not authorize implementation or transfer ownership.',))


def _sequence(value):
    try:
        sequence = int(value)
    except (TypeError, ValueError):
        raise Failure('invalid_sequence', 'Question sequence must be a positive integer') from None
    if sequence < 1:
        raise Failure('invalid_sequence', 'Question sequence must be a positive integer')
    return sequence


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('create')
    action.add_argument('factory_run')
    action.add_argument('run')
    action.add_argument('ticket')
    action.add_argument('--assignment', required=True)
    action.add_argument('--writer', required=True)
    action.add_argument('--body', required=True)
    action.set_defaults(handler=create)
    action = actions.add_parser('answer')
    action.add_argument('factory_run')
    action.add_argument('run')
    action.add_argument('ticket')
    action.add_argument('sequence', type=_sequence)
    action.add_argument('--assignment', required=True)
    action.add_argument('--writer', required=True)
    action.add_argument('--body', required=True)
    action.set_defaults(handler=answer)
    action = actions.add_parser('bind-answer')
    action.add_argument('record')
    action.add_argument('sequence', type=_sequence)
    action.add_argument('--dispatch-draft', required=True)
    action.set_defaults(handler=bind_answer)
