"""What the owner is asked and what their answers leave, made from fixed data: the texts from before a delegate existed (ADR-053).

`owner_forms.json` holds what the code of that time made. A project without a delegation still gets these, but for the messages
that became neutral, of which one is here: a permission that is not allowed no longer says who took it back.
"""
import json
import sys

from support import ROOT
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _checked, _owner_answers, _reset, permission
from factorylib.delivery.gate import owner_answer
from factorylib.delivery.retry import reset_event
from factorylib.delivery.ticket import decisions_text, recorded
from factorylib.planning import (
    changed_lines, confirmation_answer, confirmation_asks, confirmation_event, form_text, grant_event, permission_answer, permission_state,
)

KEPT = ROOT / 'tests/support/owner_forms.json'
KEY, APPROVAL = 'a' * 64, dict(session='/s.jsonl', call='call-1', result='b' * 64)
VIEW = dict(approval='p', permissions=['commit', 'merge'], checks=['CI/test'])
INTAKES = [dict(id='DEM-R-001', title='Run summary', text='## Scope\n- Local summary\n- Receipts')]
BEFORE = [dict(INTAKES[0], text='## Scope\n- Local summary')]


def grant(tickets=('DEM-T-001',), names=('commit', 'next-ticket'), checks=(), **more):
    return dict(dict(slug='demo', run='run-1', tickets=list(tickets), permissions=list(names), checks=list(checks), branch='planning',
                     intakes={'DEM-T-001': dict(id='DEM-R-001', title='Run summary')}, views=[VIEW, VIEW], launch=[], before=None,
                     record=None), **more)


def question(kind, **subject):
    return dict(subject, kind=kind, run='run-1', ticket='DEM-T-001', gate='tests', scope='ticket', round='/r.md', session='/s.jsonl')


QUESTIONS = dict(
    rounds=question('rounds', rounds=2, count=5, allowed=5),
    item=question('item', ruling='c' * 64, item='T1', title='Zero', question='Is zero shown?', answer='Yes, as 0.'),
    leftover=question('leftover', ruling='c' * 64, item='T2', state='UNPROVEN', title='Slow', question='It may be slow.', goes='issue',
                      repository='github.com/a/b', public=True, merged='d' * 40, differences=['x.py'], text=['It is slow', 'Steps\n\nOne']),
    look=question('look'))
RESET = dict(ticket='DEM-T-001', prerequisite='counts', step='code', run='run-1', ticket_attempt=1, stalls=3, reason='It < stalled',
             plan='Stream it', round=2, assignment='fixer', attempt=4, blocked_outcome_sha256='e' * 64)


def made():
    granted = grant_event(grant(), 1, KEY, APPROVAL)
    project = grant_event(grant((), ('commit', 'merge'), ('CI/test',)), 1, 'p', APPROVAL)
    confirmed = confirmation_event(dict(run='run-1', intakes=BEFORE), 1, KEY, [APPROVAL])
    changes = changed_lines([confirmed], INTAKES)
    decisions = recorded([], 'Show zero?', 'docs/adr.md', 'dem-t-001-owner-1', 1)
    answers = {kind: owner_answer(data, 1, KEY, APPROVAL) for kind, data in QUESTIONS.items()}
    return {
        'form of a ticket': permission._form(permission_state([project]), grant(), KEY),
        'form of a project': permission._form(permission_state([]), grant((), ('commit', 'merge'), ('CI/test',)), KEY),
        'event of a grant': granted,
        **{f'form of {kind}': _owner_answers._form(data, KEY) for kind, data in QUESTIONS.items()},
        'events of answers': answers,
        'form of a reset': _reset._form(RESET, KEY),
        'event of a reset': reset_event(RESET, 5, KEY, APPROVAL),
        **{f'pages of an intake, {name}': confirmation_asks(form_text(INTAKES, seen), 'demo', KEY, plain=plain, limit=1900, changes=seen)
           for name, plain, seen in (('new', False, {}), ('changed', False, changes), ('changed, plain', True, changes))},
        'event of an intake': confirmed,
        'answers about an intake': [confirmation_answer([confirmed], 'demo', 'DEM-R-001', row['text']) for row in (*BEFORE, *INTAKES)],
        'answers about permissions': [
            permission_answer(name, permission_state([event]), VIEW, VIEW, ticket=ticket, run=run)
            for name, event, ticket, run in (('commit', granted, 'DEM-T-001', 'run-1'), ('commit', granted, 'DEM-T-001', 'run-2'),
                                             ('merge', project, None, None), ('push', project, 'DEM-T-001', 'run-1'))],
        'decisions of the factory': decisions_text(decisions),
        'answers for the checker': _checked.answers_text(
            [dict(answers['item'], question=dict(title='Zero', why='Is zero shown?')),
             dict(item='T3', question=dict(title='One', why='And one?'), answer='Yes', adr='docs/adr.md', decision=1)]),
    }


def as_kept():
    return json.loads(json.dumps(made()))
