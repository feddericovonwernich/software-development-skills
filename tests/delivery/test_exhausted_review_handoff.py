"""A ticket whose remaining work waits on a review at the owner's stop can be blocked, and the owner can renew the
review lane on the same pin (#185, ADR-040).

The sequence of the issue, on a staged route: Reviewer A, a live contextual reviewer, stalls twice on the architecture
decision and then approves on its strategy reservation. The plan author downstream stops with NO_PROGRESS and offers
its retry actions. The architecture decision is renewed; fresh Reviewer B approves the new round, and A must continue
its original, but A's lane has spent its strategy and its capability slot cannot reach a continuation.
"""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from support import factory_process
from support.cli import FACTORY
from support.continuity import bind
from support.handoff import digest, metadata
from support.review import ReviewFixture, _native

sys.path.insert(0, str(FACTORY.parent))
from factorylib._layout import layout
from factorylib.cli.gate import delivery_route
from factorylib.delivery.ticket import read_brief

DECISION = 'Renew reviewer A of the architecture decision, or clarify the contract?'
DEPENDENCY = dict(category='dependency', operation='Load the plan fixture', observation='Cannot import fixture',
                  impact='Cannot write the plan', resolution='Restore the local fixture')


class ExhaustedReviewHandoffTest(ReviewFixture):
    def test_the_ticket_waits_on_the_review_and_the_owner_renews_its_lane(self):
        self.exhausted(renewal=True)
        data = self.factory('objective', 'inspect', self.record)
        review, = data['reviews']
        planner, = [o for o in data['objectives'] if o['prerequisite'] == 'plan-fix']
        # Inspection, admission and the handoff agree: the plan author offers its retry actions but waits on the review.
        self.assertEqual((planner['actions'], planner['dispatches']), (['repair', 'narrow', 'continue', 'replace', 'ask'], True))
        self.assertEqual(planner['waitsFor'], dict(gate='architecture', scope='ticket', round=str(self.new_review)))
        self.assertEqual((review['next']['action'], review['next']['canBlock'], review['next']['lane']),
                         ('exhausted', True, dict(role='contextual-a', prerequisite='review', stop='unreachable')))
        retry = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((retry['haltEquivalent'], retry['strategiesUsed'], retry['upgradesUsed'], retry['totalStalls'],
                          retry['reservableSeats']), (True, 1, 0, 2, []))
        # A plan round opened after the renewed review: admission refuses the dispatch, since the architecture round
        # still lacks A's verdict, and admits the same dispatch once A approves (below).
        plan = self.plan_round(2)
        self.dispatch(plan, status=1, violation='review_seats')
        self.journal.cli('retry', 'reset-request', self.record, 'review', '--reason', self.body, '--recovery-plan',
                         self.body, status=1, violation='reset_held')  # Not before the BLOCKED handoff.
        self._transition('Blocked')
        self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body, status=1,
                     violation='decision_required')
        self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                     '--decision', DECISION)
        f = self.journal
        f.save(f.inspection, *f.inspect)
        f.cli(*f.accept)
        self._approve_history()
        # Only the lane the review stops on is renewed: B's lane is not at a stop.
        f.cli('retry', 'reset-request', self.record, 'review-b', '--reason', self.body, '--recovery-plan', self.body,
              status=1, violation='reset_held')
        request, event = self.renew(f)
        self.assertEqual((event['round'], event['capability'], event['assignment'], event['lane']),
                         (2, 'unreachable', 'review-first', dict(gate='architecture', scope='ticket', role='contextual-a')))
        # Applying the same request again finds its reset: no third round.
        again = f.cli('retry', 'reset-apply', self.record, 'review', '--request', request)
        self.assertEqual({key: again[key] for key in event}, event)
        retry = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((retry['round'], retry['haltEquivalent'], retry['totalStalls'], retry['historicalStrategies']),
                         (2, False, 2, 1))
        review, = self.factory('objective', 'inspect', self.record)['reviews']
        self.assertEqual((review['next']['action'], review['seats']['fresh-b']['verdict']), ('prepare', 'APPROVED'))
        # The ticket resumes on its pin, and the live original reviewer continues: nothing was terminated.
        self._handover()
        self.current = self._continuation('review-again', 1)
        self.approve(self.continue_active())
        data = self.factory('objective', 'inspect', self.record)
        self.assertEqual(data['reviews'], [])
        planner, = [o for o in data['objectives'] if o['prerequisite'] == 'plan-fix']
        self.assertIsNone(planner['waitsFor'])
        # Admission now admits the dispatch it refused.
        self.assertTrue(Path(self.dispatch(plan)['dispatch']).is_file())

    def test_an_upstream_retry_still_to_settle_holds_the_ticket(self):
        # B's attempt on the renewed review has an outcome still to record: the plan producer's admission refuses on
        # that hold, so the plan waits on no review and holds the ticket (Astra review of #186).
        self.exhausted()
        b, = [item for item in metadata(self.new_review)['assignments'] if item['role'] == 'fresh-b']
        record = ('retry', 'record', self.record, 'review-b', '--assignment', b['assignment'], '--attempt',
                  str(b['attempt']), '--disposition')
        self.factory(*record, 'unknown')
        self.assertIsNone(self.planner()['waitsFor'])
        rows = self.held('review_recovery')
        self.assertIn(('plan-fix', 'repair, narrow, continue, replace, ask'), rows)
        self.assertEqual([action for target, action in rows if target.startswith('architecture/ticket')], ['reconcile'])
        # Once the coordinator records it, the plan waits on the review again, and A's state is unchanged.
        self.factory(*record, 'resolved')
        self.assertEqual(self.planner()['waitsFor']['gate'], 'architecture')
        review, = self.factory('objective', 'inspect', self.record)['reviews']
        self.assertEqual((review['next']['action'], review['next']['canBlock'], review['next']['lane']['stop']),
                         ('exhausted', True, 'unreachable'))

    def planner(self):
        planner, = [o for o in self.factory('objective', 'inspect', self.record)['objectives']
                    if o['prerequisite'] == 'plan-fix']
        return planner

    def test_independent_actionable_work_still_holds_the_ticket(self):
        # A second architecture fixer stopped with NO_PROGRESS: its work does not wait on the architecture review.
        self.exhausted(extra=True)
        data = self.factory('objective', 'inspect', self.record)
        waits = {o['prerequisite']: o['waitsFor'] for o in data['objectives']}
        self.assertEqual((waits['design-extra'], waits['plan-fix']['gate']), (None, 'architecture'))
        self.assertEqual(self.held(), [('design-extra', 'repair, narrow, continue, replace, ask')])
        # It can run now: a new architecture round admits its dispatch.
        producer = Path(self.factory('round', 'create', self.record, 'architecture', '6', '--mode', 'full', '--scope',
                                     'ticket', '--decision', 'Extend the design', '--binding', 'a' * 64)['round'])
        self.factory('dispatch', 'prepare', producer, 'fixer', '--prerequisite', 'design-extra', '--assignment',
                     'design-extra-2', '--attempt', '2', '--writer', 'design-extra', '--body', self.body)

    def test_an_unsettled_impediment_still_holds_the_ticket(self):
        # The plan author's impediment is the coordinator's to repair and settle first: it waits on no review.
        self.exhausted(impediment=True)
        planner, = [o for o in self.factory('objective', 'inspect', self.record)['objectives']
                    if o['prerequisite'] == 'plan-fix']
        self.assertEqual((planner['actions'], planner['dispatches'], planner['waitsFor']), (['repair', 'ask'], False, None))
        self.assertEqual(self.held(), [('plan-fix', 'repair, ask')])

    def exhausted(self, *, extra=False, impediment=False, renewal=False):
        """The #185 sequence up to Reviewer A's owner stop. The stalls are recorded on A's prerequisite before its
        dispatch, as an unstructured ledger has them: the issue's retry state, not its exact launch history."""
        self.predecessor(live=True, journal=True, prerequisite='review', prior_stalls=2, strategy=True,
                         verdict='APPROVED')
        self._retry('review-first', 1, 'resolved', '--reason', 'Verdict accepted')
        self.publish(self.review, 'fresh-b', self.evidence, prerequisite='review-b', reserve=True)
        self.route('Stage the tests')
        plan = self.plan_round(1)
        self.stop(plan, 'author', 'plan-fix', 'plan-1', 'plan-author', impediment)
        self.route('Clarify the upstream contract', '--architecture-drift')
        if renewal:
            # The drift supersedes architecture's approval before its replacement round exists. Admission refuses the
            # plan producer on it, and nothing waits: no review of it is pending (Opus and Astra reviews of #186).
            self.dispatch(plan, status=1, violation='invalid_gate')
            self.assertEqual(self.waits(), (('architecture', 'ticket'), False))
            planner, = [o for o in self.factory('objective', 'inspect', self.record)['objectives']
                        if o['prerequisite'] == 'plan-fix']
            self.assertIsNone(planner['waitsFor'])
        self.renewed(extra)
        if renewal:
            self.assertEqual(self.waits(), (('architecture', 'ticket'), True))
        self.publish(self.new_review, 'fresh-b', self.evidence, prerequisite='review-b', attempt=2, reserve=True)

    def route(self, reason, *flags):
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', reason, *flags)

    def plan_round(self, number):
        return Path(self.factory('round', 'create', self.record, 'tests', str(number), '--mode', 'full', '--scope',
                                 'plan', '--decision', 'Plan the slices', '--binding', 'a' * 64)['round'])

    def dispatch(self, plan, **expected):
        return self.factory('dispatch', 'prepare', plan, 'author', '--prerequisite', 'plan-fix', '--assignment', 'plan-2',
                            '--attempt', '2', '--writer', 'plan-author-2', '--body', self.body, **expected)

    def waits(self):
        """What the plan's producer waits on while architecture's review is pending: the first decision admission
        refuses on, and whether approving that review can satisfy admission."""
        opened = layout('open', str(self.record), '--worktree', str(self.root))
        pending = [dict(gate='architecture', scope='ticket')]
        return delivery_route(opened, read_brief(Path(opened['ticket_run']))[0], pending)[('tests', 'plan')]

    def held(self, code='recovery_required'):
        """The rows that hold a decision-bound block, as block-ticket refuses it: code is review_recovery when a review
        row has the coordinator's step."""
        f = self.journal
        f.cli('ticket', 'transition', 'demo', f.ticket, '--authorize', '--to', 'Blocked', '--reason', 'Missing baseline',
              status=1, violation=code)
        result = factory_process.run([FACTORY, '--root', self.root, 'assignment', 'block-ticket', self.record,
                                      '--attempt', '1', '--body', self.body, '--decision', DECISION],
                                     cwd=self.root, capture_output=True, text=True, timeout=10)
        violation, = json.loads(result.stdout)['violations']
        self.assertEqual(violation['code'], code)
        return [(row['target'], row['action']) for row in violation['rows']]

    def stop(self, round_file, role, prerequisite, assignment, writer, impediment=False):
        prepared = self.factory('dispatch', 'prepare', round_file, role, '--prerequisite', prerequisite, '--assignment',
                                assignment, '--attempt', '1', '--writer', writer, '--body', self.body)
        self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        log = self.root / f'{assignment}.log'
        log.write_text('The upstream contract is unclear; nothing written.')
        outcome = (('--impediment', json.dumps(DEPENDENCY)) if impediment else ('--disposition', 'NO_PROGRESS'))
        self.factory('assignment', 'block', prepared['dispatch'], '--body', self.body, *outcome, '--evidence', log)
        self.factory('handoff', 'accept', round_file, assignment, '1', '--writer', writer,
                     '--digest', digest(Path(prepared['outcome'])))
        if not impediment:
            self.factory('retry', 'record', self.record, prerequisite, '--assignment', assignment, '--attempt', '1',
                         '--disposition', 'stalled')

    def renewed(self, extra):
        """Corrected architecture production after the drift renewal, and its review round."""
        producer = Path(self.factory('round', 'create', self.record, 'architecture', '4', '--mode', 'full', '--scope',
                                     'ticket', '--decision', 'Correct the design', '--binding', 'a' * 64)['round'])
        source = self.root / 'clarified.log'
        source.write_bytes(b'AC1 passed with the clarified contract\n')
        evidence = self.factory('evidence', 'capture', self.record, source,
                                (producer.parent / 'evidence/clarified.log').relative_to(self.delivery))
        if extra:
            self.stop(producer, 'fixer', 'design-extra', 'design-extra-1', 'design-extra')
        fixer = self.publish(producer, 'fixer', evidence, attempt=2 if extra else 1, reserve=True)
        inputs = json.loads(Path(metadata(self.review)['manifest']).read_bytes())
        originals = [self.delivery / item['path'] for item in inputs.pop('producers')]
        corrected = self.root / 'corrected.md'
        corrected.write_text('AC1: return a zero count when the input has no records.\n')
        captured = self.factory('evidence', 'capture', self.record, corrected,
                                (producer.parent / 'evidence/corrected.md').relative_to(self.delivery))
        inputs.update(technical_artifact=captured['path'], artifact=[{k: captured[k] for k in ('path', 'sha256')}],
                      evidence=[{k: evidence[k] for k in ('path', 'sha256')}])
        self.new_review = self.bound_review('architecture', 'ticket', 5, 'full', inputs, [*originals, fixer])
        self.evidence = evidence

    def renew(self, f):
        """The owner's reset of the lane, approved through the native ask in the owner's session."""
        data = f.cli('retry', 'reset-request', self.record, 'review', '--reason', self.body, '--recovery-plan', self.body)
        self.assertIn('Review lane architecture/ticket contextual-a', data['form'])
        call = dict(type='toolCall', name='ask', id='call-1', arguments=dict(html=data['form']))
        answer = dict(name='retry_reset', answer='Approve one round with the same scope and gates')
        result = dict(role='toolResult', toolName='ask', toolCallId='call-1', isError=False, details=dict(answers=[answer]),
                      content=[dict(type='text', text='User answers:\n' + json.dumps({'retry_reset': 'approve'}))])
        with f.session.open('a') as stream:
            for message in [dict(role='assistant', content=[call]), result]:
                print(json.dumps(dict(type='message', message=message)), file=stream)
        return data['request'], f.cli('retry', 'reset-apply', self.record, 'review', '--request', data['request'])

    def approve(self, launch):
        """Reviewer A's continuation approves the renewed decision."""
        path = self.start.parent / 'review-first.1.next.json'
        assignment = json.loads(path.read_bytes())
        with patch.dict(os.environ, self.actor):
            verdict = self.factory('artifact', 'verdict', launch['dispatch'], '--verdict', 'APPROVED',
                                   '--body', self.body, '--evidence-ref', self.evidence['path'])
            self.factory('execution', 'release', launch['dispatch'])
        receipt = dict(json.loads(self.host.read_bytes()), assignment=assignment, turn='another-turn',
                       hostDigest=digest(self.host), reservationDigest=digest(path), verdictDigest=verdict['sha256'])
        (path.parent / 'review-again.1.settled.json').write_bytes(_native(receipt))
        self.factory('handoff', 'accept', self.new_review, 'review-again', '1', '--writer', 'context',
                     '--digest', verdict['sha256'])
