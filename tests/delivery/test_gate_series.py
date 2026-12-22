"""The GateRound model decides the contextual review series: reservations, hosts, successors and routes."""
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
        fields = {'run': 'run', 'ticket': 't', 'gate': 'code', 'binding': A, 'round': 2, 'scope': 'ticket'}
        item = {'dispatch': '/d', 'writer': 'w', 'assignment': 'a', 'attempt': 1, 'outcome': '/o', 'sha256': B}
        audits = []
        expected = gate.expected_reservation(fields, item, 'series', lambda path: audits.append(path) or C)
        self.assertEqual((expected['round'], expected['attempt'], expected['audit_digest'], audits),
                         ('2', '1', C, ['/d.audit.json']))
        self.assertEqual(expected['review_pair_id'], gate.fingerprint('run', 't', 'code', '2', A))

    def test_host_and_settlement(self):
        match = ('w1:p1', 'w1')
        self.assertTrue(gate.valid_host(host(), match, 'reviewer', A))
        self.assertFalse(gate.valid_host(host(session='bad session'), match, 'reviewer', A))
        self.assertFalse(gate.valid_host(host(), None, 'reviewer', A))
        receipt = dict(host(), assignment='a', turn='t1', reservationDigest=B, hostDigest=C, verdictDigest=A)
        gate.check_settlement(receipt, host(), 'a', A, B, C)
        self.refuses('review_held', gate.check_settlement, receipt, host(), 'a', None, B, C)
        self.refuses('review_held', gate.check_settlement, {**receipt, 'turn': ' '}, host(), 'a', A, B, C)

    def test_unstarted(self):
        info = {'state': 'retired', 'outcome_sha256': None, 'receipt_sha256': None}
        self.assertTrue(gate.unstarted(info))
        self.assertFalse(gate.unstarted({**info, 'record_sha256': A}))

    def test_successor_restart_and_continuation(self):
        fields, item = {'round': 2, 'binding': A}, {'attempt': 1, 'assignment': 'b', 'writer': 'reviewer'}
        gate.check_successor(fields, item, (1, 1), ('a', 1), B)
        self.refuses('review_held', gate.check_successor, fields, item, (2, 1), ('a', 1), A)
        self.refuses('review_held', gate.check_successor, {**fields, 'round': 1}, {**item, 'attempt': 2}, (1, 1),
                     ('a', 1), B)
        gate.check_restart({'restart_reason': 'retired'}, {'retirement_digest': A})
        self.refuses('review_held', gate.check_restart, {'restart_reason': 'pane_lost'}, {'retirement_digest': A})
        self.refuses('review_held', gate.check_restart, {'restart_reason': 'pane_lost'}, None)
        self.refuses('review_held', gate.check_restart_approval, 'x')
        self.refuses('review_held', gate.check_review_token, 'x')
        self.refuses('review_held', gate.check_fresh_writer, 'w', {'w'})
        self.refuses('review_held', gate.check_fresh_session, 's', {'s'})
        settled = {'preceding_verdict_digest': A, 'settlement_digest': B}
        gate.check_continuation(item, host(), fields, (1, 1), ('a', 1), settled)
        self.refuses('review_held', gate.check_continuation, item, host(), fields, (2, 1), ('a', 1), settled)
        self.refuses('review_held', gate.check_continuation, item, host(), fields, (1, 1), ('a', 1),
                     {'preceding_verdict_digest': A})

    def test_an_accepted_verdict_without_its_settlement(self):
        # ADR-043: only proof that the reviewer is gone replaces it; a session that may run holds the series.
        lost, settled = {'preceding_verdict_digest': A}, {'preceding_verdict_digest': A, 'settlement_digest': B}
        for runtime, instance in (('missing', 'gone'), ('missing', 'different_boot')):
            route = gate.contextual_route(lost, 'released', runtime, instance)
            self.assertEqual((route['action'], route['restart_reason']), ('replace', 'pane_lost'))
        self.assertEqual(gate.contextual_route(lost, 'legacy_unknown', 'missing', 'different_boot')['action'],
                         'request_decision')
        self.assertEqual(gate.contextual_route(lost, 'held', 'working', 'live')['action'], 'wait')
        for authority, runtime, instance in (('released', 'settled', 'live'), ('held', 'missing', 'live'),
                                             ('held', 'unknown', 'different_boot'), ('held', 'missing', 'unknown')):
            route = gate.contextual_route(lost, authority, runtime, instance)
            self.assertEqual((route['action'], 'turn is not settled' in route['reason']), ('hold', True))
        self.assertEqual(gate.contextual_route(settled, 'released', 'settled', 'live')['action'], 'continue')
        self.assertIsNone(gate.unsettled_turn({'retirement_digest': A}, 'unknown', None))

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
        go = gate.series_decision(dict(action='continue', writer='original', round='later', reason='ok'),
                                  dict(previous), {'path': '/session'}, target, names={'w1'}, round_number=1,
                                  assignment='a', invalid=False)
        self.assertEqual((go['action'], go['session_file']), ('continue', '/session'))
        self.assertNotIn('writer', go)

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
        self.assertTrue(set(gate.CAUSES) >= {'round_order', 'assignment_reused', 'writer_mismatch', 'model_mismatch'})

    def test_dispatch_and_launch(self):
        target = {'role': 'contextual-a', 'mode': 'full', 'writer': 'reviewer', 'model': None}
        gate.check_contextual_dispatch(target, True)
        self.refuses('review_held', gate.check_contextual_dispatch, target, False)
        self.refuses('review_held', gate.check_contextual_dispatch, {**target, 'writer': 'Bad'}, True)
        self.refuses('review_held', gate.check_retry_model, 'other', target)
        decision = {'action': 'request_decision', 'reason': 'confirm'}
        self.assertEqual(self.refuses('review_held', gate.check_launch, decision).args[0], 'confirm')
        gate.owner_approved(decision, A)
        self.assertEqual((decision['action'], decision['restart_approval_digest']), ('replace', A))
        gate.check_launch(decision)


if __name__ == '__main__':
    unittest.main()
