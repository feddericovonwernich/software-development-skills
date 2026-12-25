"""A gap holds a tests decision once, not once per renewal, and its checker is told which it is (ADR-051)."""
import json
from pathlib import Path
import unittest

from factorylib.cli import _lane_inputs
from factorylib.delivery.gate import ANY_GAP, NO_GAP, RISKY_GAPS
from support.checked import CheckedFixture, finding, item, ref
from support.handoff import metadata
from verification import delivery, reviews

SAYS = {ANY_GAP: 'A GAP holds this round', NO_GAP: 'A GAP does not hold this round',
        RISKY_GAPS: 'A GAP about private data, security or lost data (data_risk true) holds this round'}
AGAIN = 'An earlier fixer answered this ruling already'


class OpenItemsTest(unittest.TestCase):
    def test_a_gap_is_open_for_the_next_review_only_where_it_held_the_last_round(self):
        row = dict(gate='tests', scope='ticket')
        for batch, holds, expected in ((row, ANY_GAP, [True, True]), (row, RISKY_GAPS, [False, True]), (None, NO_GAP, [False, False]),
                                       (dict(row, scope='other'), ANY_GAP, [False, False])):
            items = [item('T1', 'GAP'), item('T2', 'GAP', data_risk=True)]
            text = _lane_inputs._open_items(items, dict(ruled=row, batch=batch, holds=holds))
            still_open = text.partition('# Already settled')[0]
            self.assertEqual([f'Item {name}' in still_open for name in ('T1', 'T2')], expected)


class RenewalFixture(CheckedFixture):
    def renew(self):
        self.call('run', 'route', self.record, '--mode', 'full', '--test-correction', '--reason', 'A late finding')

    def told(self, path):
        """Prepare the round's checker, and which gaps hold the round by its claims file."""
        checker = self.prepare_lane(path, 'checker')
        text = Path(checker['dispatch']).with_name('claims.md').read_text()
        holds, = [name for name, words in SAYS.items() if words in text]
        return checker, holds

    def judged(self, path, **about):
        """The external verifier's own reading of the same originals."""
        with self.claimed(path):
            return reviews.approved(delivery.note(path), **about)

    def by_the_earlier_build(self, path):
        """The round as the build before this rule pinned it."""
        path.write_text(f'---\n{json.dumps(dict(metadata(path), ruling_rule=1))}\n---\n')
        return path

    def overtaken(self, *, earlier_build=False):
        """An approval from before the checker, a first ruling with a gap on the same tests, and a renewal before any answer."""
        path, _ = self.before_the_rule('old', 'APPROVED')
        self.verdict(path, 'contextual-a')
        self.gate(path)
        path = self.open_review('tests', self.last_inputs)
        if earlier_build:
            self.by_the_earlier_build(path)
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'GAP', ref(a))])
        self.refused_gate(path)
        self.renew()

    def fix(self, name, **options):
        """A fixer changes the tests, and a new review round opens: (its path, the gaps in the fixer's task, the task)."""
        inputs, self.evidence = self.version_of(name)
        fixer = self.produce('tests', role='fixer', evidence=self.evidence, **options)
        self.last_inputs = inputs
        dispatch = Path(fixer['dispatch'])
        return self.open_review('tests', inputs), metadata(dispatch).get('ruling', {}).get('gaps', []), dispatch.read_text()

    def ruled_with_a_gap(self, path, answer):
        self.both(path)
        checker, holds = self.told(path)
        self.assertNotEqual(holds, ANY_GAP)
        self.rule(path, [item('T1', 'GAP', *checker_owes(checker))], prepared=checker)
        self.gate(path)
        self.assertEqual(Path(checker['dispatch']).with_name('gap-reasons.md').is_file(), answer)

    def blocked(self, path):
        _, b = self.both(path, b='BLOCKED', found_b=[finding(title='The baseline does not run')])
        self.call('review', 'dispose', path, '--assignment', metadata(b)['assignment'], '--attempt', '1', '--disposition',
                  'artifact_defect', '--reason', 'The baseline must run')


class CheckedRenewalTest(RenewalFixture):
    def test_a_gap_after_a_renewal_does_not_hold_and_its_checker_knows(self):
        path = self.round_of_tests()
        self.both(path)
        checker, holds = self.told(path)
        self.assertEqual(holds, ANY_GAP)
        self.rule(path, prepared=checker)
        self.gate(path)
        self.renew()
        path = self.round_of_tests('second', role='fixer')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker, holds = self.told(path)
        self.assertEqual(holds, RISKY_GAPS)
        self.rule(path, [item('T1', 'GAP', ref(a))], prepared=checker)
        self.gate(path)
        self.assertTrue(self.judged(path, before=True))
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
        self.assertEqual(holds, ANY_GAP)
        self.rule(path, [item('T1', 'GAP', *checker_owes(checker))], prepared=checker)
        self.refused_gate(path)
        self.assertFalse(self.judged(path))

    def test_a_gap_with_a_data_risk_holds_after_a_renewal_too(self):
        path = self.round_of_tests()
        self.both(path)
        self.rule(path)
        self.renew()
        path = self.round_of_tests('second', role='fixer')
        a, _ = self.both(path, a='REQUEST_CHANGES', found_a=[finding(), finding('F2', data_risk=True)])
        self.rule(path, [item('T1', 'GAP', ref(a)), item('T2', 'GAP', ref(a, 'F2'))])
        self.refused_gate(path)
        self.assertFalse(self.judged(path, before=True))
        self.open_review('tests', self.last_inputs, violation='gaps_unanswered')
        path, gaps, text = self.fix('third')
        self.assertEqual(gaps, ['T2'])
        self.assertNotIn('T1 [GAP]', text)
        self.both(path)
        checker, holds = self.told(path)
        self.assertEqual(holds, NO_GAP)
        self.rule(path, [item('T1', 'GAP'), item('T2', 'CLOSED')], prepared=checker)
        self.gate(path)

    def test_gaps_that_a_renewal_overtook_are_answered_by_its_fixer(self):
        """An approval from before the rule protects the same tests, so they can be renewed with the first ruling unanswered."""
        self.overtaken()
        inputs, self.evidence = self.version_of('second')
        self.prepare_lane(self.producing('tests'), 'author', status=1, violation='fixer_required')
        self.open_review('tests', inputs, violation='gaps_unanswered')
        path, gaps, text = self.fix('second', reasons={'T1': 'The product cannot return less than zero.'})
        self.assertEqual(gaps, ['T1'])
        self.assertNotIn(AGAIN, text)
        # A reason given is an answer: after a round that could not be reviewed nothing is asked again.
        self.blocked(path)
        path, gaps, _ = self.fix('third')
        self.assertEqual(gaps, [])
        self.ruled_with_a_gap(path, True)

    def test_a_blocked_round_after_a_renewal_strands_no_gap(self):
        """The next review round waited for an answer to the old ruling, and no fixer's task named it any more."""
        self.overtaken()
        path, gaps, _ = self.fix('second')
        self.assertEqual(gaps, ['T1'])
        self.blocked(path)
        self.produce('tests', evidence=self.evidence)  # One fixer answered, so an author may go on as well.
        path, gaps, text = self.fix('third')
        self.assertEqual(gaps, ['T1'])
        self.assertIn(AGAIN, text)
        self.ruled_with_a_gap(path, False)

    def test_a_blocked_round_from_before_the_update_strands_no_gap(self):
        self.overtaken(earlier_build=True)
        path, gaps, _ = self.fix('second')
        self.assertEqual(gaps, [])  # There a renewal ended what the gap asked for, and the round opened without an answer.
        self.blocked(self.by_the_earlier_build(path))
        path, gaps, _ = self.fix('third')
        self.assertEqual(gaps, [])
        self.ruled_with_a_gap(path, False)

    def test_a_correction_that_an_earlier_build_asked_for_can_still_be_finished(self):
        """There a gap held after a renewal too. Judged by the new rule that round is approved, and then the tests that its fixer
        changed are refused: "Record test correction before replacing approved tests"."""
        path = self.round_of_tests()
        self.both(path)
        self.rule(path)
        self.renew()
        path = self.round_of_tests('second', role='fixer')
        self.by_the_earlier_build(path)
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker, holds = self.told(path)
        self.assertEqual(holds, ANY_GAP)
        self.rule(path, [item('T1', 'GAP', ref(a))], prepared=checker)
        self.refused_gate(path)
        self.assertEqual(self.next()['action'], 'correct')
        self.open_review('tests', self.last_inputs, violation='gaps_unanswered')
        path = self.round_of_tests('third', role='fixer')
        self.both(path)
        checker, holds = self.told(path)
        self.assertEqual(holds, NO_GAP)
        self.rule(path, [item('T1', 'CLOSED')], prepared=checker)
        self.gate(path)
        self.assertIsNone(self.next())


class DriftedRenewalTest(RenewalFixture):
    native = True

    def drift(self):
        """The architecture changes and is approved again, so the open tests round ends as outdated."""
        self.call('run', 'route', self.record, '--mode', 'full', '--replay-required', '--reason', 'The contract changed',
                  '--architecture-drift')
        self.architecture = self.approved_architecture(number=3, role='fixer', inputs=self.reviews.corrected('design'))
        self.assertEqual(self.next()['action'], 'new_round')

    def test_an_outdated_round_after_a_renewal_strands_no_gap(self):
        self.overtaken()
        path, gaps, _ = self.fix('second')
        self.assertEqual(gaps, ['T1'])
        self.both(path)
        self.drift()
        path, gaps, text = self.fix('third')
        self.assertEqual(gaps, ['T1'])
        self.assertIn(AGAIN, text)
        self.ruled_with_a_gap(path, False)

    def test_an_outdated_round_from_before_the_update_strands_no_gap(self):
        self.overtaken(earlier_build=True)
        path, gaps, _ = self.fix('second')
        self.assertEqual(gaps, [])
        self.both(self.by_the_earlier_build(path))
        self.drift()
        path, gaps, _ = self.fix('third')
        self.assertEqual(gaps, [])
        self.ruled_with_a_gap(path, False)


def checker_owes(checker):
    """The references of every finding that this checker's dispatch owes a state."""
    return [entry['ref'] for entry in metadata(Path(checker['dispatch']))['owes']['findings']]
