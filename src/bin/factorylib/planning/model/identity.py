"""Note identity and links."""
import re

from ...core import Failure

# A canonical planning ID is KEY-TYPE-NNN: its number is ASCII digits, padded to at least three and
# positive. Every surface that reads or checks an intake, ticket or epic ID uses these (ADR-010).
CODE = r'[A-Z][A-Z0-9]*'
NUMBER = r'(?!0+(?![0-9]))[0-9]{3,}'


def planning_id(key=CODE, code=CODE):
    """The pattern of a canonical planning ID of project key and type code (any by default), each a group."""
    return f'({key})-({code})-({NUMBER})'


TICKET_ID = re.compile(planning_id())


def ticket_type(identifier):
    """The type code of a canonical planning ID, or None when identifier is not one."""
    match = TICKET_ID.fullmatch(identifier) if isinstance(identifier, str) else None
    return match[2] if match else None


def filename_id(stem):
    """The note ID a filename carries ('' when none)."""
    filename = re.match(r'^(' + planning_id() + r')(?:-|$)', stem)
    return filename.group(1) if filename else ''


def note_matches(identifier, file_id, body_id, label, path):
    """Whether a note answers to identifier; Failure('conflicting_id') when its filename and body IDs disagree."""
    if file_id == identifier or body_id == identifier:
        if file_id and file_id != body_id and not (label == 'Request Intake ID' and not body_id):
            raise Failure('conflicting_id', f'Filename and body IDs disagree: {path}')
        return True
    return False


def only_note(matches, identifier):
    """The one note that answers to identifier; Failure('ambiguous_id' or 'not_found') otherwise."""
    if len(matches) != 1:
        raise Failure('ambiguous_id' if matches else 'not_found', f'Expected one note for {identifier}, found {len(matches)}')
    return matches[0]


def link_target(value, project, name, directory):
    """The note path, relative to the project directory, that a wiki-link field names; Failure('invalid_link') when it leaves it."""
    match = re.fullmatch(r'\[\[([^\]|#]+)(?:\|[^\]]+)?\]\]', value)
    prefix = f'tickets-system/{project}/' + (f'{directory}/' if directory else '')
    if not match or not match.group(1).startswith(prefix):
        raise Failure('invalid_link', f'{name} must link to a project {directory} note')
    relative = match.group(1)[len(prefix):]
    if not relative or any(part in ('', '.', '..') for part in relative.split('/')):
        raise Failure('invalid_link', f'Invalid {name} link')
    return relative if relative.endswith('.md') else relative + '.md'
