"""Publish and answer immutable ticket-wide factory questions."""

import fcntl
import hashlib
import os
from pathlib import Path
import re

from ._records import publish, render
from .assignment import _dispatches, _factory_paths
from .core import Failure, component, load_note, result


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


def _locked(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    fcntl.flock(descriptor, fcntl.LOCK_EX)
    return descriptor


def _unlock(descriptor):
    fcntl.flock(descriptor, fcntl.LOCK_UN)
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


def create(args):
    paths, assignment, writer, attempt, _ = _context(
        args.factory_run, args.run, args.ticket, args.assignment, args.writer)
    body = _body(args.body)
    directory = _questions(paths)
    descriptor = _locked(directory)
    try:
        questions, _ = _sequence_files(directory)
        sequence = max(questions, default=0) + 1
        path = directory / f'question-{sequence:02d}.md'
        digest = hashlib.sha256(body.encode('utf-8')).hexdigest()
        publish(path, render({'run': args.run, 'ticket': args.ticket, 'assignment': assignment,
                              'attempt': attempt, 'writer': writer, 'sequence': sequence,
                              'status': 'QUESTION',
                              'question_sha256': digest}, body))
    finally:
        _unlock(descriptor)
    return result({'question': str(path), 'sequence': sequence, 'sha256': digest},
                  judgment_required=('Assess the question scope, held and independent work, and the authority required for any answer.',))


def answer(args):
    paths, assignment, writer, attempt, question_writer = _context(
        args.factory_run, args.run, args.ticket, args.assignment, args.writer, answering=True)
    directory = _questions(paths)
    body = _body(args.body)
    descriptor = _locked(directory)
    try:
        question_path = directory / f'question-{args.sequence:02d}.md'
        answer_path = directory / f'answer-{args.sequence:02d}.md'
        if question_path.is_symlink() or not question_path.is_file():
            raise Failure('question_missing', 'Question original is missing or unsafe')
        if answer_path.is_symlink() or answer_path.exists():
            raise Failure('answer_exists', 'Answer original already exists; never replace it')
        raw_question = question_path.read_bytes()
        question_digest = hashlib.sha256(raw_question).hexdigest()
        question, question_body = load_note(question_path)
        body_digest = hashlib.sha256(question_body.encode('utf-8')).hexdigest()
        identity = {'run': args.run, 'ticket': args.ticket, 'assignment': assignment,
                    'attempt': attempt, 'writer': question_writer, 'sequence': args.sequence}
        if (any(question.get(key) != value for key, value in identity.items()) or
                question.get('question_sha256') != body_digest):
            raise Failure('question_mismatch', 'Question identity or original hash does not match')
        digest = hashlib.sha256(body.encode('utf-8')).hexdigest()
        publish(answer_path, render({'run': args.run, 'ticket': args.ticket,
                                     'assignment': assignment, 'attempt': question.get('attempt'),
                                     'writer': writer, 'sequence': args.sequence,
                                     'question': str(question_path),
                                     'question_sha256': question_digest,
                                     'answer_sha256': digest}, body))
    finally:
        _unlock(descriptor)
    return result({'answer': str(answer_path), 'sequence': args.sequence,
                   'question_sha256': question_digest, 'sha256': digest},
                  judgment_required=('Verify answer source and authority; recording an answer does not authorize implementation or establish user confirmation.',))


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
