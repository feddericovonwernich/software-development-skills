"""The verifier judges a delegate's answers from the originals, without the factory's decision (ADR-053)."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from verification.delegates import delegated

BY = dict(delegate=dict(name='Robin', delegation=1))
RULING = 'a' * 64


class DelegatedAnswersTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        subprocess.run(['git', 'init', '-q', self.root], check=True, timeout=10)
        self.delivery = self.root / 'delivery'
        ticket = self.root / 'vault/demo/tickets/DEM-T-001.md'
        ticket.parent.mkdir(parents=True)
        outcome, link = self.root / 'ruling.md', self.root / 'round.md'
        items = [dict(id='T1', data_risk=False), dict(id='T2', data_risk=True)]
        self.note(outcome, dict(items=items))
        self.note(link, dict(assignments=[dict(role='checker', outcome=str(outcome), outcome_sha256=RULING), dict(role='fresh-b')]))
        self.brief = dict(planning=dict(path=str(ticket)), rounds=[str(link)])
        self.name('items', 'leftovers', 'review-rounds', 'budgets', 'intakes', 'ticket-permissions')

    def note(self, path, fields):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('---\n' + json.dumps(fields) + '\n---\n')

    def event(self, folder, **fields):
        folder.mkdir(parents=True, exist_ok=True)
        number = len(list(folder.glob('event-*'))) + 1
        (folder / f'event-{number:06}.json').write_text(json.dumps(dict(fields, sequence=number)))

    def ledger(self, kind):
        return self.root / '.git/software-factory/v1' / kind / 'demo'

    def name(self, *answers, name='Robin'):
        self.event(self.ledger('delegations'), kind='delegation', name=name, answers=answers)

    def answer(self, kind, approval=BY, **fields):
        self.event(self.delivery / 'owner-answers', kind=kind, approval=approval, **fields)

    def judged(self):
        return delegated(self.brief, self.delivery)

    def test_every_answer_of_a_delegate_that_the_owner_covered_is_found(self):
        self.assertEqual(self.judged(), [])
        self.answer('rounds', rounds=5)
        self.answer('item', ruling=RULING, item='T1')
        self.answer('leftover', ruling=RULING, item='T1')
        self.answer('item', ruling=RULING, item='T2', approval=dict(call='c'))  # The owner's own.
        self.answer('look', approval=dict(call='c'))
        self.event(self.delivery / 'owner-answers', kind='item', ruling=RULING, item='T1', decision=1)
        self.answer('item', ruling=RULING, item='T1', decision=2, approval=dict(delegate=dict(delegation=1)))  # By a delegate's `decide`.
        self.note(self.delivery / 'retries/counts/record-000001.md', dict(disposition='stalled'))
        self.note(self.delivery / 'retries/counts/record-000002.md', dict(disposition='reset', approval=BY))
        self.event(self.ledger('permissions'), kind='grant', approval=BY, tickets=['DEM-T-001'], permissions=['decide'])
        self.event(self.ledger('permissions'), kind='withdrawal', tickets=[], permissions=['decide'])
        self.event(self.ledger('intakes'), kind='confirmation', approvals=[BY, BY])
        self.assertEqual(self.judged(), ['answer 1', 'answer 2', 'answer 3', 'answer 7', 'reset counts', 'permission 1', 'intake confirmation 1',
                                         'intake confirmation 1'])

    def test_an_answer_that_no_delegation_covers_is_refused(self):
        grants = dict(kind='grant', approval=BY)
        for folder, fields in (
                (self.delivery / 'owner-answers', dict(kind='rounds', rounds=6, approval=BY)),
                (self.delivery / 'owner-answers', dict(kind='look', approval=BY)),
                (self.delivery / 'owner-answers', dict(kind='item', ruling=RULING, item='T2', approval=BY)),
                (self.delivery / 'owner-answers', dict(kind='item', ruling=RULING, item='T1', approval=dict(delegate=dict(name='Alex', delegation=1)))),
                (self.delivery / 'owner-answers', dict(kind='item', ruling=RULING, item='T1', approval=dict(delegate=dict(name='Robin', delegation=2)))),
                (self.delivery / 'owner-answers', dict(kind='item', ruling=RULING, item='T1', approval=dict(delegate=dict(delegation=1)))),
                (self.ledger('permissions'), dict(grants, tickets=[], permissions=['push']))):
            with self.subTest(fields=fields):
                self.event(folder, **fields)
                self.assertRaisesRegex(ValueError, 'no delegation of the owner', self.judged)
                next(iter(folder.glob('event-*'))).unlink()

    def test_the_kinds_are_those_the_owner_listed(self):
        self.name('ticket-permissions')
        self.event(self.ledger('permissions'), kind='grant', tickets=['DEM-T-001'], permissions=['decide'],
                   approval=dict(delegate=dict(name='Robin', delegation=2)))
        self.assertRaisesRegex(ValueError, 'permission 1', self.judged)


if __name__ == '__main__':
    unittest.main()
