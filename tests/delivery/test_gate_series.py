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
        gate.check_continuation(item, host(), fields, (1, 1), ('a', 1))
        self.refuses('review_held', gate.check_continuation, item, host(), fields, (2, 1), ('a', 1))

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
