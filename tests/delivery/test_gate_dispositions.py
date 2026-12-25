"""The GateRound model decides dispositions: which are recorded, what they bound and the route they open (ADR-017)."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, C, FailureCase

KEY, OTHER = gate.equivalence_key('code', 'ticket', A, B), gate.equivalence_key('code', 'ticket', A, C)


def rejection(disposition, number, role='fresh-b', key=KEY):
    return dict(key=key, disposition=disposition, round=number, role=role)


class DispositionTest(FailureCase):
    def test_which_dispositions_are_recorded(self):
        request = dict(verdict_sha256=A, round='r', binding=B, technical_sha256=C, disposition='disputed_scope',
                       reason=' A later\ngate ', finding_refs=['A1'], decided_by='coordinator')
        recorded = {**request, 'reason': 'A later\ngate'}
        for verdict in ('REQUEST_CHANGES', 'BLOCKED'):
            self.assertEqual(gate.check_disposition(request, {'verdict': verdict}, None), recorded)
        self.refuses('disposition_not_rejection', gate.check_disposition, request, {'verdict': 'APPROVED'}, None)

        def record(fields, existing=None):
            return gate.check_disposition(fields, {'verdict': 'BLOCKED'}, existing)
        self.assertEqual(record({**request, 'question': 'q'}), {**recorded, 'question': 'q'})
        self.refuses_each('invalid_disposition', record, request, {'disposition': 'other'}, message='Use one of')
        self.refuses_each('invalid_disposition', record, {**request, 'reason': 'x' * 600}, {'reason': None},
                          {'reason': ' '}, {'reason': 'x' * 601}, {'reason': 'a\x00b'}, message='reason')
        self.refuses_each('invalid_disposition', record, {**request, 'finding_refs': []}, {'finding_refs': 'A1'},
                          {'finding_refs': [1]}, {'finding_refs': [' ']}, message='Finding references')
        self.assertIs(record(request, recorded), recorded)
        self.refuses('original_mismatch', record, request, {**recorded, 'disposition': 'artifact_defect'})

    def test_a_round_is_routed_by_its_most_concrete_disposition_once_every_seat_has_one(self):
        disputed, defect = {'disposition': 'disputed_scope'}, {'disposition': 'artifact_defect'}
        for records, expected in (([], None), ([defect, None], None), ([disputed], 'disputed_scope'),
                                  ([disputed, defect], 'artifact_defect')):
            self.assertEqual(gate.current_disposition(records), expected)

    def test_the_dispute_bound(self):
        disputed = rejection('disputed_scope', 1)
        for name, rejections, bound in (
                ('first dispute', [disputed], False),
                ('rejected again', [disputed, rejection(None, 2)], True),
                ('disputed again', [disputed, rejection('disputed_timing', 2)], True),
                ('a new judgment', [disputed, rejection('artifact_defect', 2)], False),
                ('nothing disputed before', [rejection('external_hold', 1), rejection(None, 2)], False),
                ('its peer in the same round', [disputed, rejection(None, 1, 'contextual-a')], False),
                ('its peer in an earlier round', [rejection('disputed_scope', 1, 'contextual-a'), rejection(None, 2)], True),
                ('its own seat in the same round', [disputed, rejection(None, 1)], True),
                ('disputed on another binding', [rejection('disputed_scope', 1, key=OTHER), rejection(None, 2)], False),
                ('rejected on another binding', [disputed, rejection(None, 2, key=OTHER)], False)):
            with self.subTest(name):
                self.assertEqual(gate.dispute_bound_reached(rejections, KEY), bound)
                if bound:
                    self.refuses('dispute_bound', gate.check_dispute_bound, rejections, KEY)
                else:
                    gate.check_dispute_bound(rejections, KEY)
        self.assertEqual(gate.open_disputes([disputed, disputed, rejection(None, 2)], 2, KEY), 2)

    def test_the_route_of_each_disposition(self):
        facts = dict(record='r', round='round', number=3, binding='b', roles=['fresh-b'], attempts={'fresh-b': 2},
                     disputes=0, live=None, question=None)
        for disposition, action, actor, can_block, disputed in (
                (None, 'triage', 'coordinator', False, False),
                ('disputed_timing', 'rereview', 'coordinator', False, True),
                ('disputed_scope', 'rereview', 'coordinator', False, True),
                ('artifact_defect', 'correct', 'coordinator', False, False),
                ('incomplete_binding', 'rebind', 'coordinator', False, False),
                ('missing_publication', 'reconcile', 'coordinator', False, False),
                ('external_hold', 'ask', 'owner', True, False)):
            with self.subTest(disposition=disposition):
                route = gate.rejection_route(disposition, facts)
                asked = gate.corrections(route, [dict(sha256='v', verdict='REQUEST_CHANGES', disposition=disposition)])
                self.assertEqual((route['action'], route['actor'], route['canBlock'], route['disputed'], bool(asked)),
                                 (action, actor, can_block, disputed, disposition in (None, 'artifact_defect')))
        waiting = gate.rejection_route('external_hold', dict(facts, question={'path': 'q'}))
        self.assertEqual((waiting['action'], waiting['actor'], waiting['canBlock']), ('hold', 'owner', True))
        for disposition, action in ((None, 'adjudicate'), ('disputed_timing', 'adjudicate'),
                                    ('artifact_defect', 'correct')):
            self.assertEqual(gate.rejection_route(disposition, dict(facts, disputes=1))['action'], action)
        self.assertIn('4', gate.rejection_route('incomplete_binding', facts)['command'])
        for prerequisite, named in ((None, 'PREREQUISITE'), ('ac1-review-b', 'ac1-review-b')):
            route = gate.rejection_route('disputed_scope', dict(facts, prerequisite=prerequisite))
            self.assertEqual(route['command'][-1], named)

    def test_a_dispute_with_a_live_original_opens_the_round_after_both(self):
        facts = dict(record='r', round='round', number=3, binding='b', roles=['contextual-a'], disputes=0)
        for previous, following in ((3, 4), (5, 6)):
            route = gate.rejection_route('disputed_scope', dict(facts, live=dict(
                previous_round=previous, predecessor='w1', previous_assignment='a')))
            self.assertEqual((route['action'], route['nextRound'], route['writer'], route['excludeAssignments']),
                             ('open_round', following, 'w1', ['a']))


class DispositionRecordTest(FailureCase):
    def test_a_record_is_read_back_or_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            outcome = Path(folder, 'verdict.md')
            path = gate.disposition_path(outcome)
            self.assertIsNone(gate.read_disposition(outcome))
            record = {'reason': 'é', 'disposition': 'external_hold'}
            self.assertEqual(gate.render_disposition(record), '{"disposition":"external_hold","reason":"é"}')
            path.write_text(gate.render_disposition(record))
            self.assertEqual(gate.read_disposition(outcome), record)
            for text in ('{', '[]', '{}'):
                path.write_text(text)
                self.assertIn('Malformed', str(self.refuses('invalid_disposition', gate.read_disposition, outcome)))
            path.rename(outcome)
            os.symlink(outcome, path)
            self.assertIn('Unsafe', str(self.refuses('invalid_disposition', gate.read_disposition, outcome)))
            path.unlink()
            path.mkdir()
            self.assertIn('Unsafe', str(self.refuses('invalid_disposition', gate.read_disposition, outcome)))


if __name__ == '__main__':
    unittest.main()
