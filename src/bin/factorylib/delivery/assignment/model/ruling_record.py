"""What a ruling publishes, of a round's checker or of the last look, and whether a record is one (ADR-051, ADR-052). Pure."""
from ....core import Failure
from .dispatch import SHA256
from .last_look import check_last_look
from .rulings import RULING, check_ruling
from .vocabulary import LAST_LOOK


def ruling_fields(dispatch, identity, items, issues=None):
    """The fields a ruling publishes: the assignment's identity, its items, and which of them another decision owns. The last
    look also writes the issues for the items that stay; no other ruling does."""
    owes, fields = dispatch['owes'], dict(identity, verdict=RULING, status='COMPLETE', evidence=[])
    if owes['gate'] == LAST_LOOK:
        items, issues = check_last_look(owes, items, issues)
        return dict(fields, items=items, carried=[], issues=issues)
    if issues is not None and issues != []:
        raise Failure('invalid_ruling', 'Only the last look writes issues: put what they need into the items')
    return dict(fields, items=check_ruling(owes, items), carried=[item['id'] for item in owes['carried']])


def check_ruling_record(metadata, body, dispatch):
    """Refuse a ruling that is not exactly what its own dispatch asked for."""
    if (not body.strip() or metadata.get('verdict') != RULING or metadata.get('status') != 'COMPLETE'
            or metadata.get('evidence') != [] or not isinstance(metadata.get('binding'), str)
            or not SHA256.fullmatch(metadata['binding']) or 'owes' not in dispatch):
        raise Failure('invalid_verdict', 'A ruling has a body, its assigned binding and the items its dispatch owes')
    if metadata != dict(metadata, **ruling_fields(dispatch, {}, metadata.get('items'), metadata.get('issues'))):
        raise Failure('invalid_verdict', 'A ruling keeps its items in the form its publication gave them')
