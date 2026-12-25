"""May this checked round advance, and if not, who acts next? (ADR-051)

With two verdicts deciding, a reviewer that always finds one more true but small thing kept a decision open without
end, and the coordinator's disposition was the only way around it. GateRound's round_answer now gives one answer from
the verdicts, the checker's ruling, the rounds before and the owner's answers. These are its sequences without a CLI:
what blocks, what counts, what is carried to a later decision and what is still open at the end of a ticket.
"""
from pathlib import Path
import sys
import unittest

from support import ROOT
from support.cli import FACTORY

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib.core import Failure
from factorylib.delivery.gate import (
    ANSWERS, ANY_GAP, NO_GAP, RISKY_GAPS, answer_reason, asked, check_correction_role, check_gaps_answered,
    check_within_limit, checked_decision, fixer_gaps, is_checked, open_items, owed, pins_ruling, round_answer, ruling_route,
    standing, unruled_findings,
)

SEATS = ('contextual-a', 'fresh-b')


def item(identity, state, *sources, **more):
    return {'id': identity, 'state': state, 'title': identity, 'why': '"x"', 'places': 'a:1', 'fix': 'do', 'data_risk': False,
            'untestable': False, **{'from': list(sources)}, **more}


class History:
    """A ticket's review rounds, as the CLI gathers them for the model."""

    def __init__(self):
        self.rows, self.answers, self.serial = [], [], 0

    def digest(self):
        self.serial += 1
        return f'{self.serial:064x}'

    def round(self, gate='tests', scope='slice-01', verdicts=('APPROVED', 'APPROVED'), checked=True, renewed=False,
              findings=(), bound=True, rule=2):
        row = dict(round=f'{gate}/{scope}/{len(self.rows) + 1}', gate=gate, scope=scope, checked=checked,
                   rule=rule if checked else None, renewed=renewed, verdicts=[], rulings=[], bound=lambda: bound)
        # The CLI asks the whole gate check; here a checked round is approved when its answer says so.
        row['approved'] = lambda: not checked or self.answer(self.rows.index(row))['answer'] == 'approve'
        for role, verdict in zip(SEATS, verdicts):
            if verdict:
                row['verdicts'].append(dict(role=role, sha256=self.digest(), verdict=verdict, latest=True,
                                            findings=[dict(id=name, title=name, why='w', places='', mark='now', data_risk=False)
                                                      for name in findings]))
        self.rows.append(row)
        return row

    def rule(self, *items, carried=(), row=None):
        ruling = dict(sha256=self.digest(), items=list(items), carried=set(carried))
        (row or self.rows[-1])['rulings'].append(ruling)
        return ruling

    def answer(self, index=-1):
        row = self.rows[index]
        earlier = [other for other in self.rows[:self.rows.index(row)]
                   if (other['gate'], other['scope']) == (row['gate'], row['scope'])]
        return round_answer(row, earlier, SEATS, self.answers)

    def claim(self, *outcomes, renewed=False):
        """What the next review round waits for, after accepted fixer outcomes: each its reasons, for the gaps that were still
        open, or (the gaps it was handed, its reasons)."""
        before, given = self.before(renewed=renewed), []
        for outcome in outcomes:
            gaps, reasons = outcome if isinstance(outcome, tuple) else (fixer_gaps(before, given)['open'], outcome)
            given.append(dict(gaps=gaps, gap_reasons=reasons))
        return fixer_gaps(before, given)

    def before(self, gate='tests', scope='slice-01', renewed=False):
        return standing([row for row in self.rows if (row['gate'], row['scope']) == (gate, scope)], renewed, self.answers)


class CheckedRoundDecisionTest(unittest.TestCase):
    def setUp(self):
        self.history = History()

    def test_the_guide_names_every_answer(self):
        table = (ROOT / 'resources/docs/ticket/reviews.md').read_text().partition('| `answer` |')[2].partition('\n\n')[0]
        self.assertEqual({row.split('`')[1] for row in table.splitlines() if row.startswith('| `')}, set(ANSWERS))

    def test_a_round_on_old_approvals_ends_where_it_waits_for_a_lane(self):
        for earlier, ends in ((0, 'outdated'), (4, 'limit')):
            for verdicts, count in ((('APPROVED', 'APPROVED'), earlier + 1), (('APPROVED', None), earlier + 1), ((None, None), earlier)):
                with self.subTest(earlier=earlier, verdicts=verdicts):
                    self.history = History()
                    for _ in range(earlier):
                        self.history.round()
                        self.history.rule(item('T1', 'BLOCK'))
                    self.history.round(verdicts=verdicts, bound=False)
                    self.says(ends if count == earlier + 1 else 'outdated', ended=count)
        # A ruling that needs no lane says what it says.
        self.history = History()
        self.history.round(bound=False)
        self.history.rule(item('T1', 'BLOCK'))
        self.says('correct', blocks=['T1'])

    def says(self, expected, **facts):
        answer = self.history.answer()
        self.assertIn(answer['answer'], ANSWERS)
        self.assertEqual({'answer': answer['answer'], **{key: answer[key] for key in facts}}, dict(answer=expected, **facts))
        if expected != 'approve':
            self.assertTrue(answer_reason(answer))
        # O4, A2: only these three stop the round; a missing ruling or an approving one asks for nothing and vetoes nothing.
        route = ruling_route(answer, 'record', 'round')
        self.assertEqual(route and route['action'], expected if expected in ('correct', 'ask', 'limit') else None)

    def test_only_these_decisions_are_checked_and_only_in_a_factory_run(self):
        for gate, scope, checked in (('tests', 'plan', True), ('tests', 'slice-02', True), ('tests', 'ticket', True),
                                     ('code', 'slice-02', True), ('code', 'ticket', True), ('code', 'cumulative', False),
                                     ('architecture', 'ticket', False), ('documentation', 'ticket', False),
                                     ('final', 'ticket', False)):
            self.assertEqual(checked_decision(gate, scope), checked, (gate, scope))
            fields = dict(gate=gate, scope=scope, mode='full', manifest='m')
            self.assertEqual(pins_ruling(fields, True), checked)
            self.assertFalse(pins_ruling(fields, False))  # B5: a standalone delivery stays as it was.
            self.assertFalse(pins_ruling(dict(fields, mode='light'), True))
        self.assertFalse(is_checked(dict(gate='tests', scope='ticket')))  # Without the pin, as before, forever.
        with self.assertRaises(Failure):
            is_checked(dict(ruling_rule=3))

    def test_both_seats_are_staffed_whatever_the_first_says(self):
        # O2: B's rejection, or its BLOCKED, does not stop A from being asked.
        for verdict in ('APPROVED', 'REQUEST_CHANGES', 'BLOCKED'):
            self.history.round(verdicts=(None, verdict))
            self.says('staff', missing=['contextual-a'])

    def test_two_verdicts_never_decide(self):
        for verdicts in (('APPROVED', 'APPROVED'), ('REQUEST_CHANGES', 'APPROVED')):
            self.history.round(scope=f'slice-0{len(self.history.rows) + 1}', verdicts=verdicts)
            self.says('check')

    def test_a_ruling_may_approve_what_a_reviewer_rejected(self):
        self.history.round(verdicts=('APPROVED', 'REQUEST_CHANGES'))
        self.history.rule(item('T1-1', 'LATER'), item('T1-2', 'WRONG'), item('T1-3', 'UNPROVEN'))
        self.says('approve')

    def test_a_blocked_verdict_keeps_its_own_route(self):
        # N1, C2: the review could not be done, so there is nothing to rule on yet.
        self.history.round(verdicts=('BLOCKED', 'REQUEST_CHANGES'))
        self.says('operational')

    def test_gaps_block_once_and_only_in_tests(self):
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'), item('T1-2', 'GAP', untestable=True))
        self.says('correct', gaps=['T1-1'], blocks=[])  # N6: not the one no test can show.
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'), item('T1-2', 'GAP', untestable=True))
        self.says('approve')  # O5: what is still open now is a leftover.
        self.history.round(scope='plan')
        self.history.rule(item('P1', 'GAP'))
        self.says('approve')  # A plan gap goes to the test author.

    def test_a_question_waits_for_the_owner_and_then_for_one_more_ruling(self):
        self.history.round()
        ruling = self.history.rule(item('T1-1', 'OWNER'), item('T1-2', 'GAP'))
        self.says('ask', unanswered=['T1-1'])
        self.history.answers.append(dict(kind='item', ruling=ruling['sha256'], item='T1-1'))
        self.says('check')  # P1: an answered question still does not approve.
        self.history.rule(item('T1-1', 'CLOSED'), item('T1-2', 'GAP'))
        # D1: the ruling after the answer is still the first of the decision, so its gap blocks.
        self.says('correct', gaps=['T1-2'])

    def test_an_answer_belongs_to_the_ruling_it_was_given_for(self):
        self.history.round()
        first = self.history.rule(item('T1-1', 'OWNER'))
        self.history.answers.append(dict(kind='item', ruling=first['sha256'], item='T1-1'))
        self.history.rule(item('T1-1', 'CLOSED'), item('T1-2', 'OWNER'))
        self.says('ask', unanswered=['T1-2'])

    def test_five_rounds_then_the_owner(self):
        for number in range(1, 6):
            # O6, N5: a blocked round counts like a rejected one; one nobody reviewed does not.
            self.history.round(verdicts=(None, None))
            self.history.round(verdicts=('BLOCKED', 'APPROVED') if number == 2 else ('REQUEST_CHANGES', 'APPROVED'))
            if number != 2:
                self.history.rule(item('T1-1', 'BLOCK'))
            self.says('limit' if number == 5 else 'operational' if number == 2 else 'correct')
        with self.assertRaises(Failure) as caught:
            check_within_limit(self.history.before())
        self.assertEqual(caught.exception.code, 'round_limit')
        # The owner grants one more round: the same ruling asks for its correction again.
        self.history.answers.append(dict(kind='rounds', rounds=1, round=self.history.rows[-1]['round']))
        self.says('correct', blocks=['T1-1'], allowed=6)
        check_within_limit(self.history.before())
        self.history.round()
        self.history.rule(item('T1-1', 'BLOCK'))
        self.says('limit')

    def test_an_answer_changes_no_count(self):
        for _ in range(5):
            self.history.round()
            ruling = self.history.rule(item('T1-1', 'OWNER' if len(self.history.rows) == 5 else 'BLOCK'))
        self.says('ask')
        self.history.answers.append(dict(kind='item', ruling=ruling['sha256'], item='T1-1'))
        self.says('check')
        self.history.rule(item('T1-1', 'BLOCK'))
        self.says('limit')

    def test_an_approval_or_a_renewal_starts_the_count_again_and_not_the_first_ruling(self):
        """Every renewal gave its decision a new first ruling, so small or already ruled gaps held it again."""
        self.history.round()
        self.history.rule(item('T1-1', 'BLOCK'))
        self.history.round()
        self.history.rule(item('T1-1', 'CLOSED'))
        self.says('approve', holds=NO_GAP, count=1)
        for renewed in (False, True):
            self.history.round(renewed=renewed)
            self.history.rule(item('T1-1', 'CLOSED'), item('T1-2', 'GAP'))
            self.says('approve', holds=RISKY_GAPS, count=0)
        # Nothing is lost: the gap is open, for the code review and for the last look.
        self.assertEqual([entry['item']['id'] for entry in open_items(self.history.rows)], ['T1-2'])
        self.assertEqual(self.owes('code'), ([], [], ['T1-2']))
        self.history.round(renewed=True)
        self.history.rule(item('T1-2', 'BLOCK'), item('T1-3', 'GAP'))
        self.says('correct', blocks=['T1-2'], gaps=[], count=0)  # A block always holds.

    def test_a_gap_with_a_data_risk_holds_after_every_approval_and_renewal(self):
        """The saved round is not worth lost or leaked data: such a gap holds exactly as in a round of the earlier rule."""
        for rule in (1, 2):
            for renewed in (False, True):
                with self.subTest(rule=rule, renewed=renewed):
                    self.history = History()
                    self.history.round()
                    self.history.rule(item('T1-1', 'CLOSED'))
                    row = self.history.round(renewed=renewed, rule=rule)
                    self.history.rule(item('T1-2', 'GAP'), item('T1-3', 'GAP', data_risk=True),
                                      item('T1-4', 'GAP', data_risk=True, untestable=True))
                    held = ['T1-2', 'T1-3'] if rule == 1 else ['T1-3']
                    self.says('correct', gaps=held)
                    claim = self.history.claim()
                    self.assertEqual((claim['row'], claim['gaps'], claim['answered']), (row, held, False))
                    self.history.round()
                    self.history.rule(item('T1-3', 'GAP', data_risk=True))
                    self.says('approve', holds=NO_GAP)  # Once there too.

    def test_a_round_of_the_earlier_rule_keeps_it(self):
        """The tests its gap sent back were changed and reviewed; as an approval it would refuse them without a renewal."""
        self.history.round(rule=1)
        self.history.rule(item('T1-1', 'CLOSED'))
        self.history.round(rule=1)
        self.history.rule(item('T1-2', 'GAP'))
        self.says('correct', gaps=['T1-2'], holds=ANY_GAP)
        self.assertEqual(self.history.claim()['gaps'], ['T1-2'])
        self.history.round()
        self.history.rule(item('T1-2', 'GAP'))
        self.says('approve', holds=NO_GAP)
        self.assertEqual(self.history.answer(1)['answer'], 'correct')

    def test_rounds_without_a_ruling_leave_the_first_one_to_come(self):
        """The rounds from before the rule, one that could not be reviewed, and one that waited for its checker and was outdated."""
        self.history.round(checked=False)
        self.history.round(verdicts=('BLOCKED', 'APPROVED'), renewed=True)
        self.history.round(bound=False)
        self.says('outdated')
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'))
        self.says('correct', holds=ANY_GAP, gaps=['T1-1'])

    def test_a_first_ruling_on_a_round_that_ended_outdated_was_the_first(self):
        self.history.round(bound=False)
        ruling = self.history.rule(item('T1-1', 'OWNER'), item('T1-2', 'GAP'))
        self.history.answers.append(dict(kind='item', ruling=ruling['sha256'], item='T1-1'))
        self.says('outdated', gaps=['T1-2'])
        self.assertEqual(self.history.claim()['gaps'], ['T1-2'])
        self.history.round()
        self.history.rule(item('T1-1', 'CLOSED'), item('T1-2', 'GAP'), item('T1-3', 'GAP'))
        self.says('approve', holds=NO_GAP)

    def test_gaps_no_fixer_answered_before_a_renewal_are_still_answered(self):
        row = self.history.round()
        self.history.rule(item('T1-1', 'GAP'), item('T1-2', 'BLOCK'))
        found = dict(self.history.answer(), row=row)
        self.assertEqual(asked(found, self.history.claim(), 'author'), (row, ['T1-2'], ['T1-1']))
        self.assertIsNone(self.history.before(renewed=True)['ruled'])
        for role in ('author', 'fixer'):  # The renewal ended the rest of what it asked for.
            self.assertEqual(asked(None, self.history.claim(renewed=True), role), (row, [], ['T1-1']))
        with self.assertRaises(Failure):
            check_correction_role(['T1-1'], 'author')
        self.history.round(renewed=True)
        self.history.rule(item('T1-1', 'GAP'), item('T1-2', 'CLOSED'))
        self.says('approve')
        self.assertIsNone(self.history.claim(renewed=True))

    def test_a_fixer_is_offered_whatever_the_next_round_waits_for(self):
        """The demand and the offer had rules of their own: behind a round without a ruling, no fixer could meet the demand."""
        row = self.history.round()
        self.history.rule(item('T1-1', 'GAP'), item('T1-2', 'GAP'))
        for between in (dict(), dict(verdicts=('BLOCKED', 'APPROVED')), dict(bound=False), dict(verdicts=(None, None))):
            if between:
                self.history.round(renewed=len(self.history.rows) == 1, **between)
            found = dict(self.history.answer(), row=self.history.rows[-1])
            for outcomes in ((), ({},), ({'T1-1': 'r'},), ({'T1-1': 'r'}, {'T1-2': 'r'})):
                claim = self.history.claim(*outcomes)
                with self.subTest(between=between, outcomes=outcomes):
                    try:
                        check_gaps_answered(claim, False)
                        refused = False
                    except Failure:
                        refused = True
                    self.assertEqual(refused, len(outcomes) < 2)
                    if between:
                        _, blocks, gaps = asked(found, claim, 'fixer')
                        given = {name for outcome in outcomes for name in outcome}
                        self.assertEqual((blocks, gaps), ([], [name for name in ('T1-1', 'T1-2') if name not in given]))
                        # An author cannot answer, so it is refused only until a fixer did.
                        self.assertEqual(bool(asked(found, claim, 'author')[2]), not outcomes)

    def test_a_reason_counts_until_a_later_fixer_is_handed_that_gap_again(self):
        """Two fixers that each explained another gap let the unchanged tests through, although neither answered for both."""
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'), item('T1-2', 'GAP'))
        both, first, second = ['T1-1', 'T1-2'], {'T1-1': 'r'}, {'T1-2': 'r'}
        for outcomes, still_open in ((((both, first), (both, second)), ['T1-1']), (((both, first), (both, {})), both),
                                     (((both, first), (['T1-2'], second)), []), (((both, first), (['T1-2'], {})), ['T1-2']),
                                     (((both, first), (both, second), (['T1-1'], first)), [])):
            with self.subTest(outcomes=outcomes):
                claim = self.history.claim(*outcomes)
                self.assertEqual(claim['open'], still_open)
                check_gaps_answered(claim, True)
                if still_open:
                    self.assertRaises(Failure, check_gaps_answered, claim, False)
                else:
                    check_gaps_answered(claim, False)

    def test_a_renewal_ends_what_the_gaps_of_the_earlier_rule_ask_for(self):
        """A build before this one opened the next round without an answer, and nothing else could follow that one."""
        for between in (dict(verdicts=('BLOCKED', 'APPROVED')), dict(bound=False)):
            for rule in (1, 2):
                with self.subTest(between=between, rule=rule):
                    self.history = History()
                    self.history.round(rule=1)
                    self.history.rule(item('T1-1', 'GAP'))
                    self.assertEqual(self.history.claim()['gaps'], ['T1-1'])
                    self.assertIsNone(self.history.claim(renewed=True))
                    self.history.round(renewed=True, rule=rule, **between)
                    self.assertIsNone(self.history.claim())
                    self.assertEqual(asked(dict(self.history.answer(), row=None), None, 'author'), (None, [], []))

    def test_rebinding_does_not_make_a_new_first_ruling(self):
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'))
        self.history.round(verdicts=(None, None))
        self.says('staff', holds=NO_GAP)

    def test_the_first_rulings_gaps_need_a_fixers_answer(self):
        # B3, P2: a changed artifact, or a reason for every gap.
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'), item('T1-2', 'GAP'), item('T1-3', 'BLOCK'))
        self.assertEqual(self.history.claim()['gaps'], ['T1-1', 'T1-2'])
        both, one = {'T1-1': 'r', 'T1-2': 'r'}, {'T1-1': 'r'}
        for outcomes, changed, allowed in (([], True, False), ([one], False, False), ([one], True, True),
                                           ([both], False, True), ([{}], True, True)):
            with self.subTest(outcomes=outcomes, changed=changed):
                call = lambda: check_gaps_answered(self.history.claim(*outcomes), changed)
                if allowed:
                    call()
                else:
                    self.assertRaises(Failure, call)
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'), item('T1-3', 'BLOCK'))
        self.assertIsNone(self.history.claim())  # Only the first ruling's.

    def owes(self, gate='tests', scope='slice-01', gone=()):
        found = owed(self.history.rows, gate, scope, lambda *decision: decision not in gone)
        return ([entry['ref'].rpartition(':')[2] for entry in found['findings']], [entry['id'] for entry in found['items']],
                [entry['id'] for entry in found['carried']])

    def test_every_decision_of_a_ticket_has_item_ids_of_its_own(self):
        # slice-01 and slice-001 are two slices: as numbers they were one, and their items shared ids.
        decisions = [('tests', 'plan')] + [(gate, scope) for gate in ('tests', 'code')
                                           for scope in ('ticket', 'slice-1', 'slice-01', 'slice-001')]
        prefixes = [owed([], *decision, lambda *_: True)['prefix'] for decision in decisions]
        self.assertEqual(len(set(prefixes)), len(decisions), prefixes)
        self.assertIn('T01-', prefixes)

    def test_no_finding_is_lost_with_its_round(self):
        # O3, A3: a replaced, blocked or rebound round keeps its findings, and an approval has some too.
        self.history.round(verdicts=('BLOCKED', None), findings=['F1'])
        self.history.round(verdicts=('APPROVED', 'APPROVED'), findings=['F2'])
        self.assertEqual(self.owes(), (['F1', 'F2', 'F2'], [], []))
        refs = [entry['ref'] for entry in unruled_findings(self.history.rows)]
        self.history.rule(item('T1-1', 'BLOCK', *refs))
        self.history.round(findings=['F3'])
        self.assertEqual(self.owes(), (['F3', 'F3'], ['T1-1'], []))

    def test_a_rejection_from_before_the_update_is_one_finding_until_its_decision_is_approved(self):
        # N9, B8.
        row = self.history.round(verdicts=('REQUEST_CHANGES', 'APPROVED'), checked=False)
        self.assertEqual([entry['ref'] for entry in unruled_findings(self.history.rows)], [row['verdicts'][0]['sha256']])
        self.history.round(checked=False)
        self.assertEqual(unruled_findings(self.history.rows), [])

    def test_gaps_go_on_to_the_decision_that_builds_on_them(self):
        # C4: plan to tests, tests to code; D2: the plan's own gap comes back in every tests ruling.
        self.history.round(scope='plan')
        self.history.rule(item('P1', 'GAP'), item('P2', 'GAP'), item('P3', 'LATER'))
        self.history.round()
        self.assertEqual(self.owes(), ([], [], ['P1', 'P2']))
        self.history.rule(item('P1', 'CLOSED'), item('P2', 'GAP'), item('T1-1', 'GAP'), carried=['P1', 'P2'])
        self.assertEqual([entry['item']['id'] for entry in open_items(self.history.rows)], ['P2', 'P3', 'T1-1'])
        self.assertEqual(self.owes(), ([], ['T1-1'], ['P1', 'P2']))
        self.assertEqual(self.owes('code'), ([], [], ['P2', 'T1-1']))
        # A later tests ruling that lost the coverage opens P1 again.
        self.history.round()
        self.history.rule(item('P1', 'GAP'), item('P2', 'CLOSED'), item('T1-1', 'CLOSED'), carried=['P1', 'P2'])
        self.assertEqual([entry['item']['id'] for entry in open_items(self.history.rows)], ['P1', 'P3'])

    def test_a_code_ruling_does_not_close_a_missing_test(self):
        # D2: the product does not have the mistake; the test is still missing.
        self.history.round()
        self.history.rule(item('T1-1', 'GAP'))
        self.history.round('code')
        self.history.rule(item('T1-1', 'CLOSED'), carried=['T1-1'])
        self.assertEqual([entry['item']['id'] for entry in open_items(self.history.rows)], ['T1-1'])

    def test_a_decision_that_left_the_route_hands_over_what_is_open(self):
        # N3, B2: its open items and its findings without a ruling go to the next ruling of the same gate.
        gone = [('tests', 'ticket')]
        self.history.round(scope='ticket', findings=['F1'])
        refs = [entry['ref'] for entry in unruled_findings(self.history.rows)]
        self.history.rule(item('T1', 'BLOCK', *refs), item('T2', 'CLOSED'))
        self.history.round(scope='ticket', verdicts=('REQUEST_CHANGES', None), findings=['F2'])
        self.assertEqual(self.owes(scope='plan'), ([], [], []))
        self.assertEqual(self.owes(scope='plan', gone=gone), (['F2'], ['T1'], []))
        self.assertEqual(self.owes('code', gone=gone), ([], [], []))
        self.history.round(scope='plan')
        self.history.rule(item('T1', 'GAP', *(entry['ref'] for entry in unruled_findings(self.history.rows))))
        # O10: the decision that took it over decides it, and hands its gap on like one of its own.
        self.assertEqual([entry['scope'] for entry in open_items(self.history.rows)], ['plan'])
        self.assertEqual(self.owes(gone=gone), ([], [], ['T1']))


if __name__ == '__main__':
    unittest.main()
