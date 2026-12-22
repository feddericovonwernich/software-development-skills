"""A ticket whose remaining work waits on a review at the owner's stop can be blocked, and the owner can renew the
review lane on the same pin (#185, ADR-040).

Reviewer A of the architecture decision is a live contextual reviewer. Its lane's strategy is spent, and its
capability slot cannot reach the continuing original. A test fixer downstream had one NO_PROGRESS and offers its
retry actions, but its next dispatch needs the renewed architecture decision approved first.
"""
import json
from pathlib import Path

from support import factory_process
from support.cli import FACTORY
from support.handoff import digest, metadata
from support.review import ReviewFixture

DECISION = 'Renew reviewer A of the architecture decision, or clarify the contract?'


class ExhaustedReviewHandoffTest(ReviewFixture):
    def test_the_ticket_waits_on_the_review_and_the_owner_renews_its_lane(self):
        tests = self.exhausted()
        data = self.factory('objective', 'inspect', self.record)
        review, = data['reviews']
        fixer, = [o for o in data['objectives'] if o['prerequisite'] == 'tests-fix']
        # Inspection, admission and the handoff agree: the fixer offers its retry actions but waits on the review.
        self.assertEqual(fixer['actions'], ['repair', 'narrow', 'continue', 'replace', 'ask'])
        self.assertEqual(fixer['waitsFor'], dict(gate='architecture', scope='ticket', round=str(self.new_review)))
        self.assertEqual((review['next']['action'], review['next']['canBlock'], review['next']['lane']),
                         ('exhausted', True, dict(role='contextual-a', prerequisite='review', stop='unreachable')))
        self.factory('dispatch', 'prepare', tests, 'author', '--prerequisite', 'tests-fix', '--assignment', 'tests-2',
                     '--attempt', '2', '--writer', 'test-author-2', '--body', self.body, status=1,
                     violation='invalid_gate')
        self.journal.cli('retry', 'reset-request', self.record, 'review', '--reason', self.body, '--recovery-plan',
                         self.body, status=1, violation='reset_held')  # Not before the decision-bound handoff.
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
        event = self.renew(f)
        self.assertEqual((event['round'], event['capability'], event['assignment']), (2, 'unreachable', 'review-3'))
        retry = self.factory('retry', 'inspect', self.record, 'review')
        self.assertEqual((retry['round'], retry['haltEquivalent'], retry['totalStalls'], retry['historicalStrategies']),
                         (2, False, 3, 1))
        review, = self.factory('objective', 'inspect', self.record)['reviews']
        self.assertEqual((review['next']['action'], review['seats']['fresh-b']['verdict']), ('prepare', 'APPROVED'))
        # The ticket resumes on its pin, and the live original reviewer continues: nothing was terminated.
        self._handover()
        self.current = self._continuation('review-4', 4)
        self.resolve('continue')

    def test_independent_actionable_work_still_holds_the_ticket(self):
        # A second architecture fixer stopped with NO_PROGRESS: its work does not wait on the architecture review.
        self.exhausted(extra=True)
        data = self.factory('objective', 'inspect', self.record)
        waits = {o['prerequisite']: o['waitsFor'] for o in data['objectives']}
        self.assertEqual((waits['design-extra'], waits['tests-fix']['gate']), (None, 'architecture'))
        f = self.journal
        f.cli('ticket', 'transition', 'demo', f.ticket, '--authorize', '--to', 'Blocked', '--reason', 'Missing baseline',
              status=1, violation='recovery_required')
        result = factory_process.run([FACTORY, '--root', self.root, 'assignment', 'block-ticket', self.record,
                                      '--attempt', '1', '--body', self.body, '--decision', DECISION],
                                     cwd=self.root, capture_output=True, text=True, timeout=10)
        violation, = json.loads(result.stdout)['violations']
        # Only the independent work holds it; the waiting fixer stops where the review stops.
        self.assertEqual((violation['code'], [(row['target'], row['action']) for row in violation['rows']]),
                         ('recovery_required', [('design-extra', 'repair, narrow, continue, replace, ask')]))

    def exhausted(self, *, extra=False):
        """The #185 sequence up to Reviewer A's owner stop; returns the tests round."""
        self.predecessor(live=True, journal=True, prerequisite='review', verdict='APPROVED')
        self.publish(self.review, 'fresh-b', self.evidence, prerequisite='review-b', reserve=True)
        tests = Path(self.factory('round', 'create', self.record, 'tests', '1', '--mode', 'full', '--scope', 'ticket',
                                  '--decision', 'Produce tests', '--binding', 'a' * 64)['round'])
        self.no_progress(tests, 'author', 'tests-fix', 'tests-1', 'test-author')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Clarify the upstream contract',
                     '--architecture-drift')
        self.renewed(extra)
        self.publish(self.new_review, 'fresh-b', self.evidence, prerequisite='review-b', attempt=2, reserve=True)
        self._stalls('review-1', 'review-2')
        self._retry('review-3', 3, 'strategy', '--reason', 'Re-review in a new turn', '--expected', 'A verdict')
        dispatch = self._continuation('review-3', 3)['dispatch']
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Host failed')
        self._retry('review-3', 3, 'stalled')
        return tests

    def no_progress(self, round_file, role, prerequisite, assignment, writer):
        prepared = self.factory('dispatch', 'prepare', round_file, role, '--prerequisite', prerequisite, '--assignment',
                                assignment, '--attempt', '1', '--writer', writer, '--body', self.body)
        self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        log = self.root / f'{assignment}.log'
        log.write_text('The upstream contract is unclear; nothing written.')
        self.factory('assignment', 'block', prepared['dispatch'], '--body', self.body, '--disposition', 'NO_PROGRESS',
                     '--evidence', log)
        self.factory('handoff', 'accept', round_file, assignment, '1', '--writer', writer,
                     '--digest', digest(Path(prepared['outcome'])))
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
            self.no_progress(producer, 'fixer', 'design-extra', 'design-extra-1', 'design-extra')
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
        call = dict(type='toolCall', name='ask', id='call-1', arguments=dict(html=data['form']))
        answer = dict(name='retry_reset', answer='Approve one round with the same scope and gates')
        result = dict(role='toolResult', toolName='ask', toolCallId='call-1', isError=False, details=dict(answers=[answer]),
                      content=[dict(type='text', text='User answers:\n' + json.dumps({'retry_reset': 'approve'}))])
        with f.session.open('a') as stream:
            for message in [dict(role='assistant', content=[call]), result]:
                print(json.dumps(dict(type='message', message=message)), file=stream)
        return f.cli('retry', 'reset-apply', self.record, 'review', '--request', data['request'])
