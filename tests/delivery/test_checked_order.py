"""In which order a checked decision goes on: its checker first, then its owner, then new work (ADR-051)."""
import json
from pathlib import Path

from factorylib._layout import layout
from factorylib.cli import _checked, _review_status, _rework, objective
from factorylib.core import Failure
from factorylib.delivery.ticket import read_brief
from support.checked import FIXER_CHECK, CheckedFixture, finding, item, ref
from support.handoff import digest, metadata


class CheckedOrder(CheckedFixture):
    def blockable(self, decision='Count an empty list as zero?'):
        """What the ticket's own block asks: the violation that refuses it, or None."""
        opened = layout('open', str(self.record))
        try:
            objective.require_blockable(opened, read_brief(Path(opened['ticket_run']))[0], decision)
        except Failure as exc:
            return exc.code
        return None

    def nothing_new(self, code):
        self.open_review('tests', self.last_inputs, violation=code)
        self.producing('tests', violation=code)


class CheckedOrderTest(CheckedOrder):
    def test_a_decision_waits_for_its_prepared_checker(self):
        """A round opened under a running checker let its ruling land late, and its gaps then never blocked."""
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        lost = self.prepare_lane(path, 'checker')
        self.nothing_new('ruling_unfinished')
        self.stalled(lost)
        checker = self.prepare_lane(path, 'checker')
        self.nothing_new('ruling_unfinished')
        self.rule(path, [item('T1', 'GAP', ref(a))], prepared=checker)
        self.open_review('tests', self.last_inputs, violation='gaps_unanswered')

    def test_a_checker_never_rules_on_a_superseded_round(self):
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker = self.prepare_lane(path, 'checker')
        registered, fields = path.read_text(), metadata(path)
        fields['assignments'] = [row for row in fields['assignments'] if row['role'] != 'checker']
        path.write_text(f'---\n{json.dumps(fields)}\n---\n')
        newer = self.open_review('tests', self.last_inputs)  # As a build without this rule left it.
        path.write_text(registered)
        self.call('dispatch', 'reserve', checker['dispatch'], '--digest', checker['sha256'], status=1, violation='dispatch_stale')
        self.rule(path, [item('T1', 'GAP', ref(a))], prepared=checker, accept=False)
        self.call('handoff', 'read', path, checker['assignment'], '1')
        self.accepted(checker, status=1, violation='dispatch_stale')
        self.prepare_lane(path, 'checker', status=1, violation='dispatch_stale')
        # The lost ruling strands nothing: it is retired, and the newer round owes its findings.
        self.call('dispatch', 'settle', checker['dispatch'], '--authorized', '--reason', 'A newer round stands',
                  '--writer-inactive', '--digest', digest(Path(checker['outcome'])))
        self.both(newer)
        again = self.prepare_lane(newer, 'checker')
        self.rule(newer, prepared=again, status=1, violation='ruling_incomplete')
        self.rule(newer, [item('T1', 'GAP', ref(a))], prepared=again)
        self.refused_gate(newer)

    def test_an_answered_question_is_judged_before_anything_else(self):
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'OWNER', ref(a))])
        self.owner_says(self.ask_item(path, 'T1'))
        self.nothing_new('ruling_due')
        self.stalled(self.prepare_lane(path, 'checker'))
        self.nothing_new('ruling_due')
        self.rule(path, [item('T1', 'GAP')])
        self.assertEqual(self.next()['action'], 'correct')
        self.producing('tests')

    def test_an_answered_question_of_the_last_allowed_round_is_judged_too(self):
        """At the limit neither a new round nor a grant was possible: the checker had to finish, and nothing said so."""
        old = [digest(self.before_the_rule(f'r{number}')[1]) for number in range(1, 5)]
        path = self.round_of_tests('r5', role='fixer')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'OWNER', ref(a), *old)])
        self.owner_says(self.ask_item(path, 'T1'))
        self.nothing_new('ruling_due')
        self.ask_owner(path, '--rounds', '1', status=1, violation='answer_not_due')
        self.assertEqual(self.next()['command'][3], 'checker')
        self.rule(path, [item('T1', 'BLOCK')])
        self.assertEqual(self.next()['action'], 'limit')
        self.nothing_new('round_limit')
        self.owner_says(self.ask_owner(path, '--rounds', '1'))
        self.producing('tests')

    def test_five_rejections_from_before_the_rule_reach_the_limit_on_every_surface(self):
        for number in range(1, 5):
            path, _ = self.before_the_rule(f'r{number}')
        self.assertEqual(self.next()['action'], 'triage')
        self.assertIsNotNone(self.blockable())
        self.ask_owner(path, '--rounds', '1', status=1, violation='answer_not_due')
        path, _ = self.before_the_rule('r5')
        step = self.next()
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('limit', 'owner', True), step)
        self.assertIsNone(self.blockable())
        self.nothing_new('round_limit')
        self.prepare_lane(path, 'fresh-b', status=1, violation='round_limit')
        self.owner_says(self.ask_owner(path, '--rounds', '1'))
        self.assertEqual(self.next()['action'], 'triage')
        self.producing('tests')

    def test_a_decision_off_the_route_asks_for_no_work(self):
        """Its open items went to another ruling, but status and blockage went on asking for its correction."""
        path = self.rejected('first')
        self.assertEqual(self.next()['action'], 'correct')
        self.assertIsNotNone(self.blockable())
        self.call('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--replay-required', '--staged',
                  '--reason', 'Slices')
        self.assertIsNone(self.next())
        self.producing('tests', violation='invalid_route')
        self.assertEqual(self.call('objective', 'inspect', self.record)['reviewRecovery'], [])
        self.assertIsNone(self.blockable())
        opened = layout('open', str(self.record))
        owes = _checked.owes(opened, read_brief(Path(opened['ticket_run']))[0], 'tests', 'plan')
        self.assertEqual([entry['id'] for entry in owes['items']], ['T1'])

    def test_an_attempt_off_the_route_is_settled_first(self):
        path = self.round_of_tests()
        self.verdict(path, 'fresh-b')
        waiting = self.prepare_lane(path, 'contextual-a')
        self.call('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--replay-required', '--staged',
                  '--reason', 'Slices')
        step = self.next()
        self.assertEqual((step['action'], step['actor']), ('reconcile', 'coordinator'), step)
        self.assertIn(waiting['assignment'], step['reason'])
        self.stalled(waiting)
        self.assertIsNone(self.next())


class DriftedRoundTest(CheckedOrder):
    native = True

    def drift(self):
        """The architecture changes and is approved again, as a newer round: tests/ticket still binds the old approval."""
        self.call('run', 'route', self.record, '--mode', 'full', '--replay-required', '--reason', 'The contract changed',
                  '--architecture-drift')
        self.architecture = self.approved_architecture(number=3, role='fixer', inputs=self.reviews.corrected('design'))

    def answered(self, path, *more):
        """The checker of this round asked the owner, and the owner answered. more: other items of that ruling."""
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'OWNER', ref(a), why='Does an empty list count as zero?'), *more])
        self.owner_says(self.ask_item(path, 'T1'))

    def test_a_round_without_a_checker_takes_an_empty_list_of_findings_and_refuses_any_other(self):
        path = Path(self.reviews.review('architecture', number=3, role='fixer', approve=False)['path'])
        prepared = self.verdict(path, 'fresh-b', findings=[finding(mark='later')], status=1, violation='invalid_verdict')
        self.assertNotIn('findings', metadata(self.verdict(path, 'fresh-b', prepared=prepared)))

    def test_a_ruling_that_can_no_longer_come_holds_nothing(self):
        """After drift the checker was refused on the old approvals, and everything else because the ruling was due."""
        path = self.round_of_tests()
        self.answered(path)
        self.nothing_new('ruling_due')
        self.drift()
        self.prepare_lane(path, 'checker', status=1, violation='invalid_gate')
        self.refused_gate(path, 'invalid_gate')
        step = self.next()
        self.assertEqual((step['action'], step['actor'], step['command'][:2]), ('new_round', 'coordinator', ['round', 'create']), step)
        self.ask_owner(path, '--rounds', '1', status=1, violation='answer_not_due')
        newer = self.round_of_tests('second', role='fixer')
        a, _ = self.both(newer)
        self.assertEqual(self.next()['command'][3], 'checker')
        # The question went on to the next ruling, with its answer.
        checker = self.prepare_lane(newer, 'checker')
        self.rule(newer, prepared=checker, status=1, violation='ruling_incomplete')
        self.rule(newer, [item('T1', 'CLOSED')], prepared=checker)
        self.gate(newer)

    def test_a_gap_beside_an_answered_question_is_fixed_after_drift(self):
        """The next round needed a fixer bound to the ruling, and no dispatch bound one: the ticket was stranded."""
        path = self.round_of_tests()
        self.answered(path, item('T2', 'GAP'), item('T3', 'BLOCK'))
        lost = self.prepare_lane(path, 'checker')
        self.drift()
        self.stalled(lost)
        # The settled attempt is the latest, and has no ruling: the accepted one still authorizes the correction.
        opened = layout('open', str(self.record))
        brief, producer = read_brief(Path(opened['ticket_run']))[0], self.producers['tests', 'ticket'][-1]
        ruling = next(row for row in metadata(path)['assignments'] if row['role'] == 'checker')
        self.assertEqual(_review_status.requested_changes(opened, brief, _rework._rounds(opened, brief, 'tests', 'ticket'), digest(producer))[1],
                         [ruling['outcome_sha256']])
        self.call('objective', 'inspect', self.record)
        self.assertIn('let a fixer check the work against them, resolve T3, T2 of its ruling,', self.next()['reason'])
        inputs, self.evidence = self.version_of('second')
        producing = self.producing('tests')
        self.prepare_lane(producing, 'author', status=1, violation='fixer_required')
        fixer = self.prepare_lane(producing, 'fixer')
        fields, text = metadata(Path(fixer['dispatch'])), Path(fixer['dispatch']).read_text()
        self.assertEqual((fields['ruling']['blocks'], fields['ruling']['gaps']), (['T3'], ['T2']))
        self.assertLess(text.index('T2 [GAP] Item T2'), text.index(FIXER_CHECK))
        self.assertNotIn('T1 [OWNER]', text)
        self.complete(fixer, self.evidence)
        newer = self.open_review('tests', inputs)
        self.both(newer)
        checker = self.prepare_lane(newer, 'checker')
        self.rule(newer, [item('T1', 'CLOSED')], prepared=checker, status=1, violation='ruling_incomplete')
        self.rule(newer, [item(name, 'CLOSED') for name in ('T1', 'T2', 'T3')], prepared=checker)
        self.gate(newer)

    def corrected_then_drifted(self):
        """A rejected version, its approved correction, and then new architecture: the inputs of the approved round."""
        self.rejected('first')
        path = self.round_of_tests('second', role='fixer')
        self.both(path)
        self.rule(path, [item('T1', 'CLOSED')])
        self.gate(path)
        self.drift()
        return self.last_inputs

    def test_an_approved_correction_is_reviewed_again_unchanged_after_drift(self):
        """The correction wanted the proof of its own round and the drift a later one, so no review could open."""
        approved = self.corrected_then_drifted()
        observed, evidence = self.version_of('again')
        self.produce('tests', evidence=evidence)
        self.evidence = evidence
        path = self.open_review('tests', {**observed, 'artifact': approved['artifact'],
                                          'technical_artifact': approved['technical_artifact']})
        self.both(path)
        self.rule(path, [item('T1', 'CLOSED')])
        self.gate(path)

    def test_an_approved_correction_never_cites_the_proof_of_the_rejected_version(self):
        self.rejected('first')
        before = self.last_inputs
        path = self.round_of_tests('second', role='fixer')
        self.both(path)
        self.rule(path, [item('T1', 'CLOSED')])
        approved = {key: self.last_inputs[key] for key in ('artifact', 'technical_artifact')}
        self.open_review('tests', {**before, **approved}, violation='invalid_gate')
        self.open_review('tests', self.last_inputs)

    def test_an_approved_correction_is_not_replaced_after_drift_without_a_recorded_one(self):
        self.corrected_then_drifted()
        inputs, evidence = self.version_of('third')
        self.produce('tests', role='fixer', evidence=evidence)
        self.open_review('tests', inputs, violation='invalid_gate')

    def test_a_lane_prepared_before_drift_is_settled(self):
        """Status went on asking for its launch, which the old approvals refuse."""
        path = self.round_of_tests()
        self.both(path)
        checker = self.prepare_lane(path, 'checker')
        self.drift()
        step = self.next()
        self.assertEqual((step['action'], step['command'][:3]), ('settle', ['dispatch', 'settle', checker['dispatch']]), step)
        self.stalled(checker)
        self.assertEqual(self.next()['action'], 'new_round')

    def test_a_fifth_round_from_before_the_rule_without_a_rejection_goes_on_after_drift(self):
        """Its one approval counted as an ended round, but nothing said so: neither a new round nor a grant was possible."""
        for number in range(1, 5):
            self.before_the_rule(f'r{number}')
        path, _ = self.before_the_rule('r5', 'APPROVED')
        self.assertEqual(self.next()['action'], 'prepare', self.next())  # Its other seat can still approve it.
        self.ask_owner(path, '--rounds', '1', status=1, violation='answer_not_due')
        self.drift()
        step = self.next()
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('limit', 'owner', True), step)
        self.owner_says(self.ask_owner(path, '--rounds', '1'))
        self.round_of_tests('r6', role='fixer')

    def test_a_fifth_round_that_drifted_ends_at_the_limit(self):
        for number in range(1, 5):
            self.rejected(f'r{number}')
        path = self.round_of_tests('r5', role='fixer')
        self.answered(path)
        self.nothing_new('ruling_due')
        self.drift()
        step = self.next()
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('limit', 'owner', True), step)
        self.assertIsNone(self.blockable())
        self.producing('tests', violation='round_limit')
        self.owner_says(self.ask_owner(path, '--rounds', '1'))
        self.assertEqual(self.next()['action'], 'new_round')
        self.round_of_tests('r6', role='fixer')
