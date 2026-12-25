"""What may the last look say about an open item, which issues must it write, and does it still count? (ADR-052)

The reviews of a ticket leave items open without holding it. One checker looks at them again in the finished product.
Assignment owns the form of its ruling, and GateRound whether it is due and current. These are the rules without a CLI."""
from pathlib import Path
import sys

from support.checked import QUOTED
from support.cli import FACTORY
from support.looks import issue
from support.refusing import Refusing

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib.delivery.assignment import LAST_LOOK, check_last_look, owner_decides, require_assignable, ruling_fields
from factorylib.delivery.gate import check_look_due, current_look, look_status, look_subject, look_waiver, open_items
from factorylib.delivery.ticket import check_blockable


def owed(identity='T1', state='LATER', data_risk=False):
    return {'id': identity, 'state': state, 'from': ['v:F1'], 'data_risk': data_risk}


def said(identity='T1', state='LATER', **changes):
    return dict(dict(id=identity, state=state, title='Empty lists', why=QUOTED, places='a.py:1', fix='Count zero.',
                     data_risk=False, untestable=False, serious=False, **{'from': []}), **changes)


class LastLookDecisionTest(Refusing):
    def look(self, old, new, issues=None):
        old, new = (value if isinstance(value, list) else [value] for value in (old, new))
        return check_last_look(dict(gate=LAST_LOOK, items=old), new,
                               [issue(item['id']) for item in new if item['state'] in ('GAP', 'LATER', 'UNPROVEN')] if issues is None else issues)

    def test_it_can_neither_block_nor_ask(self):
        """A-M1, A-M2, A-M8, O-M1, O-M3."""
        for state in ('BLOCK', 'OWNER'):
            self.assertIn('serious', self.refused('invalid_ruling', self.look, owed(), said(state=state)))
        (item,), _ = self.look(owed(), said(serious=True))
        self.assertTrue(owner_decides(item))

    def test_an_item_ends_only_with_the_quoted_line(self):
        """A-M3, O-M7: what nobody could show stays open."""
        for state in ('CLOSED', 'WRONG'):
            self.refused('invalid_ruling', self.look, owed(), said(state=state, why='It is unlikely.'))
            self.assertEqual(self.look(owed(), said(state=state))[1], [])

    def test_a_gap_that_is_a_mistake_of_the_product_becomes_a_problem(self):
        """N4: and a problem of the product never becomes a missing test. A missing test is not serious."""
        gap = owed(state='GAP')
        (item,), _ = self.look(gap, said(serious=True))
        self.assertEqual((item['state'], item['serious']), ('LATER', True))
        self.look(gap, said(state='GAP'))
        self.refused('invalid_ruling', self.look, gap, said(state='GAP', serious=True))
        self.refused('invalid_ruling', self.look, owed(), said(state='GAP'))

    def test_the_mark_of_private_data_stays_on_an_item_that_stays(self):
        """N3, A2-M4."""
        for state in ('LATER', 'UNPROVEN'):
            (item,), _ = self.look(owed(data_risk=True), said(state=state))
            self.assertTrue(item['data_risk'] and owner_decides(item))

    def test_whether_a_test_could_show_it_is_no_question_here(self):
        """Every measured checker marked its unproven item, and was refused for it."""
        for changes in (dict(untestable=True), dict(untestable=False), dict(fix='No test can show this: the clock decides it.')):
            (item,), _ = self.look(owed(state='GAP'), dict(said(state='UNPROVEN'), **changes))
            self.assertNotIn('untestable', item)

    def test_every_item_gets_a_state_and_nothing_new_enters(self):
        self.refused('ruling_incomplete', self.look, [owed(), owed('T2')], said())
        self.refused('invalid_ruling', self.look, owed(), [said(), said('T2')])

    def test_every_item_that_stays_is_in_exactly_one_issue(self):
        """N5, O-S2: small ones can share one, and a closed one is in none."""
        both, stay = [owed(), owed('T2')], [said(), said('T2')]
        for issues in ([], [issue('T1')]):
            self.refused('ruling_incomplete', self.look, both, stay, issues)
        self.refused('invalid_ruling', self.look, both, stay, [issue('T1', 'T2'), issue('T2')])
        self.refused('invalid_ruling', self.look, both, [said(), said('T2', 'CLOSED')], [issue('T1', 'T2')])
        shared = issue('T1', 'T2')
        for name in ('steps', 'expected', 'actual'):
            del shared[name]
        self.assertEqual(self.look(both, stay, [shared])[1], [shared])
        self.refused('invalid_ruling', self.look, both, stay, [issue('T1', 'T2', impact='')])
        self.refused('invalid_ruling', self.look, owed(), said(), [issue('T1', steps='')])  # One defect is shown by its steps.

    def test_what_the_owner_decides_about_is_alone_in_its_issue(self):
        """A-M7, O-M5."""
        both = [owed(), owed('T2')]
        for mark in (dict(state='UNPROVEN'), dict(serious=True), dict(data_risk=True)):
            stay = [said(), said('T2', **mark)]
            self.assertIn('T2', self.refused('invalid_ruling', self.look, both, stay, [issue('T1', 'T2')]))
            self.look(both, stay, [issue('T1'), issue('T2')])

    def test_only_a_checker_works_on_it_and_only_it_writes_issues(self):
        """A-S1, A-M4: nobody verifies it a second time and nothing is run."""
        for role in ('author', 'fixer', 'verifier', 'contextual-a', 'fresh-b'):
            self.refused('invalid_round', require_assignable, dict(gate=LAST_LOOK, scope='ticket'), role)
        self.refused('invalid_ruling', ruling_fields, dict(gate='tests', scope='ticket', owes=dict(gate='tests', findings=[], items=[])), {}, [],
                     [issue('T1')])

    def test_the_fields_of_a_reviews_ruling_may_be_left_empty_here(self):
        empty = dict(rule='', steps='', expected='', actual='', impact='')
        self.assertEqual(self.look(owed(), said(**empty)), self.look(owed(), said()))
        self.assertIn('steps', self.refused('invalid_ruling', self.look, owed(), said(steps='Count an empty list.')))
        self.assertIn('steps', self.refused('invalid_ruling', self.look, owed(), said(steps=False)))


def decision(revision='c1', **inputs):
    return dict(dict(revision=revision, artifact=[dict(path='a', sha256='1')]), **inputs)


def opened(identity='T1', ruling='r1', state='LATER'):
    return dict(gate='tests', scope='ticket', round='x', order=0, ruling=ruling, carried=False, item=said(identity, state))


class LookIsCurrentDecisionTest(Refusing):
    """A-M9, O-M2, O-S1."""
    final = ('final', 'ticket')

    def test_it_counts_for_the_product_and_the_items_it_ruled_on(self):
        subject = look_subject({self.final: decision()}, [opened()])
        look = dict(subject=subject, sha256='l1')
        self.assertIs(current_look([look], look_subject({self.final: decision()}, [opened()])), look)
        for decisions, items in (({self.final: decision('c2')}, [opened()]), ({self.final: decision()}, [opened(ruling='r2')]),
                                 ({self.final: decision()}, [opened(), opened('T2')])):
            self.assertIsNone(current_look([look], look_subject(decisions, items)))
        # What closure does not compare says nothing about the product.
        self.assertEqual(subject, look_subject({self.final: decision(evidence=['another']), ('architecture', 'ticket'): decision()}, [opened()]))

    def test_it_is_made_once_and_only_when_the_gates_left_something(self):
        look = dict(subject='s', sha256='l1')
        check_look_due([opened()], [look], 'another')
        self.refused('look_not_due', check_look_due, [opened()], [look], 's')
        self.refused('look_not_due', check_look_due, [], [], 's')
        for state in ('BLOCK', 'OWNER'):
            self.refused('look_not_due', check_look_due, [opened(state=state)], [], 's')

    def test_its_ruling_is_each_items_latest_statement(self):
        kept = said(serious=True)
        rows = [dict(round='r', gate='tests', scope='ticket', checked=True, renewed=False, approved=lambda: True, bound=lambda: True,
                     verdicts=[], rulings=[dict(sha256='r1', items=[said(), said('T2')], carried=[])])]
        found = open_items(rows, dict(sha256='l1', round='look', items=[kept, said('T2', 'CLOSED')]))
        self.assertEqual([(entry['item'], entry['ruling'], entry['look']) for entry in found], [(kept, 'l1', 'look')])


def standing(**changes):
    return dict(dict(record='R', round='L', number=1, gate=LAST_LOOK, scope='ticket', mode='full', binding='b', current=True,
                     seats={}, budgets={}, prerequisite=None, retry=None, effects_unknown=False, onRoute=True, asked=[], fix=[]), **changes)


class LookStatusDecisionTest(Refusing):
    def step(self, **changes):
        found = look_status(standing(**changes))
        return found and (found['next']['action'], found['next']['canBlock'])

    def seat(self, state):
        return dict(checker=dict(state=state, assignment='c', attempt=1, dispatch='d'))

    def test_the_next_step_of_a_last_look(self):
        for expected, facts in (
                (('open_round', False), dict(current=False)), (('prepare', False), {}), (('launch', False), dict(seats=self.seat('prepared'))),
                (('await', False), dict(seats=self.seat('active'))), (('accept', False), dict(seats=self.seat('submitted'))),
                (('hold', True), dict(effects_unknown=True)), (None, dict(seats=self.seat('accepted'))),
                # O-M3: a serious problem waits for the owner, and the ticket may stop with that question.
                (('ask', True), dict(seats=self.seat('accepted'), asked=['T1'])),
                (('correct', False), dict(seats=self.seat('accepted'), fix=['T1'], asked=['T2']))):
            with self.subTest(expected=expected):
                self.assertEqual(self.step(**facts), expected)

    def test_a_ticket_can_stop_with_the_question_about_a_serious_problem_and_not_with_a_correction(self):
        """O-M3, A2-M1."""
        accepted = self.seat('accepted')
        check_blockable([], [], lambda: [look_status(standing(seats=accepted, asked=['T1']))], 'May T1 wait?')
        self.refused('review_recovery', check_blockable, [], [], lambda: [look_status(standing(seats=accepted, fix=['T1']))], 'Later')

    def test_the_owner_lets_a_ticket_close_without_it_only_once_its_budget_has_ended(self):
        for status in (None, look_status(standing())):
            self.refused('answer_not_due', look_waiver, status)
        self.assertEqual(look_waiver(dict(round='L', next=dict(action='exhausted'))), dict(kind='look', round='L'))
