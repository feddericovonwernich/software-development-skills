"""The verifier judges a checked round from its originals, without the factory's decision (ADR-051; O14, A12, B9)."""
import json
from pathlib import Path
import tempfile
import unittest

from support import ruled_notes
from support.checked import CheckedFixture, item, ref
from support.looks import LookFixture, issue
from verification import delivery, reviews


class SyntheticRoundTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.folder / 'round.md'
        self.write('tests', 'ticket', 'REQUEST_CHANGES')

    def write(self, gate, scope, verdict):
        rows = []
        for role, says in (('contextual-a', verdict), ('fresh-b', 'APPROVED')):
            dispatch, outcome = self.folder / f'{role}.md', self.folder / f'{role}-verdict.md'
            dispatch.write_text(role)
            Path(f'{dispatch}.launch.json').write_text('{}')
            found = [dict(id='F1')] if says != 'APPROVED' else []
            outcome.write_text('---\n' + json.dumps(dict(status='COMPLETE', verdict=says, findings=found, binding='one', writer=role)) + '\n---\n')
            rows.append(dict(role=role, writer=role, attempt=1, dispatch=str(dispatch), outcome=str(outcome),
                             outcome_sha256=delivery.digest(outcome)))
        self.finding = f"{rows[0]['outcome_sha256']}:F1"
        self.path.write_text('---\n' + json.dumps(dict(gate=gate, scope=scope, binding='one', assignments=rows)) + '\n---\n')

    def judged(self, **about):
        review = delivery.note(self.path)
        return reviews.approved(review, **about), reviews.rejected(review, **about)

    def rule(self, state, **changes):
        fields = {name: changes.pop(name) for name in ('verdict', 'binding', 'writer') if name in changes}
        return ruled_notes.rule(self.path, [dict({'id': 'T1', 'state': state, 'from': [self.finding]}, **changes)], **fields)

    def test_an_unpinned_round_is_judged_by_its_verdicts_and_seats_no_checker(self):
        self.assertEqual(self.judged(), (False, True))
        self.write('tests', 'ticket', 'APPROVED')
        self.assertEqual(self.judged(), (True, False))
        review = delivery.note(self.path)
        review['assignments'].append(dict(review['assignments'][0], role='checker', writer='third'))
        self.assertEqual(reviews.seats(review), {})

    def test_the_ruling_decides_a_checked_round_whatever_the_verdicts_say(self):
        for state, about, expected in (('LATER', {}, (True, False)), ('BLOCK', {}, (False, True)), ('OWNER', {}, (False, True)),
                                       ('GAP', {}, (False, True)), ('GAP', dict(ruled=True), (True, False)),
                                       ('GAP', dict(before=True), (True, False))):
            with self.subTest(state=state, about=about):
                self.write('tests', 'ticket', 'REQUEST_CHANGES')
                self.rule(state)
                self.assertEqual(self.judged(**about), expected)
        # After an approval or a renewal a gap with a data risk still holds, and under rule 1 every gap.
        for rule, risk, about, expected in ((2, True, dict(before=True), (False, True)), (1, False, dict(before=True), (False, True)),
                                            (2, True, dict(before=True, ruled=True), (True, False))):
            self.write('tests', 'ticket', 'REQUEST_CHANGES')
            self.rule('GAP', data_risk=risk)
            review = dict(delivery.note(self.path), ruling_rule=rule)
            self.assertEqual((reviews.approved(review, **about), reviews.rejected(review, **about)), expected)
        for gate, scope, untestable in (('tests', 'ticket', True), ('tests', 'plan', False)):
            self.write(gate, scope, 'REQUEST_CHANGES')
            self.rule('GAP', untestable=untestable)
            self.assertEqual(self.judged(), (True, False))

    def test_a_round_without_its_ruling_neither_approves_nor_rejects(self):
        review = dict(delivery.note(self.path), ruling_rule=2)
        self.assertEqual((reviews.approved(review), reviews.rejected(review)), (False, False))
        for unknown in (3, True):
            with self.assertRaisesRegex(ValueError, 'Unknown ruling rule'):
                reviews.approved(dict(review, ruling_rule=unknown))

    def test_a_ruling_must_be_an_independent_original_that_covers_every_finding(self):
        for changes, pattern in ((dict(writer='fresh-b'), 'original'), (dict(binding='other'), 'original'),
                                 (dict(verdict='APPROVED'), 'independent'), ({'from': []}, 'without a state')):
            with self.subTest(changes=changes):
                self.write('code', 'ticket', 'REQUEST_CHANGES')
                self.rule('WRONG', **changes)
                with self.assertRaisesRegex(ValueError, pattern):
                    self.judged()
        self.write('code', 'ticket', 'REQUEST_CHANGES')
        row = self.rule('LATER')
        Path(row['outcome']).write_text(Path(row['outcome']).read_text().replace('LATER', 'CLOSED'))
        with self.assertRaisesRegex(ValueError, 'original'):
            self.judged()

    def test_every_original_that_took_part_is_still_what_the_round_accepted(self):
        """Only the last ruling was compared: a changed verdict or an earlier ruling still decided the round."""
        self.rule('OWNER')
        ruled_notes.rule(self.path, [dict(id='T1', state='CLOSED')], attempt=2, writer='checker-2')
        self.assertEqual(self.judged(), (True, False))
        for row in delivery.note(self.path)['assignments']:
            outcome = Path(row['outcome'])
            kept, fields = outcome.read_text(), delivery.note(outcome)
            with self.subTest(writer=row['writer'], attempt=row['attempt']):
                outcome.write_text(kept + 'Added later.\n')
                with self.assertRaisesRegex(ValueError, 'not the original'):
                    self.judged()
                outcome.write_text(kept)
            for name in ('writer', 'binding'):
                with self.subTest(writer=row['writer'], differs=name):
                    ledger = self.path.read_text()
                    ruled_notes.republish(self.path, row, **{name: 'another'})
                    with self.assertRaisesRegex(ValueError, 'not the original'):
                        self.judged()
                    self.path.write_text(ledger)
                    outcome.write_text(kept)
            self.assertEqual(fields, delivery.note(outcome))
        self.assertEqual(self.judged(), (True, False))

    def test_a_second_ruling_after_the_owner_answered_decides(self):
        self.rule('OWNER')
        ruled_notes.rule(self.path, [dict(id='T1', state='CLOSED')], attempt=2, writer='checker-2')
        self.assertEqual(self.judged(), (True, False))


class LeftoversTest(LookFixture):
    def test_the_verifier_judges_the_last_look_of_a_closed_ticket_from_its_originals(self):
        """ADR-052: and it says itself which items stay without an end."""
        self.left_open(T1='LATER', T2='GAP', T3='UNPROVEN')
        self.look([self.looked('T1'), self.looked('T2', 'GAP'), self.looked('T3', 'CLOSED')], [issue('T1', 'T2')])
        self.done()
        root = self.reviews.delivery
        brief, closure = delivery.note(root / 'ticket-run.md'), json.loads((self.reviews.root / 'closure.json').read_bytes())
        self.assertEqual(sorted(reviews.left_open([delivery.note(path) for path in brief['rounds']])), ['T1', 'T2', 'T3'])
        with self.claimed(self.link):
            stays = reviews.looked(brief, closure, root)
            self.assertEqual({name: entry['state'] for name, entry in stays.items()}, dict(T1='LATER', T2='GAP'))
            look = closure['last_look']['sha256']
            self.assertEqual(reviews.unended(stays, look, root), ['T1', 'T2'])
            with self.assertRaisesRegex(ValueError, 'without a last look'):
                reviews.looked(brief, dict(closure, last_look=None), root)
            with self.assertRaisesRegex(ValueError, 'no accepted last look'):
                reviews.looked(brief, dict(closure, last_look=dict(closure['last_look'], sha256='0' * 64)), root)
            # A decision that was approved again after the look must have judged the same content.
            code, last = Path(self.rounds[1]), brief['rounds']
            again = code.with_name('again.md')
            for revision, same in ((None, True), ('0' * 40, False)):
                manifest = json.loads(Path(delivery.note(code)['manifest']).read_bytes())
                copy = root / f'again-{same}.json'
                copy.write_text(json.dumps(dict(manifest, revision=revision or manifest['revision'])))
                again.write_text(code.read_text().replace(delivery.note(code)['manifest'], str(copy)))
                rounds = [dict(entry, path=str(again)) if entry['path'] == str(code) else entry for entry in closure['rounds']]
                later = dict(brief, rounds=[*last, str(again)]), dict(closure, rounds=rounds), root
                if same:
                    self.assertEqual(reviews.looked(*later), stays)
                else:
                    with self.assertRaisesRegex(ValueError, 'after the last look'):
                        reviews.looked(*later)
            again.unlink()
            self.assertIsNone(reviews.looked(dict(brief, last_look=None), closure, root))
            self.grant('file-issues', tickets=[self.ticket])
            self.file('--unmerged')
            self.assertEqual(reviews.unended(stays, look, root), [])
            self.assertEqual(reviews.unended(stays, 'another ruling', root), ['T1', 'T2'])


class RealRoundTest(CheckedFixture):
    def judged(self, path, **about):
        """What the verifier says, with a claim beside each dispatch that this fixture never launched."""
        review = delivery.note(path)
        with self.claimed(path):
            return reviews.approved(review, **about), reviews.rejected(review, **about), len(reviews.originals(review))

    def test_the_verifier_and_the_factory_agree_on_real_originals(self):
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'BLOCK', ref(a))])
        self.refused_gate(path)
        self.assertEqual(self.judged(path), (False, True, 3))
        path = self.round_of_tests('second', role='fixer')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'CLOSED'), item('T2', 'LATER', ref(a))])
        self.gate(path)
        self.assertEqual(self.judged(path, ruled=True), (True, False, 3))
