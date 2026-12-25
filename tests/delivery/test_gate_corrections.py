"""GateRound decides the test correction a review makes: none, a real fix of earlier tests, or a refusal."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, C, REV, proof, FailureCase

OLD, NEW, OTHER = 'd' * 64, 'e' * 64, 'f' * 64
LOGS = [{'path': 'baseline_setup.log', 'sha256': A}, {'path': 'baseline.log', 'sha256': B}]
PROVENANCE = {'baselines': {}, 'revisions': {}, 'first_seen': {A: (9, 0), B: (9, 0)}}


def inputs(digest, **extra):
    """The inputs of a round over the tests with this digest, with a fresh baseline proof."""
    return {'artifact': [{'path': 't.py', 'sha256': digest}], 'technical_artifact': 't.py', 'baseline_revision': REV,
            'evidence': LOGS, 'proof': proof(), **extra}


def round_fields(number, digest=NEW, name='final', **extra):
    return {'gate': name, 'scope': 'ticket', 'round': number, 'binding': C, 'inspection': {'inputs': inputs(digest, **extra)}}


def fixed(position, evidence=LOGS):
    return position, 'fixer', evidence


class TestsCorrectionTest(FailureCase):
    """An entry of reviews is (its position in the brief, link, round, producers before it, their latest fixer)."""

    def correct(self, reviews, production, *, name='final', approved=(), renewals=(), **changes):
        """The correction the current review of NEW makes, and the writers checked for its fixer seat."""
        checked = []
        event = lambda path, after: {'test_correction': True, 'after_rounds': after, 'correction_scope': 'ticket',
                                     'decisions': [{'path': path}]}
        found = gate.tests_correction(
            round_fields(9, name=name), inputs(NEW, **changes), reviews, production, ('last-fixer', 3), list('abcd'),
            [event(*renewal) if isinstance(renewal, tuple) else renewal for renewal in renewals], PROVENANCE,
            approved=lambda link, fields: link in approved,
            check_writer=lambda fields, role, writer, history, correcting: checked.append(
                (fields['round'], role, writer, history, correcting)))
        return found, checked

    def test_a_first_review_or_an_unchanged_matrix_corrects_nothing(self):
        same = [(1, 'one', round_fields(2, NEW), 1, None)]
        for name, reviews, changes in (('first review', [], {}), ('unchanged', same, {}),
                                       ('no designated tests', [(1, 'one', round_fields(2, OLD), 1, None)],
                                        {'technical_artifact': None})):
            with self.subTest(name):
                self.assertEqual(self.correct(reviews, [fixed(0)], approved=['one'], **changes), (None, []))

    def test_changed_tests_need_a_new_fixer_with_a_fresh_baseline(self):
        rejected = round_fields(2, OLD)
        reviews = [(1, 'one', rejected, 0, None)]
        correction = {'original': rejected, 'baseline_count': None,
                      'event': {'after_rounds': 2, 'after_reports': 0, 'correction_scope': 'ticket'}}
        self.assertEqual(self.correct(reviews, [fixed(2)]),
                         (correction, [(9, 'fixer', 'last-fixer', list('abc'), True)]))
        self.assertEqual(self.correct(reviews, [fixed(2)], name='tests'), (None, []))
        for name, production, approved, message in (
                ('an approval', [fixed(2)], ['one'], 'Record test correction before'),
                ('an author', [(2, 'author', LOGS)], [], 'require a new test fixer'),
                ('an earlier fixer', [fixed(1)], [], 'require a new test fixer')):
            with self.subTest(name):
                self.assertIn(message, str(self.refuses('invalid_gate', self.correct, reviews, production,
                                                        approved=approved)))

    def test_the_first_review_of_the_corrected_tests_fixes_their_producer(self):
        """Later work on the same tests is not the test fixer's; tests that change again start over."""
        first, again = (3, 'two', round_fields(3), 1, ('test-fixer', 1)), (5, 'three', round_fields(4), 2, ('coder', 2))
        rejected = (1, 'one', round_fields(2, OLD), 0, None)
        production = [fixed(2), fixed(4, []), fixed(8)]
        for name, reviews, original, count, writer in (
                ('reviewed twice since', [rejected, first, again], rejected, 1, ('test-fixer', ['a'])),
                ('reverted and corrected again', [(0, 'zero', round_fields(1), 0, None), rejected], rejected, None,
                 ('last-fixer', list('abc'))),
                ('corrected, changed again, corrected', [rejected, first, (7, 'four', round_fields(5, OTHER), 2, None)],
                 (7, 'four', round_fields(5, OTHER), 2, None), None, ('last-fixer', list('abc')))):
            with self.subTest(name):
                found, checked = self.correct(reviews, production)
                self.assertEqual((found['original'], found['baseline_count'], checked[0][2:4]),
                                 (original[2], count, writer))

    def test_an_approved_correction_may_cite_the_proof_of_its_latest_producer(self):
        """After its approval other work can renew the review of the same tests, with an observation of any producer."""
        rejected, first = (1, 'one', round_fields(2, OLD), 0, None), (3, 'two', round_fields(3), 1, ('test-fixer', 1))
        earlier = [{'path': 'earlier.log', 'sha256': C}]
        for name, production, approved, passes in (
                ('a later author, approved', [fixed(2, earlier), (4, 'author', LOGS)], ['two'], True),
                ('a later author, not approved', [fixed(2, earlier), (4, 'author', LOGS)], [], False),
                ('its own fixer, before a later author', [fixed(2), (4, 'author', earlier)], ['two'], True),
                ('only the rejected version\'s producer', [fixed(0)], ['two'], False)):
            with self.subTest(name):
                correct = lambda: self.correct([rejected, first], production, name='tests', approved=approved)
                if passes:
                    self.assertEqual(correct(), (None, []))
                else:
                    self.refuses('invalid_gate', correct)

    def test_a_renewal_supersedes_the_approval_it_names(self):
        approved = (1, 'one', round_fields(2, OLD), 0, None)
        renewal = [('one', 2)]
        event = {'test_correction': True, 'after_rounds': 2, 'correction_scope': 'ticket', 'decisions': [{'path': 'one'}]}
        found, _ = self.correct([approved], [fixed(2)], approved=['one'], renewals=renewal)
        self.assertEqual(found, {'original': approved[2], 'event': event, 'baseline_count': None})
        self.assertEqual(self.correct([approved], [fixed(2)], approved=['one'], renewals=renewal, name='tests'), (None, []))
        # An incomplete renewal is left to the gate, which still refuses the round.
        self.assertEqual(self.correct([approved], [(2, 'author', LOGS)], approved=['one'], renewals=renewal), (None, []))
        # A drift renewal corrects no tests.
        self.refuses('invalid_gate', self.correct, [approved], [fixed(2)], approved=['one'],
                     renewals=[{**event, 'test_correction': False}])

    def test_a_failed_replacement_is_no_new_approval(self):
        approved = (1, 'one', round_fields(2, OLD), 0, None)
        unchanged, unproven = round_fields(3, OLD), round_fields(4, OTHER, proof=None)
        renewing = (6, 'four', round_fields(5), 2, ('test-fixer', 2))
        failed = [(3, 'two', unchanged, 1, None), (4, 'three', unproven, 1, None)]
        production = [fixed(2), fixed(5)]
        renewed = dict(approved=['one', 'two', 'three'], renewals=[('one', 2)])
        found, _ = self.correct([approved, *failed], production, **renewed)
        self.assertEqual((found['original'], found['baseline_count']), (approved[2], None))
        found, checked = self.correct([approved, *failed, renewing], [*production, fixed(7, [])], **renewed)
        self.assertEqual((found['original'], found['baseline_count'], checked[0][2]), (approved[2], 2, 'test-fixer'))
        found, _ = self.correct([approved, renewing], [*production, fixed(7, [])], **renewed)
        self.assertEqual((found['original'], found['baseline_count']), (approved[2], 2))
        # The latest renewed approval is the one corrected.
        second = (3, 'two', round_fields(3, OTHER), 1, None)
        found, _ = self.correct([approved, second], production, approved=['one', 'two'], renewals=[('one', 2), ('two', 4)])
        self.assertEqual(found['original'], second[2])
        # A review registered before the renewal's boundary replaces nothing.
        early = (2, 'early', round_fields(3, OTHER), 0, None)
        found, _ = self.correct([approved, early], [fixed(3)], approved=['one', 'early'], renewals=[('one', 3)])
        self.assertEqual(found['original'], approved[2])

    def test_a_legacy_rejection_without_designated_tests_may_be_rebound(self):
        legacy = round_fields(2, NEW, technical_artifact=None)
        self.assertEqual(self.correct([(1, 'one', legacy, 0, None)], [], approved=['one']), (None, []))
        following = (3, 'two', round_fields(3, NEW), 0, None)
        self.assertEqual(self.correct([(1, 'one', legacy, 0, None), following], []), (None, []))
        # It is compared with the review after it, not with a later candidate.
        recorded = [(number, name, round_fields(number, NEW, **extra), 0, None) for number, name, extra in (
            (1, 'one', {'technical_artifact': None, 'revision': 'x'}), (3, 'two', {'revision': 'x'}),
            (5, 'three', {'revision': 'y'}))]
        for reviews in (recorded, recorded[:2]):
            self.assertEqual(self.correct(reviews, []), (None, []))
        for change in ({'artifact': [{'path': 't.py', 'sha256': OLD}]}, {'revision': 'x'}, {'baseline_revision': 'x'}):
            with self.subTest(change=change):
                changed = round_fields(2, NEW, **{'technical_artifact': None, **change})
                self.refuses('invalid_gate', self.correct, [(1, 'one', changed, 0, None)], [])
        changed, rejected = round_fields(2, OLD, technical_artifact=None), round_fields(3, OLD)
        found, _ = self.correct([(1, 'one', changed, 0, None)], [fixed(2)], approved=['one'])
        self.assertEqual(found['original'], changed)
        found, _ = self.correct([(1, 'one', changed, 0, None), (2, 'two', rejected, 0, None)], [fixed(3)])
        self.assertEqual(found['original'], rejected)


if __name__ == '__main__':
    unittest.main()
