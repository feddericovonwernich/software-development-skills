"""Turn a synthetic review round of the verifier's tests into one that a checker rules on (ADR-051)."""
import json
from pathlib import Path
from uuid import uuid4

from verification import delivery


def _note(path, fields):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('---\n' + json.dumps(fields) + '\n---\n')
    return str(path)


def host(dispatch, session):
    """The native session record of a launched reviewer or checker."""
    Path(dispatch + '.launch.host.json').write_text(json.dumps(dict(
        id=session, pane='w1:p9', workspace='w1', dispatch_sha256=delivery.digest(dispatch),
        claim_sha256=delivery.digest(dispatch + '.launch.json'))))


def rule(path, items, *, writer='checker-1', attempt=1, session=None, **fields):
    """Pin the rule in a round and add the accepted ruling of its checker. Returns the checker's assignment."""
    review = delivery.note(path)
    folder = Path(path).parent / 'review/checker' / f'attempt-{attempt:02}'
    dispatch = _note(folder / 'dispatch.md', dict(writer=writer, attempt=attempt))
    Path(dispatch + '.launch.json').write_text('{}')
    host(dispatch, session or str(uuid4()))
    outcome = _note(folder / 'verdict.md', dict(dict(
        status='COMPLETE', verdict='RULING', binding=review['binding'], writer=writer,
        items=[dict(dict(untestable=False, data_risk=False, **{'from': []}), **item) for item in items]), **fields))
    row = dict(role='checker', assignment=writer, writer=writer, attempt=attempt, dispatch=dispatch,
               sha256=delivery.digest(dispatch), outcome=outcome, outcome_sha256=delivery.digest(outcome))
    _note(path, dict(review, ruling_rule=2, assignments=[*review['assignments'], row]))
    return row


def republish(path, row, **fields):
    """Replace a seat's accepted original, as if the factory had accepted another one."""
    _note(row['outcome'], dict(delivery.note(row['outcome']), **fields))
    row = dict(row, outcome_sha256=delivery.digest(row['outcome']))
    review = delivery.note(path)
    _note(path, dict(review, assignments=[row if old['dispatch'] == row['dispatch'] else old for old in review['assignments']]))
    return row
