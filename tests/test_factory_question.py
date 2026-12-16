from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import unittest

import yaml

from guards.rules.tests import process_policy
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
        self.ticket = self.factory.parent / layout.TICKET
        self.ticket.mkdir()
        self.record = self.ticket / 'delivery.json'
        self.dispatch(1)
        self.root = self.worktree
        self.cli('run', 'init', layout.RUN, layout.TICKET, '--factory-run', self.factory, '--owner', 'worker-1')
        self.root = self.planning
        self.scope = (self.factory, layout.RUN, layout.TICKET)
        self.body = self.root / 'body.md'
        self.body.write_text('Which base should we use?\n')

    def dispatch(self, attempt, draft=False):
        paths = layout.FactoryRunLayoutTest.layout(
            self, 'factory', layout.RUN, layout.TICKET, self.factory, '--attempt', str(attempt))
        identity = {'run': layout.RUN, 'ticket': layout.TICKET, 'assignment': f'ticket-{attempt}',
                    'attempt': attempt, 'orchestrator': f'worker-{attempt}', 'writer': 'factory',
                    'repository': str(self.planning), 'base': 'HEAD', 'branch': 'delivery',
                    'factory_run': str(self.factory), 'record': paths['record'], 'outcome': paths['outcome']}
        path = self.planning / 'draft.md' if draft else Path(paths['dispatch'])
        path.write_text('---\n' + yaml.safe_dump(identity) + '---\nDeliver AC1.\n')
        return path

    def exchange(self, attempt=1):
        self.body.write_bytes(b'Which base?\r\nFor AC1.\r\n')
        question = self.cli('question', 'create', *self.scope, '--assignment', f'ticket-{attempt}',
                            '--writer', f'worker-{attempt}', '--body', self.body)
        self.assertEqual(question['body_sha256'], handoff.digest(self.body))
        self.body.write_bytes(b'Use the original base.\r\nOnly for AC1.\r\n')
        answer = self.cli('question', 'answer', *self.scope, str(question['sequence']),
                          '--assignment', f'ticket-{attempt}', '--writer', 'factory', '--body', self.body)
        self.assertEqual(answer['body_sha256'], handoff.digest(self.body))
        return question, answer

    def test_original_digests_and_selected_answer_survive_handover(self):
        question, answer = self.exchange()
        for key, data in (('question', question), ('answer', answer)):
            path = Path(data[key])
            self.assertNotIn('sha256', data)
            self.assertEqual(data['file_sha256'], handoff.digest(path))
            self.assertEqual(data['body_sha256'], handoff.metadata(path)[key + '_sha256'])
            self.assertNotEqual(data['body_sha256'], data['file_sha256'])
        self.assertNotIn('question_sha256', answer)
        self.assertEqual(answer['question_file_sha256'], question['file_sha256'])
        self.assertEqual(handoff.metadata(Path(answer['answer']))['question_sha256'], question['file_sha256'])

        draft = self.dispatch(2, draft=True)
        args = ('question', 'bind-answer', self.record, '1', '--dispatch-draft', draft)
        data = self.cli(*args)
        path = self.ticket / 'ticket-dispatch-02.md'
        self.assertEqual(data['dispatch'], str(path))
        self.assertEqual(data['file_sha256'], handoff.digest(path))
        self.assertTrue(path.read_bytes().endswith(b'---\nDeliver AC1.\n'))
        self.assertEqual(handoff.metadata(path)['answer_binding'],
                         {'sequence': 1, 'question': question['question'], 'answer': answer['answer'],
                          'question_file_sha256': question['file_sha256'], 'answer_file_sha256': answer['file_sha256']})
        self.cli(*args, status=1)
        inspect = ('assignment', 'inspect-ticket', *self.scope, '--attempt', '2')
        self.assertEqual(self.cli(*inspect)['sha256'], data['file_sha256'])
        self.root = self.worktree
        self.assertEqual(self.cli('run', 'resume-check', self.record)['owner'], 'worker-1')
        self.cli('run', 'handover', self.record, '--owner', 'worker-2', '--attempt', '2',
                 '--dispatch-sha256', data['file_sha256'])
        self.root = self.planning
        self.dispatch(3, draft=True)
        self.cli(*args)
        self.assertEqual(self.cli(*inspect)['sha256'], data['file_sha256'])
        response = Path(answer['answer'])
        response.write_bytes(response.read_bytes().replace(b'---\n', b'---\n# changed\n', 1))
        self.cli(*inspect, status=1)
        self.root = self.worktree
        self.cli('run', 'resume-check', self.record, status=1)

    def test_inspect_rejects_symlink_to_identical_noninitial_source_dispatch(self):
        source = self.dispatch(2)
        self.root = self.worktree
        self.cli('run', 'handover', self.record, '--owner', 'worker-2', '--attempt', '2',
                 '--dispatch-sha256', handoff.digest(source))
        self.root = self.planning
        self.exchange(2)
        bound = self.cli('question', 'bind-answer', self.record, '1', '--dispatch-draft', self.dispatch(3, draft=True))
        inspect = ('assignment', 'inspect-ticket', *self.scope, '--attempt', '3')
        self.assertEqual(self.cli(*inspect)['sha256'], bound['file_sha256'])
        saved = source.rename(source.with_suffix('.saved'))
        source.symlink_to(saved)
        self.cli(*inspect, status=1)

    def test_bind_rejects_tampering_and_wrong_source_writer_before_publication(self):
        question, answer = self.exchange()
        draft = self.dispatch(2, draft=True)
        args = ('question', 'bind-answer', self.record, '1', '--dispatch-draft', draft)
        q, a = Path(question['question']), Path(answer['answer'])
        for path, before, after in (
                (q, b'Which base?', b'Changed?'),
                (q, b'writer: worker-1', b'writer: worker-2'),
                (a, b'writer: factory', b'writer: worker-1'),
                (a, b'Use the original base.', b'Use another base.'),
                (a, b'Use the original base.', b'\xff'),
                (a, b'attempt: 1', b'attempt: 2'),
                (a, question['file_sha256'].encode(), question['body_sha256'].encode()),
                (draft, b'writer: factory', b'writer: another-factory'),
                (draft, b'assignment: ticket-2', b'assignment: ticket-1'),
                (draft, b'outcome-02.md', b'outcome-01.md'),
                (draft, b'branch: delivery', b'branch: other'),
                (draft, b'attempt: 2', b'attempt: 2\nanswer_binding: {}')):
            with self.subTest(path=path, before=before):
                original = path.read_bytes()
                path.write_bytes(original.replace(before, after))
                self.cli(*args, status=1)
                self.assertFalse((self.ticket / 'ticket-dispatch-02.md').exists())
                path.write_bytes(original)

    def test_binding_rejects_symlinks_and_wrong_checkout(self):
        _, answer = self.exchange()
        draft = self.dispatch(2, draft=True)
        args = ('question', 'bind-answer', self.record, '1', '--dispatch-draft', draft)
        self.root = self.worktree
        self.cli(*args, status=1)
        self.root = self.planning
        alias = self.planning / 'alias'
        alias.symlink_to(self.planning)
        (self.planning / 'invalid.md').write_bytes(b'\xff')
        self.cli(*args[:-1], alias / 'invalid.md', status=1, violation='unsafe_path')
        for path in (draft, Path(answer['answer']), self.record):
            moved = path.rename(path.with_suffix('.saved'))
            path.symlink_to(moved)
            self.cli(*args, status=1)
            path.unlink()
            moved.rename(path)
        destination = self.ticket / 'ticket-dispatch-02.md'
        self.assertFalse(destination.exists())
        destination.symlink_to(draft)
        saved = draft.read_bytes()
        self.cli(*args, status=1)
        self.assertTrue(destination.is_symlink())
        self.assertEqual(draft.read_bytes(), saved)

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

    @process_policy.real_processes('concurrency')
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
