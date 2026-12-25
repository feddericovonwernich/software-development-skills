"""The GateRound model decides the contextual review series: reservations, hosts, successors and routes."""
import hashlib
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import gate
from support.gate import A, B, C, FailureCase


def host(**extra):
    return {'pane': 'w1:p1', 'workspace': 'w1', 'name': 'reviewer', 'reservationDigest': A, 'session': 's-1',
            'instance': {}, **extra}


class ContextualSeriesTest(FailureCase):
    def test_fingerprint_and_reservation(self):
        self.assertEqual(gate.fingerprint('run', 1), gate.fingerprint('run', 1))
        self.assertNotEqual(gate.fingerprint('run', 1), gate.fingerprint('run', '1'))
        # The extension hashes JSON.stringify(values), which keeps non-ASCII text.
        self.assertEqual(gate.fingerprint('é', '1'), hashlib.sha256('["é","1"]'.encode()).hexdigest())
        fields = {'run': 'run', 'ticket': 't', 'gate': 'code', 'binding': A, 'round': 2, 'scope': 'ticket'}
        item = {'dispatch': '/d', 'writer': 'w', 'assignment': 'a', 'attempt': 1, 'outcome': '/o', 'sha256': B}
        audits = []
        expected = gate.expected_reservation(fields, item, 'series', lambda path: audits.append(path) or C)
        self.assertEqual((expected['round'], expected['attempt'], expected['audit_digest'], audits),
                         ('2', '1', C, ['/d.audit.json']))
        self.assertEqual(expected['review_pair_id'], gate.fingerprint('run', 't', 'code', '2', A))

    def test_host_and_settlement(self):
        match = ('w1:p1', 'w1')
        self.false_each(lambda item: gate.valid_host(item, match, 'reviewer', A), host(), {'session': 'bad session'},
                        {'workspace': 'w2'}, {'name': 'other'}, {'reservationDigest': B}, {'instance': None})
        self.assertFalse(gate.valid_host(host(), None, 'reviewer', A))
        receipt = dict(host(), assignment='a', turn='t1', reservationDigest=B, hostDigest=C, verdictDigest=A)
        gate.check_settlement(receipt, host(), 'a', A, B, C)
        self.refuses('review_held', gate.check_settlement, receipt, host(), 'a', None, B, C)
        for turn in (' ', 5):
            self.refuses('review_held', gate.check_settlement, {**receipt, 'turn': turn}, host(), 'a', A, B, C)

    def test_unstarted(self):
        info = {'state': 'retired', 'outcome_sha256': None, 'receipt_sha256': None}
        self.false_each(gate.unstarted, info, {'state': 'active'}, {'record_sha256': A}, {'outcome_sha256': A},
                        {'receipt_sha256': A})

    def test_replaces(self):
        previous = {'restart_from': '/d', 'preceding_reservation_digest': A}
        self.assertFalse(gate.replaces(previous, previous))
        self.false_each(lambda item: gate.replaces(item, previous), {**previous, 'restart_reason': 'pane_lost'},
                        {'restart_from': '/e'}, {'preceding_reservation_digest': B})

    def test_successor_restart_and_continuation(self):
        fields, item = {'round': 2, 'binding': A}, {'attempt': 1, 'assignment': 'b', 'writer': 'reviewer'}
        gate.check_successor(fields, item, (1, 1), ('a', 1), B)
        gate.check_successor(fields, {**item, 'attempt': 4}, (2, 3), ('b', 3), A)
        for name, attempt, ordinal, prior_key, prior_binding in (
                ('not later', 1, (2, 1), ('a', 1), A), ('the same assignment and attempt', 1, (1, 1), ('b', 1), A),
                ('its round rebound', 4, (2, 3), ('b', 3), B)):
            with self.subTest(name):
                self.refuses('review_held', gate.check_successor, fields, {**item, 'attempt': attempt}, ordinal,
                             prior_key, prior_binding)
        gate.check_restart({'restart_reason': 'retired'}, {'retirement_digest': A})
        gate.check_restart({'restart_reason': 'pane_lost'}, {'predecessor_name': 'w1'})
        for reason, previous in (('pane_lost', {'retirement_digest': A}), ('retired', {'predecessor_name': 'w1'}),
                                 ('other', {'predecessor_name': 'w1'}), ('pane_lost', None)):
            self.refuses('review_held', gate.check_restart, {'restart_reason': reason}, previous)
        self.refuses('review_held', gate.check_restart_approval, 'x')
        self.refuses('review_held', gate.check_review_token, 'x')
        self.refuses('review_held', gate.check_fresh_writer, 'w', {'w'})
        self.refuses('review_held', gate.check_fresh_session, 's', {'s'})
        settled = {'preceding_verdict_digest': A, 'settlement_digest': B}
        gate.check_continuation(item, host(), fields, (1, 2), ('a', 1), settled)
        for ordinal, writer, assignment, previous in (((2, 1), 'reviewer', 'a', settled), ((1, 2), 'other', 'a', settled),
                                                      ((1, 2), 'reviewer', 'b', settled),
                                                      ((1, 2), 'reviewer', 'a', {'preceding_verdict_digest': A})):
            with self.subTest(ordinal=ordinal, writer=writer, assignment=assignment):
                self.refuses('review_held', gate.check_continuation, item, host(name=writer), fields, ordinal,
                             (assignment, 1), previous)

    def test_the_route_after_the_last_reviewer(self):
        settled, retired = {'predecessor_name': 'w1'}, {'retirement_digest': A}
        # ADR-043: only proof that the reviewer of an accepted verdict without its settlement is gone replaces it; a
        # session that may run holds the series.
        lost = {'preceding_verdict_digest': A}
        for previous, authority, runtime, instance, expected in (
                (settled, 'held', 'working', 'live', ('wait', None)), (settled, 'held', 'blocked', 'live', ('wait', None)),
                (settled, 'held', 'working', 'gone', ('hold', None)), (settled, 'held', 'settled', 'live', ('hold', None)),
                (settled, 'released', 'settled', 'live', ('continue', None)),
                (settled, 'legacy_unknown', 'missing', 'different_boot', ('request_decision', None)),
                (settled, 'released', 'missing', 'gone', ('replace', 'pane_lost')),
                (retired, 'released', 'settled', 'live', ('replace', 'retired')),
                (retired, 'legacy_unknown', 'missing', 'gone', ('replace', 'retired')),
                ({**lost, 'settlement_digest': B}, 'released', 'settled', 'live', ('continue', None)),
                (lost, 'released', 'missing', 'gone', ('replace', 'pane_lost')),
                (lost, 'released', 'missing', 'different_boot', ('replace', 'pane_lost')),
                (lost, 'legacy_unknown', 'missing', 'different_boot', ('request_decision', None)),
                (lost, 'held', 'working', 'live', ('wait', None)), (lost, 'released', 'settled', 'live', ('hold', None)),
                (lost, 'held', 'missing', 'live', ('hold', None)), (lost, 'held', 'unknown', 'different_boot', ('hold', None)),
                (lost, 'held', 'missing', 'unknown', ('hold', None))):
            with self.subTest(previous=previous, authority=authority, runtime=runtime, instance=instance):
                route = gate.contextual_route(previous, authority, runtime, instance)
                self.assertEqual((route['action'], route.get('restart_reason')), expected)
                if previous is lost and route['action'] == 'hold':
                    self.assertIn('turn is not settled', route['reason'])
        self.assertIsNone(gate.unsettled_turn(retired, 'unknown', None))

    def test_series_decisions(self):
        self.assertEqual(gate.first_route(), dict(action='start', writer='fresh', used_writers=[],
                                                  reason='First contextual review in the series'))
        previous = {'predecessor_name': 'w1'}
        route = dict(action='replace', writer='fresh', reason='gone')
        nxt = gate.series_decision(route, dict(previous), None, {'dispatch': None}, names={'w1'}, round_number=1,
                                   assignment='a', invalid=False)
        self.assertEqual((nxt['predecessor'], nxt['previous_round'], nxt['used_writers']), ('w1', 1, ['w1']))
        held = gate.series_decision(route, dict(previous), None, {'dispatch': '/d', 'writer': 'w1'}, names={'w1'},
                                    round_number=1, assignment='a', invalid=False)
        self.assertEqual((held['action'], held['required_action']), ('hold', 'replace'))
        target = {'dispatch': '/d', 'writer': 'w1', 'round': 2, 'assignment': 'b'}
        # Only a continuation takes the session and harness of the original.
        refs = {'path': '/session', 'harness': 'omp'}
        for action, writer, known, kept in (('continue', 'original', refs, {'session_file': '/session', 'harness': 'omp'}),
                                            ('continue', 'original', {}, {}), ('replace', 'fresh', refs, {})):
            with self.subTest(action=action, refs=known):
                decision = gate.series_decision(
                    dict(action=action, writer=writer, round='later', reason='ok'), dict(previous), known,
                    dict(target, writer='w1' if action == 'continue' else 'w2'), names={'w1'}, round_number=1,
                    assignment='a', invalid=False)
                self.assertEqual(decision, {**previous, 'action': action, 'reason': 'ok', **kept})

    def test_admission_causes(self):
        previous = {'predecessor_name': 'w1'}
        go = dict(action='continue', writer='original', round='later', reason='ok')
        target = {'dispatch': '/d', 'writer': 'w1', 'round': 2, 'assignment': 'b'}

        def held(route, invalid=False, **changes):
            decision = gate.admit_contextual(route, dict(target, **changes), previous, names={'w1'}, round_number=1,
                                             assignment='a', invalid=invalid)
            return decision and (decision['cause'], decision['required_action'])
        self.assertIsNone(held(go))
        self.assertEqual(held(go, invalid=True), ('host_invalidated', 'reconcile_host'))
        self.assertEqual(held(go, round=1), ('round_order', 'open_round'))
        self.assertEqual(held(go, round=1, writer='w2'), ('round_order', 'open_round'))
        self.assertEqual(held(go, assignment='a'), ('assignment_reused', 'open_round'))
        self.assertEqual(held(go, writer='w2'), ('writer_mismatch', 'continue'))
        self.assertEqual(held(go, model='m'), ('model_mismatch', 'continue'))
        fresh = dict(action='replace', writer='fresh', reason='gone')
        self.assertEqual(held(fresh), ('writer_mismatch', 'replace'))
        self.assertIsNone(held(fresh, writer='w2'))

    def test_impossible_under_every_route(self):
        self.assertIsNone(gate.ledger_facts(None, names=set(), round_number=None, assignment=None))
        live = gate.ledger_facts({'predecessor_name': 'w1'}, names={'w0', 'w1'}, round_number=3, assignment='a')
        retired = gate.ledger_facts({'predecessor_name': 'w1', 'retirement_digest': A}, names={'w0', 'w1'},
                                    round_number=3, assignment='a')
        unstarted = gate.ledger_facts({'predecessor_name': 'w1', 'unstarted': True}, names={'w1'}, round_number=3,
                                      assignment='a')
        target = {'writer': 'w1', 'round': 4, 'assignment': 'b', 'model': None}

        def cause(facts, **changes):
            decision = gate.impossible_contextual(facts, dict(target, **changes))
            return decision and decision['cause']
        self.assertIsNone(cause(None))
        self.assertIsNone(cause(live))
        self.assertIsNone(cause(live, writer='fresh', round=3))  # A replacement may admit a fresh writer.
        self.assertEqual(cause(live, round=3), 'round_order')
        self.assertEqual(cause(live, assignment='a'), 'assignment_reused')
        self.assertEqual(cause(live, model='m'), 'model_mismatch')
        self.assertEqual(cause(live, writer='w0'), 'writer_mismatch')
        self.assertEqual(cause(retired), 'writer_mismatch')
        self.assertEqual(cause(unstarted), 'writer_mismatch')

    def test_the_recommendation_for_a_missing_contextual_verdict(self):
        fields, series = {'round': 3, 'binding': A}, dict(predecessor='w1', previous_assignment='a', reason='ok')

        def recommend(action, previous_round=2, seat=None, used=('w0', 'w1')):
            found = gate.contextual_recommendation('round.md', fields, seat, dict(
                series, action=action, previous_round=previous_round, used_writers=list(used)))
            return {key: value for key, value in found.items() if key not in ('round', 'reason')}
        opening = dict(action='open_round', canBlock=False, binding=A, writer='w1', excludeAssignments=['a'],
                       seats=['contextual-a', 'fresh-b'])
        prepare = dict(action='prepare', canBlock=False, attempt=1, writer=None, excludeWriters=['w0', 'w1'])
        for name, found, expected in (
                ('a continuation in its own round', recommend('continue', 3), {**opening, 'nextRound': 4}),
                ('a continuation in an earlier round', recommend('continue', 5), {**opening, 'nextRound': 6}),
                ('a continuation in a later round', recommend('continue'), {**prepare, 'writer': 'w1', 'excludeWriters': []}),
                ('the next attempt', recommend('replace', 3, {'attempt': 2}), {**prepare, 'attempt': 3}),
                ('the first', recommend('start', used=()), {**prepare, 'excludeWriters': []}),
                ('wait', recommend('wait'), dict(action='wait', canBlock=False)),
                ('confirm', recommend('request_decision'), dict(action='request_decision', canBlock=True))):
            with self.subTest(name):
                self.assertEqual(found, expected)

    def test_dispatch_and_launch(self):
        target = {'role': 'contextual-a', 'mode': 'full', 'writer': 'reviewer', 'model': None}
        self.refuses_each('review_held', lambda item: gate.check_contextual_dispatch(item, True), target,
                          {'writer': 'Bad'}, {'role': 'fresh-b'}, {'mode': 'light'})
        self.refuses('review_held', gate.check_contextual_dispatch, target, False)
        self.refuses('review_held', gate.check_retry_model, 'other', target)
        decision = {'action': 'request_decision', 'reason': 'confirm'}
        self.assertEqual(self.refuses('review_held', gate.check_launch, decision).args[0], 'confirm')
        gate.owner_approved(decision, A)
        self.assertEqual((decision['action'], decision['restart_approval_digest']), ('replace', A))
        gate.check_launch(decision)


if __name__ == '__main__':
    unittest.main()
