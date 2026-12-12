from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import unittest

import yaml

import test_factory_handoff as handoff
import test_factory_round
import test_factory_run_layout as layout


class FactoryReconcileTest(handoff.HandoffFixture):
    initial_gate = 'architecture'

    def test_submitted_claim_without_outcome_is_not_delivery(self):
        body = self.root / 'instructions.md'
        body.write_text('Implement AC1.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'author-1',
                                '--attempt', '1', '--writer', 'implementer', '--body', body)
        dispatch = Path(prepared['dispatch'])
        claim = Path(f'{dispatch}.launch.json')
        claim.write_text(json.dumps({'dispatch': str(dispatch), 'outcome': prepared['outcome'],
                                     'assignment': 'author-1', 'name': 'implementer'}))
        fields = handoff.metadata(self.round)
        fields['assignments'][0]['launch_state'] = 'submitted'
        self.round.write_text('---\n' + yaml.safe_dump(fields) + '---\n' + self.round.read_text().split('---\n', 2)[2])
        originals = {path: path.read_bytes() for path in (self.round, dispatch, claim)}
        self.factory('assignment', 'reconcile', self.round, status=1)
        self.assertFalse(Path(prepared['outcome']).exists())
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_reconcile_revalidates_accepted_originals_without_repair(self):
        evidence = self.capture_evidence(self.round)
        outcome = self.publish(self.round, 'author', evidence)
        ledger = self.round.read_bytes()
        args = ('assignment', 'reconcile', self.round)
        self.factory(*args)
        for path in (outcome, outcome.with_name('dispatch.md'), self.delivery / evidence['path']):
            with self.subTest(original=path):
                original = path.read_bytes()
                changed = original + b'Edited after acceptance.\n'
                path.write_bytes(changed)
                self.factory(*args, status=1)
                self.assertEqual(path.read_bytes(), changed)
                self.assertEqual(self.round.read_bytes(), ledger)
                path.write_bytes(original)


class FactoryQuestionTest(unittest.TestCase):
    git = layout.FactoryRunLayoutTest.git
    cli = test_factory_round.FactoryRoundTest.factory

    def setUp(self):
        layout.FactoryRunLayoutTest.setUp(self)
        self.root = self.worktree
        self.cli('run', 'init', layout.RUN, layout.TICKET, '--factory-run', self.factory)
        self.root = self.planning
        self.ticket = self.factory.parent / layout.TICKET
        self.scope = (self.factory, layout.RUN, layout.TICKET)
        self.body = self.root / 'body.md'
        self.body.write_text('Which base should we use?\n')
        self.dispatch(1)

    def dispatch(self, attempt):
        paths = layout.FactoryRunLayoutTest.layout(
            self, 'factory', layout.RUN, layout.TICKET, self.factory, '--attempt', str(attempt))
        identity = {'run': layout.RUN, 'ticket': layout.TICKET, 'assignment': f'ticket-{attempt}',
                    'attempt': attempt, 'orchestrator': f'worker-{attempt}', 'writer': 'factory',
                    'factory_run': str(self.factory), 'record': paths['record'], 'outcome': paths['outcome']}
        Path(paths['dispatch']).write_text('---\n' + yaml.safe_dump(identity) + '---\nDeliver AC1.\n')

    def test_replacement_continues_sequence_and_cannot_answer_prior_assignment(self):
        def create(attempt, writer, status=0):
            self.cli('question', 'create', *self.scope, '--assignment', f'ticket-{attempt}',
                     '--writer', writer, '--body', self.body, status=status)

        def answer(sequence, attempt, writer, status=0):
            self.cli('question', 'answer', *self.scope, str(sequence), '--assignment', f'ticket-{attempt}',
                     '--writer', writer, '--body', self.body, status=status)

        create(1, 'worker-2', status=1)
        create(1, 'worker-1')
        first = self.ticket / 'question-01.md'
        original = first.read_bytes()
        self.dispatch(2)
        self.body.write_text('Can we use the updated base?\n')
        create(2, 'worker-1', status=1)
        create(2, 'worker-2')
        self.assertEqual(first.read_bytes(), original)
        second = self.ticket / 'question-02.md'
        self.assertEqual(handoff.metadata(second)['assignment'], 'ticket-2')
        self.body.write_text('Use the original base for this attempt.\n')
        answer(1, 2, 'factory', status=1)
        self.assertFalse((self.ticket / 'answer-01.md').exists())
        answer(2, 2, 'worker-2', status=1)
        response = self.ticket / 'answer-02.md'
        self.assertFalse(response.exists())
        answer(2, 2, 'factory')
        self.assertEqual(handoff.metadata(response)['question_sha256'], handoff.digest(second))
        self.assertIn(self.body.read_bytes().strip(), response.read_bytes())
        saved = response.read_bytes()
        self.body.write_text('Use the updated base instead.\n')
        answer(2, 2, 'factory', status=1)
        self.assertEqual(response.read_bytes(), saved)

    def test_reconcile_ticket_uses_orchestrator_for_outcome_identity(self):
        paths = layout.FactoryRunLayoutTest.layout(
            self, 'factory', layout.RUN, layout.TICKET, self.factory, '--attempt', '1')
        dispatch = Path(paths['dispatch'])
        claim = Path(str(dispatch) + '.launch.json')
        claim.write_text(json.dumps({'dispatch': str(dispatch), 'outcome': paths['outcome'],
                                     'name': 'worker-1', 'assignment': 'ticket-1'}))
        args = ('assignment', 'reconcile-ticket', *self.scope, '--attempt', '1',
                '--dispatch-sha256', handoff.digest(dispatch))
        data = self.cli(*args)
        self.assertEqual((data['status'], data['writer']), ('claimed', 'worker-1'))
        outcome = Path(paths['outcome'])
        fields = {'run': layout.RUN, 'ticket': layout.TICKET, 'assignment': 'ticket-1',
                  'attempt': 1, 'writer': 'worker-1', 'status': 'COMPLETE'}
        outcome.write_text('---\n' + yaml.safe_dump(fields) + '---\nDone.\n')
        self.cli(*args, status=1)
        expected = ('--outcome-sha256', handoff.digest(outcome))
        data = self.cli(*args, *expected)
        self.assertEqual((data['status'], data['writer'], data['outcome_status']),
                         ('matched_outcome', 'worker-1', 'COMPLETE'))
        original = dispatch.read_bytes()
        dispatch.write_bytes(original + b'Changed\n')
        self.cli(*args, *expected, status=1)
        dispatch.write_bytes(original)
        for status in (None, 'APPROVED', 'BLOCKED'):
            fields['status'] = status
            outcome.write_text('---\n' + yaml.safe_dump(fields) + '---\nChanged.\n')
            self.cli(*args, *expected, status=1)
            self.cli(*args, '--outcome-sha256', handoff.digest(outcome), status=0 if status == 'BLOCKED' else 1)
        fields['status'] = 'COMPLETE'
        fields['writer'] = 'factory'
        outcome.write_text('---\n' + yaml.safe_dump(fields) + '---\nDone.\n')
        data = self.cli(*args, '--outcome-sha256', handoff.digest(outcome), status=1)
        self.assertEqual(data['status'], 'invalid_outcome')
        fields['writer'] = 'worker-1'
        fields['assignment'] = 'ticket-2'
        outcome.write_text('---\n' + yaml.safe_dump(fields) + '---\nDone.\n')
        data = self.cli(*args, '--outcome-sha256', handoff.digest(outcome), status=1)
        self.assertEqual(data['status'], 'invalid_outcome')

    def test_dispatch_author_cannot_be_its_orchestrator(self):
        path = self.ticket / 'ticket-dispatch.md'
        fields = handoff.metadata(path)
        fields['orchestrator'] = fields['writer']
        path.write_text('---\n' + yaml.safe_dump(fields) + '---\nDeliver AC1.\n')
        self.cli('question', 'create', *self.scope, '--assignment', 'ticket-1',
                 '--writer', 'factory', '--body', self.body, status=1)

    def test_concurrent_questions_retain_both_bodies(self):
        other = self.root / 'other.md'
        other.write_text('Which checks are required?\n')

        def create(body):
            self.cli('question', 'create', *self.scope, '--assignment', 'ticket-1',
                     '--writer', 'worker-1', '--body', body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(create, (self.body, other)))
        questions = sorted(self.ticket.glob('question-*.md'))
        self.assertEqual([handoff.metadata(q)['sequence'] for q in questions], [1, 2])
        self.assertCountEqual([q.read_text().split('---\n', 2)[2].strip() for q in questions],
                              [self.body.read_text().strip(), other.read_text().strip()])
