"""Questions."""
import hashlib
import re

from ...core import Failure


def question_entry(entries, assignment, writer, answering=False):
    """The pinned ticket dispatch of a question operation, whose writer must match; Failure otherwise.

    entries are (attempt, path, fields, assignment, orchestrator) rows of the ticket's dispatches.
    """
    matches = [entry for entry in entries if entry[3] == assignment]
    if not matches:
        raise Failure('assignment_missing', 'No pinned ticket dispatch matches the assignment')
    if len(matches) != 1:
        raise Failure('assignment_ambiguous', 'Assignment appears in multiple ticket attempts')
    entry = matches[0]
    expected_writer = entry[2].get('writer') if answering else entry[4]
    if expected_writer != writer:
        raise Failure('writer_mismatch', 'Writer does not match this question operation')
    return entry


def require_active_asker(environment, attempt, assignment, writer):
    """Whether a ticket orchestrator asks as its active assignment, attempt and writer; Failure('dispatch_identity') otherwise."""
    if environment.get('SOFTWARE_FACTORY_COMPONENT') == 'ticket_orchestrator' and (
            str(attempt) != environment.get('SOFTWARE_FACTORY_ATTEMPT', '1')
            or assignment != environment.get('SOFTWARE_FACTORY_ASSIGNMENT_ID')
            or writer != environment.get('SOFTWARE_FACTORY_WORKER_NAME')):
        raise Failure('dispatch_identity', 'Use the active ticket assignment, attempt and writer')


def require_body(content):
    """Whether a question or answer body says something; Failure('invalid_body') otherwise."""
    if not content.strip():
        raise Failure('invalid_body', 'Question or answer body must not be empty')


def sequence_file(name):
    """The (kind, digits) of a question or answer original's filename, or None for other files."""
    match = re.fullmatch(r'(question|answer)-([0-9]+)[.]md', name)
    return (match.group(1), match.group(2)) if match else None


def canonical_sequence(digits):
    """The sequence a question filename's digits name; Failure('question_corrupt') when they are not canonical."""
    sequence = int(digits)
    if sequence < 1 or f'{sequence:02d}' != digits:
        raise Failure('question_corrupt', 'Question sequence filename is not canonical')
    return sequence


def require_answered_questions(questions, answers):
    """Whether every answer original has its question; Failure('question_corrupt') otherwise."""
    if not answers <= questions:
        raise Failure('question_corrupt', 'Answer original has no matching question')


def next_sequence(questions):
    """The sequence the next question takes."""
    return max(questions, default=0) + 1


def digest(text):
    """The SHA-256 of a text, as questions and answers record their bodies."""
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def check_original(kind, fields, body, expected):
    """Whether a question or answer original has the expected identity and its recorded body hash; Failure('<kind>_mismatch') otherwise."""
    if (type(fields.get('attempt')) is not int or type(fields.get('sequence')) is not int
            or any(fields.get(key) != value for key, value in expected.items())
            or not body.strip() or fields.get(f'{kind}_sha256') != digest(body)):
        raise Failure(f'{kind}_mismatch', f'{kind.capitalize()} identity or original hash does not match')


def require_earlier_attempt(fields, attempt):
    """Whether a bound answer comes from an attempt before the replacement's; Failure('answer_mismatch') otherwise."""
    if type(fields.get('attempt')) is not int or not 0 < attempt < fields['attempt']:
        raise Failure('answer_mismatch', 'Answer must come from an earlier ticket attempt')


def answer_source_conflicts(prior, attempt, opened, outcome, source, question, assignment):
    """Whether the dispatch an answer came from conflicts with the pin, its paths or its question."""
    return (type(prior.get('attempt')) is not int or prior['attempt'] != attempt
            or any(prior.get(key) != opened[key] for key in ('run', 'ticket', 'factory_run', 'record'))
            or prior.get('outcome') != outcome or prior.get('dispatch', source) != source
            or question.get('assignment') != assignment)


def replacement_conflicts(fields, prior, assignment):
    """Whether a replacement dispatch reuses the answer's assignment or changes its writer."""
    return fields.get('assignment') == assignment or fields.get('writer') != prior['writer']


def binding_sequence(binding):
    """The question sequence an answer binding names, or None when it names none."""
    sequence = binding.get('sequence') if isinstance(binding, dict) else None
    return sequence if type(sequence) is int and sequence >= 1 else None


ANSWER_BINDING_FIELDS = {'answer_binding', 'answer_sha256', 'answer_file_sha256', 'question_sha256', 'question_file_sha256'}


def require_plain_draft(fields, body):
    """Whether a dispatch draft has instructions and no hand-written answer binding; Failure('invalid_draft') otherwise."""
    if not body.strip() or fields.keys() & ANSWER_BINDING_FIELDS:
        raise Failure('invalid_draft', 'Supply assignment instructions without manual answer bindings or digests')


def latest_attempt(attempts, fields):
    """The latest ticket dispatch, which a draft must follow with a new assignment and orchestrator; Failure('dispatch_identity') otherwise."""
    latest = max(attempts, key=lambda row: row[0], default=None)
    if (not latest or fields.get('attempt') != latest[0] + 1
            or fields.get('orchestrator') == latest[4]
            or any(fields.get('assignment') == row[3] for row in attempts)):
        raise Failure('dispatch_identity', 'Expected a new assignment and orchestrator on the next attempt')
    return latest


def require_current_owner(brief, opened, owner, attempt):
    """Whether the pinned brief's latest owner is the latest attempt's; Failure('dispatch_identity') otherwise."""
    if (any(brief.get(key) != opened[key] for key in ('record', 'run', 'ticket'))
            or owner.get('attempt', attempt) != attempt):
        raise Failure('dispatch_identity', 'The latest assignment does not match the pinned brief')
