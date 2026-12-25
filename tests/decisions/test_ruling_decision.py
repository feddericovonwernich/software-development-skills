"""What must a checker's ruling answer, and what may it say? (ADR-051)

A reviewer's finding used to live in prose, so a disagreement between two reviewers was settled by a third text that
could forget one. A verdict of a checked round now names its findings, the checker's dispatch lists what the ruling
owes a state, and one rule, check_ruling, refuses a ruling that leaves anything out or drops a claim without a reason
that somebody else can check.
"""
from pathlib import Path
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib.core import Failure
from factorylib.delivery.assignment import check_findings, check_ruling, finding_ref, short_ref

A, B = 'a' * 64, 'b' * 64


def owes(gate='tests', prefix='T1-', findings=(), items=(), carried=(), answered=()):
    return dict(gate=gate, prefix=prefix, findings=[dict(ref=ref, data_risk=risk) for ref, risk in findings],
                items=[{'state': 'BLOCK', 'data_risk': False, 'from': [], **item} for item in items],
                carried=[dict(dict(data_risk=False), **item) for item in carried], answered=list(answered))


def item(identity, state, *sources, **more):
    given = {'id': identity, 'state': state, 'title': 'Order', 'why': 'R04 says "newest first"', 'places': 'plan.md:3',
             'fix': 'Show the order', 'from': list(sources), **more}
    return {key: value for key, value in given.items() if value is not None}


class RulingDecisionTest(unittest.TestCase):
    def refused(self, code, call, *args, says=''):
        with self.assertRaises(Failure) as caught:
            call(*args)
        self.assertEqual(caught.exception.code, code, caught.exception)
        self.assertIn(says, str(caught.exception))

    def test_a_verdict_of_a_checked_round_names_its_findings(self):
        finding = dict(id='F1', mark='now', title='Order', why='No test fails on oldest first')
        self.assertEqual(check_findings('REQUEST_CHANGES', [finding]),
                         [dict(finding, places='', data_risk=False)])
        self.assertEqual(check_findings('APPROVED', []), [])
        for verdict in ('REQUEST_CHANGES', 'BLOCKED'):
            self.refused('findings_required', check_findings, verdict, [])
        self.refused('findings_conflict', check_findings, 'APPROVED', [finding])
        self.refused('invalid_findings', check_findings, 'BLOCKED', [finding, finding], says='twice')
        for broken in (dict(finding, mark='soon'), dict(finding, id='1'), dict(finding, why=' '),
                       dict(finding, severity='high'), dict(finding, data_risk='yes'), 'F1'):
            with self.subTest(broken=broken):
                self.refused('invalid_findings', check_findings, 'REQUEST_CHANGES', [broken])

    def test_a_finding_is_named_by_its_verdict_and_its_own_id(self):
        # A4: two reviewers both number their findings from F1, and a replaced attempt does so again.
        self.assertNotEqual(finding_ref(A, 'F1'), finding_ref(B, 'F1'))
        self.assertEqual(short_ref(finding_ref(A, 'F1')), 'a' * 12 + ':F1')
        self.assertEqual(short_ref(finding_ref(A)), 'a' * 12)  # N9: a rejection from before findings had ids.

    def test_an_empty_field_of_the_other_kind_of_ruling_says_nothing(self):
        """A harness that fills in every optional field sends it, although only the last look says what is serious."""
        plain = check_ruling(owes(items=[dict(id='T1-1')]), [item('T1-1', 'BLOCK')])
        self.assertEqual(check_ruling(owes(items=[dict(id='T1-1')]), [item('T1-1', 'BLOCK', serious=False)]), plain)
        for more in (dict(serious=True), dict(serious=0), dict(serious=[]), dict(serious=''), dict(severity='')):
            with self.subTest(more=more):
                self.refused('invalid_ruling', check_ruling, owes(items=[dict(id='T1-1')]), [item('T1-1', 'BLOCK', **more)], says='unknown')

    def test_a_finding_has_no_fields_of_a_ruling(self):
        for more in (dict(serious=False), dict(untestable=False), dict(steps='')):
            with self.subTest(more=more):
                entry = dict(id='F1', mark='later', title='A', why='B', places='c.py:1', data_risk=False)
                self.assertEqual(len(check_findings('APPROVED', [entry])), 1)
                self.refused('invalid_findings', check_findings, 'APPROVED', [dict(entry, **more)], says='unknown')

    def test_every_finding_and_every_item_gets_a_state(self):
        owed = owes(findings=[(finding_ref(A, 'F1'), False), (finding_ref(B, 'F1'), False)],
                    items=[dict(id='T1-1', state='CLOSED')], carried=[dict(id='P1')])
        first = item('T1-2', 'BLOCK', short_ref(finding_ref(A, 'F1')))
        self.refused('ruling_incomplete', check_ruling, owed, [first], says='b' * 12 + ':F1, T1-1, P1')
        # C5: a CLOSED item is owed again. C4: so is a gap of the plan.
        found = check_ruling(owed, [dict(first, **{'from': [short_ref(finding_ref(A, 'F1')), finding_ref(B, 'F1')]}),
                                    item('T1-1', 'CLOSED'), item('P1', 'GAP')])
        self.assertEqual(found[0]['from'], [finding_ref(A, 'F1'), finding_ref(B, 'F1')])
        # A finding a ruling does not owe is a mistake, not a source.
        self.refused('invalid_ruling', check_ruling, owes(), [item('T1-1', 'BLOCK', 'c' * 12 + ':F9')], says='does not owe')

    def test_a_restated_item_keeps_what_it_was_made_from(self):
        ref = finding_ref(A, 'F1')
        owed = owes(items=[{'id': 'T1-1', 'from': [ref]}])
        self.assertEqual(check_ruling(owed, [item('T1-1', 'CLOSED')])[0]['from'], [ref])

    def test_new_ids_are_unique_in_the_ticket(self):
        self.assertEqual(check_ruling(owes(), [item('T1-1', 'BLOCK')])[0]['id'], 'T1-1')
        for identity in ('T2-1', 'P1', 'T1-0', 'T1-x'):
            self.refused('invalid_ruling', check_ruling, owes(), [item(identity, 'BLOCK')], says='T1-1')

    def test_no_claim_is_dropped_without_a_reason_somebody_can_check(self):
        for state in ('WRONG', 'CLOSED'):
            for lacking in (dict(why='It is covered'), dict(places=None)):
                self.refused('invalid_ruling', check_ruling, owes(), [item('T1-1', state, **lacking)], says='quote')
        self.refused('invalid_ruling', check_ruling, owes(), [item('T1-1', 'UNPROVEN', fix=None)], says='check')
        for state in ('BLOCK', 'GAP'):
            self.refused('invalid_ruling', check_ruling, owes(), [item('T1-1', state, fix=None)], says='resolve')
        self.refused('invalid_ruling', check_ruling, owes(), [item('T1-1', 'DROP')], says='state must be')

    def test_a_code_review_has_no_gaps(self):
        """N4: a missing test of the code decision blocks or is left for later; there is no later test review."""
        self.refused('invalid_ruling', check_ruling, owes('code', 'C'), [item('C1', 'GAP')], says='no gaps')

    def test_a_risk_to_data_is_never_deferred_and_never_lost_in_a_merge(self):
        risky, plain = finding_ref(A, 'F1'), finding_ref(A, 'F2')
        owed = owes(findings=[(risky, True), (plain, False)])
        for state in ('LATER', 'UNPROVEN'):
            self.refused('invalid_ruling', check_ruling, owed, [item('T1-1', state, risky, plain)], says='private data')
        self.assertTrue(check_ruling(owed, [item('T1-1', 'BLOCK', risky, plain)])[0]['data_risk'])
        # Restated, it keeps the risk whatever the checker writes.
        owed = owes(items=[dict(id='T1-1', data_risk=True)])
        self.refused('invalid_ruling', check_ruling, owed, [item('T1-1', 'LATER', data_risk=False)], says='private data')

    def test_a_gap_no_test_can_show_says_why(self):
        reason = 'No test can show this: the clock is the machine\'s'
        self.assertTrue(check_ruling(owes(), [item('T1-1', 'GAP', fix=reason, untestable=True)])[0]['untestable'])
        for broken in (dict(untestable=True), dict(fix=reason), dict(fix='No test can show this: ', untestable=True)):
            self.refused('invalid_ruling', check_ruling, owes(), [item('T1-1', 'GAP', **broken)])
        self.refused('invalid_ruling', check_ruling, owes(), [item('T1-1', 'BLOCK', fix=reason, untestable=True)])

    def test_a_carried_gap_records_only_whether_the_mistake_is_there(self):
        # D2: the code review says the mistake is absent, or gives it an item of its own; it never decides the gap.
        owed = owes('code', 'C', carried=[dict(id='T3')])
        self.assertEqual([entry['id'] for entry in check_ruling(owed, [item('T3', 'CLOSED')])], ['T3'])
        self.assertEqual(check_ruling(owed, [item('C1', 'BLOCK', 'T3')])[0]['from'], ['T3'])
        self.refused('invalid_ruling', check_ruling, owed, [item('T3', 'BLOCK')], says='item of its own')
        self.refused('ruling_incomplete', check_ruling, owed, [], says='T3')
        self.refused('invalid_ruling', check_ruling, owes(carried=[dict(id='P1')]), [item('P1', 'LATER')], says='CLOSED')

    def test_an_item_that_asks_for_nothing_now_does_not_take_a_carried_gap_away(self):
        for owed, name, takes in ((owes('code', 'C', carried=[dict(id='T3')]), 'C1', ('BLOCK',)),
                                  (owes(carried=[dict(id='T3')]), 'T1-1', ('BLOCK', 'GAP'))):
            for state in takes:
                self.assertEqual(check_ruling(owed, [item(name, state, 'T3')])[0]['from'], ['T3'])
            for state in {'LATER', 'UNPROVEN', 'WRONG', 'CLOSED', 'OWNER'}:
                with self.subTest(name=name, state=state):
                    self.refused('ruling_incomplete', check_ruling, owed, [item(name, state, 'T3')], says='T3')

    def test_an_answered_question_gets_another_state(self):
        owed = owes(items=[dict(id='T1-1', state='OWNER')], answered=['T1-1'])
        self.refused('ruling_incomplete', check_ruling, owed, [item('T1-1', 'OWNER')], says='There is an answer to T1-1')
        self.assertEqual(check_ruling(owed, [item('T1-1', 'BLOCK')])[0]['state'], 'BLOCK')


if __name__ == '__main__':
    unittest.main()
