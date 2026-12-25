"""Launch claims and settlement.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest, never
from factorylib.delivery import assignment as model


ITEM = {'dispatch': '/d.md', 'outcome': '/o.md', 'assignment': 'a1', 'writer': 'w1', 'sha256': SHA, 'role': 'author'}


class LaunchTest(ModelTest):
    def test_launch_identity(self):
        model.check_launch_identity(ITEM)
        for item in ('a1', {**ITEM, 'writer': None}):
            with self.subTest(item=item), self.refused('invalid_assignment'):
                model.check_launch_identity(item)
        self.assertEqual(model.launch_identity('/d.md', ITEM),
                         {'dispatch': '/d.md', 'outcome': '/o.md', 'assignment': 'a1', 'name': 'w1'})
        self.assertEqual(model.launch_identity('/d.md', {**ITEM, 'orchestrator': 'o'})['name'], 'o')

    def test_every_launch_claim_proves_its_identity(self):
        # ADR-013: a legacy claim (no execution id) is checked as far as it carries identity. Only a legacy
        # ticket claim may lack its assignment, which ticket claims never recorded before the protocol.
        legacy = {'dispatch': '/d.md', 'outcome': '/o.md', 'name': 'w1'}
        identity = model.launch_identity('/d.md', ITEM)
        model.check_launch_claim(identity, identity)
        model.check_launch_claim(legacy, identity, ticket=True)
        for claim in ([], {**identity, 'state': 'unknown'}, {**identity, 'status': 'unknown'}):
            with self.subTest(claim=claim), self.refused('launch_claim_invalid', 'Malformed or unknown'):
                model.check_launch_claim(claim, identity)
        for claim, kind in (({**identity, 'name': 'other'}, {}), (legacy, {}), ({**legacy, 'name': 'other'}, {'ticket': True}),
                            ({**legacy, 'outcome': '/x.md'}, {'ticket': True}), ({**legacy, 'assignment': 'a2'}, {'ticket': True}),
                            ({**legacy, 'generation': 1}, {'ticket': True}),
                            ({'dispatch': '/d.md', 'outcome': '/o.md'}, {'ticket': True})):
            with self.subTest(claim=claim, kind=kind), self.refused('launch_claim_invalid', 'differs'):
                model.check_launch_claim(claim, identity, **kind)

    def test_a_settlement_matches_the_attempt_it_retires(self):
        claim, rejected, receipt = 'c' * 64, 'd' * 64, 'e' * 64
        confirmed = {'dispatch_sha256': SHA, 'dispatch': '/d.md', 'authorized': True, 'reason': 'obsolete'}
        unlaunched = ({**confirmed, 'never_launched': True}, ITEM, None, None, None, None)
        unsupported = ({**confirmed, 'claim_sha256': claim, 'rejected_sha256': rejected, 'violation': 'invalid_receipt',
                        'writer_inactive': True}, ITEM, 'submitted', claim, rejected, None)
        unclaimed = ({**confirmed, 'rejected_sha256': rejected, 'writer_inactive': True}, ITEM, None, None, rejected, None)
        incomplete = ({**confirmed, 'claim_sha256': claim, 'rejected_sha256': rejected, 'receipt_sha256': receipt,
                       'violation': 'incomplete_work', 'writer_inactive': True}, ITEM, None, claim, rejected, receipt)
        for settlement in (unlaunched, unsupported, unclaimed, incomplete):
            model.check_settlement(*settlement)
        for (fields, item, *attempt), changed, item_changed, *replaced in (
                (unlaunched, {'never_launched': False}, {}), (unlaunched, {'dispatch_sha256': claim}, {}),
                (unlaunched, {'dispatch': '/e.md'}, {}), (unlaunched, {'authorized': 'yes'}, {}),
                (unlaunched, {'reason': None}, {}), (unlaunched, {'reason': ' '}, {}),
                (unlaunched, {'claim_sha256': claim}, {}), (unlaunched, {'rejected_sha256': rejected}, {}),
                (unlaunched, {'receipt_sha256': receipt}, {}), (unlaunched, {}, {'outcome_sha256': SHA}),
                (unlaunched, {}, {}, 'submitted', None, None, None),
                (unsupported, {'writer_inactive': False}, {}), (unclaimed, {'writer_inactive': False}, {}),
                (incomplete, {'writer_inactive': False}, {}), (incomplete, {}, {'role': 'verifier'}),
                (incomplete, {'claim_sha256': None}, {}, None, None, rejected, receipt),
                (incomplete, {'rejected_sha256': None}, {}, None, claim, None, receipt),
                (incomplete, {'receipt_sha256': None}, {}, None, claim, rejected, None)):
            with self.subTest(fields=fields, changed=changed, item=item_changed, attempt=replaced), self.refused('launch_conflict'):
                model.check_settlement({**fields, **changed}, {**item, **item_changed}, *(replaced or attempt))

    def test_launch_state_and_claimed_attempts(self):
        model.check_launch_state(None, None, False)
        model.check_launch_state('not_started', None, False)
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
        for changed in ({'record': None}, {'gate': None}, {'scope': None}, {'round': 0}, {'round': True}, {'role': 'planner'},
                        {'attempt': 0}, {'attempt': '1'}, {'assignment': None}, {'writer': None}):
            with self.subTest(changed=changed), self.refused('invalid_dispatch'):
                model.check_dispatch_identity({**fields, **changed})
        for name in ('assignment', 'writer'):
            with self.subTest(name=name), self.refused('invalid_component'):
                model.check_dispatch_identity({**fields, name: '../a'})
        model.check_dispatch_binding({'mode': 'light', 'binding': SHA})
        for changed in ({'mode': 'other'}, {'binding': 'x'}, {'binding': None}):
            with self.subTest(changed=changed), self.refused('invalid_dispatch'):
                model.check_dispatch_binding({'mode': 'light', 'binding': SHA, **changed})

    def test_retirement_preconditions(self):
        model.require_retirable('obsolete', True, ITEM, True)
        for reason, safe, item, authorized in ((' ', True, ITEM, True), ('r', False, ITEM, True),
                                               ('r', True, {**ITEM, 'outcome_sha256': SHA}, True), ('r', True, ITEM, False)):
            with self.refused('launch_conflict'):
                model.require_retirable(reason, safe, item, authorized)
        model.require_claimed_producer(SHA, True, 'fixer')
        for handoff in ((None, True, 'fixer'), (SHA, False, 'fixer'), (SHA, True, 'verifier')):
            with self.subTest(handoff=handoff), self.refused('launch_conflict', 'claimed producer'):
                model.require_claimed_producer(*handoff)
        model.require_complete_original({'status': 'COMPLETE'})
        with self.refused('launch_conflict', 'blocked'):
            model.require_complete_original({'status': 'BLOCKED'})
        model.require_never_launched(None, 'not_started', False, None, False, None)
        for changed in ((SHA, None, False, None, False, None), (None, None, True, None, False, None),
                        (None, None, False, b'r', False, None), (None, None, False, None, True, None),
                        (None, None, False, None, False, SHA)):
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
        self.assertTrue(model.needs_inactive_writer(False, False, SHA, True, None))
        self.assertTrue(model.needs_inactive_writer(False, False, SHA, False, SHA))
        model.require_inactive_writer({'rejected_sha256': SHA}, True, SHA)
        model.require_inactive_writer({'receipt_sha256': SHA}, True, SHA)
        with self.refused('launch_conflict', 'inactive writer'):
            model.require_inactive_writer({'rejected_sha256': SHA}, False, SHA)
        with self.refused('launch_conflict'):
            model.require_inactive_writer({'rejected_sha256': SHA}, True, 'b' * 64)

    def test_exclusive_writers(self):
        ledger = {'record': 'r', 'round': 1, 'assignments': [{}], 'gate': 'code', 'scope': 'ticket'}
        model.check_writer_ledger(ledger, 'r')
        # ADR-013: the dispatch surface once accepted a ledger with only its record and list.
        for changed in ({'record': 'other'}, {'round': '1'}, {'assignments': None}, {'assignments': ['x']}, {'gate': None},
                        {'scope': None}):
            with self.subTest(changed=changed), self.refused('invalid_round', 'Malformed writer history'):
                model.check_writer_ledger({**ledger, **changed}, 'r')
        model.check_writer_entry({'role': 'author', 'prerequisite': 'p'})
        for entry in ('a1', {'role': 'author'}, {'role': 'planner', 'prerequisite': 'p'}):
            with self.subTest(entry=entry), self.refused('invalid_assignment'):
                model.check_writer_entry(entry)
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
        self.assertTrue(model.binds_review_token('contextual-a', 't', None, False))
        self.assertTrue(model.binds_review_token('contextual-a', None, 'run', False))
        self.assertTrue(model.binds_review_token('contextual-a', None, None, True))
        self.assertFalse(model.binds_review_token('contextual-a', None, None, False))
        self.assertFalse(model.binds_review_token('fresh-b', 't', 'run', True))

    def test_launch_view(self):
        self.assertEqual(model.launch_view('code', 'ticket', 'author'),
                         dict(assignment_role='author', role='implementation', review_mode=None))
        self.assertEqual(model.launch_view('tests', 'ticket', 'author')['role'], 'implementation')
        self.assertEqual(model.launch_view('tests', 'plan', 'author'),
                         dict(assignment_role='planner', role='planning', review_mode=None))
        self.assertEqual(model.launch_view('architecture', 'ticket', 'fixer'),
                         dict(assignment_role='fixer', role='planning', review_mode=None))
        self.assertEqual(model.launch_view('code', 'ticket', 'contextual-a'),
                         dict(assignment_role='reviewer', role='review', review_mode='contextual'))


if __name__ == '__main__':
    unittest.main()
