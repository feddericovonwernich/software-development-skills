"""Publish and answer immutable ticket-wide factory questions."""

from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import re
from types import SimpleNamespace

from .._layout import layout, validation_pass
from .._records import publish, render
from .assignment import _dispatches, _factory_paths, _orchestrator, inspect_ticket, ownership
from ..core import Failure, component, result
from ..delivery.ticket import read_brief, read_ticket_dispatch
from ..planning.records import read_note
from .evidence import _reject_symlinks


def _context(factory_run, run, ticket, assignment, writer, answering=False):
    component(run)
    component(ticket)
    assignment, writer = component(assignment), component(writer)
    paths, _ = _factory_paths(factory_run, run, ticket)
    matches = [entry for entry in _dispatches(factory_run, run, ticket)
               if entry[3] == assignment]
    if not matches:
        raise Failure('assignment_missing', 'No pinned ticket dispatch matches the assignment')
    if len(matches) != 1:
        raise Failure('assignment_ambiguous', 'Assignment appears in multiple ticket attempts')
    entry = matches[0]
    expected_writer = entry[2].get('writer') if answering else entry[4]
    if expected_writer != writer:
        raise Failure('writer_mismatch', 'Writer does not match this question operation')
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
    if not content.strip():
        raise Failure('invalid_body', 'Question or answer body must not be empty')
    return content


def _sequence_files(directory):
    questions, answers = set(), set()
    for path in directory.iterdir():
        match = re.fullmatch(r'(question|answer)-([0-9]+)[.]md', path.name)
        if not match:
            continue
        if path.is_symlink() or not path.is_file():
            raise Failure('question_corrupt', 'Question directory contains an unsafe or malformed original')
        sequence = int(match.group(2))
        if sequence < 1 or f'{sequence:02d}' != match.group(2):
            raise Failure('question_corrupt', 'Question sequence filename is not canonical')
        (questions if match.group(1) == 'question' else answers).add(sequence)
    if not answers <= questions:
        raise Failure('question_corrupt', 'Answer original has no matching question')
    return questions, answers


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _publish(path, fields, body):
    text = render(fields, body)
    publish(path, text)
    return _digest(text)


def _original(path, kind, expected):
    if path.is_symlink() or not path.is_file():
        raise Failure(f'{kind}_missing', f'{kind.capitalize()} original is missing or unsafe')
    raw = path.read_bytes()
    fields, body = read_note(path, raw=raw)
    if (type(fields.get('attempt')) is not int or type(fields.get('sequence')) is not int
            or any(fields.get(key) != value for key, value in expected.items())
            or not body.strip() or fields.get(f'{kind}_sha256') != _digest(body)):
        raise Failure(f'{kind}_mismatch', f'{kind.capitalize()} identity or original hash does not match')
    return fields, hashlib.sha256(raw).hexdigest()


def create(args):
    paths, assignment, writer, attempt, _ = _context(
        args.factory_run, args.run, args.ticket, args.assignment, args.writer)
    if os.environ.get('SOFTWARE_FACTORY_COMPONENT') == 'ticket_orchestrator' and (
            str(attempt) != os.environ.get('SOFTWARE_FACTORY_ATTEMPT', '1')
            or assignment != os.environ.get('SOFTWARE_FACTORY_ASSIGNMENT_ID')
            or writer != os.environ.get('SOFTWARE_FACTORY_WORKER_NAME')):
        raise Failure('dispatch_identity', 'Use the active ticket assignment, attempt and writer')
    body = _body(args.body)
    digest = _digest(body)
    directory = _questions(paths)
    with _locked(directory):
        questions, _ = _sequence_files(directory)
        sequence = max(questions, default=0) + 1
        path = directory / f'question-{sequence:02d}.md'
        fields = {'run': args.run, 'ticket': args.ticket, 'assignment': assignment,
                  'attempt': attempt, 'writer': writer, 'sequence': sequence,
                  'status': 'QUESTION', 'question_sha256': digest}
        file_digest = _publish(path, fields, body)
    return result({'question': str(path), 'sequence': sequence,
                   'body_sha256': digest, 'file_sha256': file_digest},
                  judgment_required=('Assess the question scope, held and independent work, and the authority required for any answer.',))


def answer(args):
    paths, assignment, writer, attempt, question_writer = _context(
        args.factory_run, args.run, args.ticket, args.assignment, args.writer, answering=True)
    directory = _questions(paths)
    body = _body(args.body)
    digest = _digest(body)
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
                  'question_sha256': question_digest, 'answer_sha256': digest}
        file_digest = _publish(answer_path, fields, body)
    return result({'answer': str(answer_path), 'sequence': args.sequence,
                   'question_file_sha256': question_digest, 'body_sha256': digest, 'file_sha256': file_digest},
                  judgment_required=('Verify answer source and authority; recording an answer does not authorize implementation or establish user confirmation.',))


def _answer_binding(fields, opened, sequence):
    directory = _questions(opened)
    question_path = directory / f'question-{sequence:02d}.md'
    answer_path = directory / f'answer-{sequence:02d}.md'
    identity = {'run': opened['run'], 'ticket': opened['ticket'], 'sequence': sequence}
    question, question_digest = _original(question_path, 'question', {**identity, 'status': 'QUESTION'})
    attempt = question['attempt']
    if type(fields.get('attempt')) is not int or not 0 < attempt < fields['attempt']:
        raise Failure('answer_mismatch', 'Answer must come from an earlier ticket attempt')
    # Resolve the selected attempt afresh, including when ownership revalidates history.
    paths = layout('factory', opened['run'], opened['ticket'], opened['factory_run'], '--attempt', attempt)
    source = Path(paths['dispatch'])
    if source.is_symlink() or not source.is_file():
        raise Failure('dispatch_missing', 'Source dispatch for the selected answer is missing or unsafe')
    prior, _ = read_ticket_dispatch(source)
    assignment = component(prior.get('assignment'))
    if (type(prior.get('attempt')) is not int or prior['attempt'] != attempt
            or any(prior.get(key) != opened[key] for key in ('run', 'ticket', 'factory_run', 'record'))
            or prior.get('outcome') != paths['outcome'] or prior.get('dispatch', str(source)) != str(source)
            or question.get('assignment') != assignment or question.get('writer') != _orchestrator(prior)
            or fields.get('assignment') == assignment or fields.get('writer') != prior['writer']):
        raise Failure('answer_mismatch', 'Question or replacement identity conflicts with the source dispatch')
    _, answer_digest = _original(answer_path, 'answer', {
        **identity, 'assignment': assignment, 'attempt': attempt, 'writer': prior['writer'],
        'question': str(question_path), 'question_sha256': question_digest})
    return {'sequence': sequence, 'question': str(question_path), 'question_file_sha256': question_digest,
            'answer': str(answer_path), 'answer_file_sha256': answer_digest}


def validate_answer_binding(fields, opened):
    """Recheck retained originals, including historical dispatches after ownership changes."""
    binding = fields.get('answer_binding')
    sequence = binding.get('sequence') if isinstance(binding, dict) else None
    if type(sequence) is not int or sequence < 1 or binding != _answer_binding(fields, opened, sequence):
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
    if not body.strip() or fields.keys() & {'answer_binding', 'answer_sha256', 'answer_file_sha256',
                                           'question_sha256', 'question_file_sha256'}:
        raise Failure('invalid_draft', 'Supply assignment instructions without manual answer bindings or digests')
    scope = {key: opened[key] for key in ('factory_run', 'run', 'ticket')}
    with _locked(_questions(opened)):
        attempts = _dispatches(**scope)
        latest = max(attempts, key=lambda row: row[0], default=None)
        if (not latest or fields.get('attempt') != latest[0] + 1
                or fields.get('orchestrator') == latest[4]
                or any(fields.get('assignment') == row[3] for row in attempts)):
            raise Failure('dispatch_identity', 'Expected a new assignment and orchestrator on the next attempt')
        brief_path = Path(opened['ticket_run'])
        if brief_path.is_symlink():
            raise Failure('invalid_brief', 'Unsafe ticket brief')
        if brief_path.exists():
            brief, _ = read_brief(brief_path)
            owner = ownership(opened, brief)[-1]
            if (any(brief.get(key) != opened[key] for key in ('record', 'run', 'ticket'))
                    or owner.get('attempt', latest[0]) != latest[0]):
                raise Failure('dispatch_identity', 'The latest assignment does not match the pinned brief')
        request = SimpleNamespace(**scope, root=args.root, attempt=latest[0] + 1, worktree=opened['worktree'])
        if 'recovery' in latest[2]:
            fields['recovery'] = latest[2]['recovery']
        ticket = inspect_ticket(request, draft_fields=fields)
        path = Path(ticket['dispatch'])
        if any(os.path.lexists(p) for p in (path, str(path) + '.launch.json', ticket['outcome'])):
            raise Failure('dispatch_exists', 'Replacement dispatch, claim or outcome already exists')
        fields['answer_binding'] = _answer_binding(fields, opened, args.sequence)
        file_digest = _publish(path, fields, body)
    return result({'dispatch': str(path), 'file_sha256': file_digest, 'answer_binding': fields['answer_binding']},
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
