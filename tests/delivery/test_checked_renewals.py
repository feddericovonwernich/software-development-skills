"""A gap holds a tests decision once, not once per renewal, and its checker is told which it is (ADR-051)."""
import json
from pathlib import Path
import unittest

from factorylib.cli import _lane_inputs
from support.checked import CheckedFixture, item, ref
from support.handoff import metadata
from verification import delivery, reviews

HOLDS, HOLDS_NOT = 'A GAP holds this round', 'A GAP does not hold this round'


class OpenItemsTest(unittest.TestCase):
    def test_a_gap_is_open_for_the_next_review_only_after_the_first_ruling(self):
        row = dict(gate='tests', scope='ticket')
        for batch, open_now in ((row, True), (None, False)):
            text = _lane_inputs._open_items([item('T1', 'GAP')], dict(ruled=row, batch=batch))
            self.assertEqual('Item T1' in text.partition('# Already settled')[0], open_now)


class CheckedRenewalTest(CheckedFixture):
    def renew(self):
        self.call('run', 'route', self.record, '--mode', 'full', '--test-correction', '--reason', 'A late finding')

    def told(self, path):
        """Prepare the round's checker, and what its claims file says about gaps."""
        checker = self.prepare_lane(path, 'checker')
        text = Path(checker['dispatch']).with_name('claims.md').read_text()
        self.assertNotEqual(HOLDS in text, HOLDS_NOT in text)
        return checker, HOLDS in text

    def judged(self, path, ruled):
        """The external verifier's own reading of the same originals."""
        with self.claimed(path):
            return reviews.approved(delivery.note(path), ruled=ruled)

    def test_a_gap_after_a_renewal_does_not_hold_and_its_checker_knows(self):
        path = self.round_of_tests()
        self.both(path)
        checker, holds = self.told(path)
        self.assertTrue(holds)
        self.rule(path, prepared=checker)
        self.gate(path)
        self.renew()
        path = self.round_of_tests('second', role='fixer')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker, holds = self.told(path)
        self.assertFalse(holds)
        self.rule(path, [item('T1', 'GAP', ref(a))], prepared=checker)
        self.gate(path)
        self.assertTrue(self.judged(path, True))
        self.assertIsNone(self.next())
        # It goes on to the code review with its id.
        code = self.round_of_code()
        self.both(code)
        checker = self.prepare_lane(code, 'checker')
        self.assertEqual([entry['id'] for entry in metadata(Path(checker['dispatch']))['owes']['carried']], ['T1'])
        self.assertNotIn('A GAP ', Path(checker['dispatch']).with_name('claims.md').read_text())

    def test_the_first_ruling_can_come_in_a_later_round(self):
        """The checker was told that no gap stops a round from number 2 on, whatever had been ruled before."""
        self.before_the_rule('old')
        path = self.round_of_tests('second', role='fixer')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker, holds = self.told(path)
        self.assertTrue(holds)
        self.rule(path, [item('T1', 'GAP', *checker_owes(checker))], prepared=checker)
        self.refused_gate(path)
        self.assertFalse(self.judged(path, False))

    def test_gaps_that_a_renewal_overtook_are_answered_by_its_fixer(self):
        """An approval from before the rule protects the same tests, so they can be renewed with the first ruling unanswered."""
        path, _ = self.before_the_rule('old', 'APPROVED')
        self.verdict(path, 'contextual-a')
        self.gate(path)
        path = self.open_review('tests', self.last_inputs)
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'GAP', ref(a))])
        self.refused_gate(path)
        self.renew()
        inputs, self.evidence = self.version_of('second')
        self.prepare_lane(self.producing('tests'), 'author', status=1, violation='fixer_required')
        self.open_review('tests', inputs, violation='gaps_unanswered')
        fixer = self.produce('tests', role='fixer', reasons={'T1': 'The product cannot return less than zero.'}, evidence=self.evidence)
        fields = metadata(Path(fixer['dispatch']))
        self.assertEqual((fields['ruling']['blocks'], fields['ruling']['gaps']), ([], ['T1']))
        path = self.open_review('tests', inputs)
        a, _ = self.both(path)
        checker, holds = self.told(path)
        self.assertFalse(holds)
        self.assertIn('The product cannot return less than zero.', Path(checker['dispatch']).with_name('gap-reasons.md').read_text())
        self.rule(path, [item('T1', 'GAP')], prepared=checker)
        self.gate(path)

    def test_a_correction_that_an_earlier_build_asked_for_can_still_be_finished(self):
        """There a gap held after a renewal too. Judged by the new rule that round is approved, and then the tests that its fixer
        changed are refused: "Record test correction before replacing approved tests"."""
        path = self.round_of_tests()
        self.both(path)
        self.rule(path)
        self.renew()
        path = self.round_of_tests('second', role='fixer')
        fields = dict(metadata(path), ruling_rule=1)
        path.write_text(f'---\n{json.dumps(fields)}\n---\n')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker, holds = self.told(path)
        self.assertTrue(holds)
        self.rule(path, [item('T1', 'GAP', ref(a))], prepared=checker)
        self.refused_gate(path)
        self.assertEqual(self.next()['action'], 'correct')
        self.open_review('tests', self.last_inputs, violation='gaps_unanswered')
        path = self.round_of_tests('third', role='fixer')
        self.both(path)
        checker, holds = self.told(path)
        self.assertFalse(holds)
        self.rule(path, [item('T1', 'CLOSED')], prepared=checker)
        self.gate(path)
        self.assertIsNone(self.next())


def checker_owes(checker):
    """The references of every finding that this checker's dispatch owes a state."""
    return [entry['ref'] for entry in metadata(Path(checker['dispatch']))['owes']['findings']]
