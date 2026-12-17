"""Launch claims and settlement.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest, never
from factorylib.delivery import assignment as model


ITEM = {'dispatch': '/d.md', 'outcome': '/o.md', 'assignment': 'a1', 'writer': 'w1', 'sha256': SHA, 'role': 'author'}


class LaunchTest(ModelTest):
    def test_launch_identity_and_claim(self):
        model.check_launch_identity(ITEM)
        with self.refused('invalid_assignment'):
            model.check_launch_identity({**ITEM, 'writer': None})
        claim = {'dispatch': '/d.md', 'outcome': '/o.md', 'assignment': 'a1', 'name': 'w1'}
        identity = model.launch_identity('/d.md', ITEM)
        self.assertEqual(identity, claim)
        self.assertEqual(model.launch_identity('/t.md', {'outcome': '/o.md', 'assignment': 'a1', 'orchestrator': 'o'})['name'], 'o')
        model.check_launch_claim(claim, identity)
        with self.refused('launch_claim_invalid', 'Malformed'):
            model.check_launch_claim([], identity)
        for changed in ({'name': 'w2'}, {'state': 'unknown'}, {'status': 'unknown'}):
            with self.subTest(changed=changed), self.refused('launch_claim_invalid'):
                model.check_launch_claim({**claim, **changed}, identity)

    def test_every_launch_claim_proves_its_identity(self):
        # ADR-013: a legacy claim (no execution id) is checked as far as it carries identity. Only a legacy
        # ticket claim may lack its assignment, which ticket claims never recorded before the protocol.
        legacy = {'dispatch': '/d.md', 'outcome': '/o.md', 'name': 'w1'}
        identity = model.launch_identity('/d.md', ITEM)
        model.check_launch_claim(legacy, identity, ticket=True)
        for claim, ticket in (({**legacy, 'name': 'other'}, True), ({**legacy, 'outcome': '/x.md'}, True),
                              ({**legacy, 'assignment': 'a2'}, True), (legacy, False),
                              ({**legacy, 'generation': 1}, True)):
            with self.subTest(claim=claim, ticket=ticket), self.refused('launch_claim_invalid', 'differs'):
                model.check_launch_claim(claim, identity, ticket=ticket)

    def test_a_settlement_matches_the_attempt_it_retires(self):
        never = {'never_launched': True, 'claim_sha256': None, 'dispatch_sha256': SHA, 'dispatch': '/d.md',
                 'authorized': True, 'reason': 'obsolete', 'receipt_sha256': None, 'rejected_sha256': None}
        model.check_settlement(never, ITEM, None, None, None, None)
        with self.refused('launch_conflict'):
            model.check_settlement(never, ITEM, 'submitted', None, None, None)
        rejected = {**never, 'never_launched': False, 'claim_sha256': 'c' * 64, 'rejected_sha256': 'd' * 64,
                    'violation': 'invalid_receipt'}
        with self.refused('launch_conflict'):
            model.check_settlement(rejected, ITEM, None, 'c' * 64, 'd' * 64, None)
        model.check_settlement({**rejected, 'writer_inactive': True}, ITEM, None, 'c' * 64, 'd' * 64, None)

    def test_launch_state_and_claimed_attempts(self):
        model.check_launch_state(None, None, False)
        model.check_launch_state('submitted', SHA, True)
        for state, claim, outcome in (('active', None, False), ('not_started', SHA, False), ('not_started', None, True)):
            with self.subTest(state=state), self.refused('launch_state_unknown'):
                model.check_launch_state(state, claim, outcome)
        self.assertTrue(model.claimed(ITEM, None, SHA))
        self.assertTrue(model.claimed(ITEM, 'submitted', None))
        self.assertTrue(model.claimed({**ITEM, 'outcome_sha256': SHA}, None, None))
        self.assertFalse(model.claimed(ITEM, 'not_started', None))

    def test_dispatch_identity_and_binding(self):
        fields = {'record': 'r', 'gate': 'code', 'scope': 'ticket', 'round': 1, 'role': 'author', 'attempt': 1,
                  'assignment': 'a1', 'writer': 'w1'}
        model.check_dispatch_identity(fields)
        for changed in ({'round': 0}, {'role': 'planner'}, {'attempt': '1'}, {'record': None}):
            with self.subTest(changed=changed), self.refused('invalid_dispatch'):
                model.check_dispatch_identity({**fields, **changed})
        model.check_dispatch_binding({'mode': 'light', 'binding': SHA})
        with self.refused('invalid_dispatch'):
            model.check_dispatch_binding({'mode': 'other', 'binding': SHA})
        with self.refused('invalid_dispatch'):
            model.check_dispatch_binding({'mode': 'full', 'binding': 'x'})

    def test_retirement_preconditions(self):
        model.require_retirable('obsolete', True, ITEM, True)
        for reason, safe, item, authorized in ((' ', True, ITEM, True), ('r', False, ITEM, True),
                                               ('r', True, {**ITEM, 'outcome_sha256': SHA}, True), ('r', True, ITEM, False)):
            with self.refused('launch_conflict'):
                model.require_retirable(reason, safe, item, authorized)
        model.require_claimed_producer(SHA, True, 'fixer')
        with self.refused('launch_conflict', 'claimed producer'):
            model.require_claimed_producer(SHA, True, 'verifier')
        model.require_complete_original({'status': 'COMPLETE'})
        with self.refused('launch_conflict', 'blocked'):
            model.require_complete_original({'status': 'BLOCKED'})
        model.require_never_launched(None, 'not_started', False, None, False, None)
        for changed in ((SHA, None, False, None, False, None), (None, None, True, None, False, None),
                        (None, None, False, b'r', False, None), (None, None, False, None, True, None)):
            with self.refused('launch_conflict', 'prior launch'):
                model.require_never_launched(*changed)

    def test_settlement_eligibility_asks_the_never_launched_rule(self):
        observed = dict(claim=False, host=False, launch_state=None, outcome=False, receipt=False, settled=False,
                        execution='legacy')
        self.assertEqual(model.never_launched_settlement(observed), dict(eligible=True, observed=observed))
        for key, value in (('claim', True), ('host', True), ('outcome', True), ('receipt', True), ('settled', True),
                           ('launch_state', 'reserved'), ('execution', 'reserved')):
            with self.subTest(key=key):
                self.assertFalse(model.never_launched_settlement(dict(observed, **{key: value}))['eligible'])

    def test_retiring_an_unsupported_original_confirms_the_inactive_writer(self):
        self.assertFalse(model.needs_inactive_writer(True, True, None, False, None))
        self.assertFalse(model.needs_inactive_writer(False, False, SHA, False, None))
        self.assertTrue(model.needs_inactive_writer(False, True, SHA, False, None))
        self.assertTrue(model.needs_inactive_writer(False, False, None, False, None))
        model.require_inactive_writer({'rejected_sha256': SHA}, True, SHA)
        model.require_inactive_writer({'receipt_sha256': SHA}, True, SHA)
        with self.refused('launch_conflict', 'inactive writer'):
            model.require_inactive_writer({'rejected_sha256': SHA}, False, SHA)
        with self.refused('launch_conflict'):
            model.require_inactive_writer({'rejected_sha256': SHA}, True, 'b' * 64)

    def test_exclusive_writers(self):
        ledger = {'record': 'r', 'round': 1, 'assignments': [], 'gate': 'code', 'scope': 'ticket'}
        model.check_writer_ledger(ledger, 'r')
        with self.refused('invalid_round', 'Malformed writer history'):
            model.check_writer_ledger({**ledger, 'record': 'other'}, 'r')
        model.check_writer_entry({'role': 'author', 'prerequisite': 'p'})
        with self.refused('invalid_assignment'):
            model.check_writer_entry({'role': 'author'})
        fields = {'dispatch': '/d.md', 'prerequisite': 'p'}
        self.assertTrue(model.competing_writer({'dispatch': '/e.md', 'role': 'fixer', 'prerequisite': 'p'}, fields))
        self.assertFalse(model.competing_writer({'dispatch': '/d.md', 'role': 'fixer', 'prerequisite': 'p'}, fields))
        self.assertFalse(model.competing_writer({'dispatch': '/e.md', 'role': 'verifier', 'prerequisite': 'p'}, fields))
        self.assertFalse(model.competing_writer({'dispatch': '/e.md', 'role': 'fixer', 'prerequisite': 'q'}, fields))

    def test_lane_attempts(self):
        self.assertEqual(model.lane_attempt({'attempt': 1}, 2, 'p'), 'earlier')
        self.assertEqual(model.lane_attempt({'attempt': 2, 'prerequisite': 'p'}, 2, 'p'), 'current')
        with self.refused('dispatch_stale'):
            model.lane_attempt({'attempt': 3}, 2, 'p')
        for changed in ({'launch_state': 'submitted'}, {'outcome_sha256': SHA}, {'prerequisite': 'q'}):
            with self.subTest(changed=changed), self.refused('dispatch_held'):
                model.lane_attempt({'attempt': 2, 'prerequisite': 'p', **changed}, 2, 'p')

    def test_review_tokens(self):
        model.require_review_token(None, {'action': 'start', 'token': 't'})
        model.require_review_token('t', {'action': 'continue', 'token': 't'})
        with self.refused('review_stale'):
            model.require_review_token(None, {'action': 'continue', 'token': 't'})
        with self.refused('review_stale'):
            model.require_review_token('u', {'action': 'start', 'token': 't'})
        self.assertTrue(model.binds_review_token('contextual-a', None, 'run', False))
        self.assertTrue(model.binds_review_token('contextual-a', None, None, True))
        self.assertFalse(model.binds_review_token('contextual-a', None, None, False))
        self.assertFalse(model.binds_review_token('fresh-b', 't', 'run', True))

    def test_launch_view(self):
        self.assertEqual(model.launch_view('code', 'ticket', 'author'),
                         dict(assignment_role='author', role='implementation', review_mode=None))
        self.assertEqual(model.launch_view('tests', 'plan', 'author'),
                         dict(assignment_role='planner', role='planning', review_mode=None))
        self.assertEqual(model.launch_view('architecture', 'ticket', 'fixer'),
                         dict(assignment_role='fixer', role='planning', review_mode=None))
        self.assertEqual(model.launch_view('code', 'ticket', 'contextual-a'),
                         dict(assignment_role='reviewer', role='review', review_mode='contextual'))


if __name__ == '__main__':
    unittest.main()
