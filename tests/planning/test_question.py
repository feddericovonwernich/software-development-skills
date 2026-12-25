from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import yaml

from guards.rules.tests import process_policy
from support import handoff
from support import run_layout as layout
from support.question import QuestionFixture


class FactoryReconcileTest(handoff.HandoffFixture):
    initial_gate = 'architecture'

    def test_submitted_claim_without_outcome_is_not_delivery(self):
        body = self.root / 'instructions.md'
        body.write_text('Implement AC1.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'author-1',
                                '--attempt', '1', '--body', body)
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
        self.factory(*args[:2], self.root, status=1, violation='invalid_round')
        for value in ('relative', None):
            fields = handoff.metadata(self.round)
            fields['record'] = value
            self.round.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
            self.factory(*args, status=1, violation='invalid_round')
            self.round.write_bytes(ledger)
        for path in (outcome, outcome.with_name('dispatch.md'), self.delivery / evidence['path']):
            with self.subTest(original=path):
                original = path.read_bytes()
                changed = original + b'Edited after acceptance.\n'
                path.write_bytes(changed)
                self.factory(*args, status=1)
                self.assertEqual(path.read_bytes(), changed)
                self.assertEqual(self.round.read_bytes(), ledger)
                path.write_bytes(original)


class ReplacementProvenanceTest(QuestionFixture):
    # The delivery started over on this commit (ADR-047).
    provenance = dict(intake=dict(id='PAY-R-1', sha256='a' * 64), dependencies=['PAY-0'], base_revision='a' * 40)

    def test_a_replacement_keeps_the_intake_dependencies_and_starting_commit(self):
        self.exchange()
        draft = self.dispatch(2, draft=True)
        original = draft.read_text()
        draft.write_text(original.replace('---\n', f"---\nbase_revision: {'b' * 40}\n", 1))
        args = ('question', 'bind-answer', self.record, '1', '--dispatch-draft', draft)
        self.cli(*args, status=1, violation='dispatch_identity')
        for location in (self.planning / 'absent', self.planning / 'obsidian-vault'):
            draft.write_text(original.replace(f'repository: {self.planning}', f'repository: {location}'))
            self.cli(*args, status=1, violation='dispatch_identity')
        draft.write_text(original)
        kept = handoff.metadata(Path(self.cli(*args)['dispatch']))
        self.assertEqual({key: kept[key] for key in self.provenance}, self.provenance)


class FactoryQuestionTest(QuestionFixture):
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
        self.assertEqual((data['orchestrator'], handoff.metadata(path)['assignment']), ('pay-1-owner-2',) * 2)
        self.cli('run', 'handover', self.record, '--attempt', '2', '--dispatch-sha256', data['file_sha256'],
                 status=2, violation='usage')
        self.cli('run', 'handover', self.record, '--owner', data['orchestrator'], '--attempt', '2',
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

    def test_bind_skips_an_owner_name_an_earlier_release_gave_the_factory_writer(self):
        # An owner never writes its own dispatch: the replacement skips the earlier factory writer's name, as
        # prepare-replacement does, and the delivery hands over under the suffixed name (ADR-044).
        source = self.dispatch(2, writer='pay-1-owner-3')
        self.root = self.worktree
        self.cli('run', 'handover', self.record, '--owner', 'worker-2', '--attempt', '2',
                 '--dispatch-sha256', handoff.digest(source))
        self.root = self.planning
        self.exchange(2, writer='pay-1-owner-3')
        bound = self.cli('question', 'bind-answer', self.record, '1', '--dispatch-draft',
                         self.dispatch(3, draft=True, writer='pay-1-owner-3'))
        self.assertEqual(bound['orchestrator'], 'pay-1-owner-3-2')
        self.root = self.worktree
        self.cli('run', 'handover', self.record, '--owner', bound['orchestrator'], '--attempt', '3',
                 '--dispatch-sha256', bound['file_sha256'])

    def test_a_worker_skips_a_name_an_earlier_release_gave_the_factory_writer(self):
        # The same earlier factory writer the replacement owner skips: a worker never takes it either (ADR-044).
        source = self.dispatch(2, writer='pay-1-arch-author-1')
        self.root = self.worktree
        self.cli('run', 'handover', self.record, '--owner', 'worker-2', '--attempt', '2',
                 '--dispatch-sha256', handoff.digest(source))
        brief = Path(json.loads(self.record.read_text())['delivery_root']) / 'ticket-run.md'
        started = brief.read_text().replace('intake:\n  id: DEM-R-001\n  state: pending\n', '')
        self.assertNotIn('pending', started)  # That release pinned no intake either.
        brief.write_text(started)
        self.cli('run', 'route', self.record, '--mode', 'full', '--predecessor', 'absent', '--reason', 'New behaviour')
        created = self.cli('round', 'create', self.record, 'architecture', '1', '--mode', 'full',
                           '--decision', 'Does the change satisfy AC1?', '--binding', 'a' * 64)
        self.body.write_text('Implement AC1.\n')
        prepared = self.cli('dispatch', 'prepare', created['round'], 'author', '--assignment', 'author-1',
                            '--attempt', '1', '--body', self.body, '--prerequisite', 'ac1')
        self.assertEqual(prepared['writer'], 'pay-1-arch-author-2')

    def test_bind_rejects_tampering_and_wrong_source_writer_before_publication(self):
        question, answer = self.exchange()
        draft = self.dispatch(2, draft=True)
        args = ('question', 'bind-answer', self.record, '1', '--dispatch-draft', draft)
        q, a = Path(question['question']), Path(answer['answer'])
        original = q.read_bytes()
        q.write_bytes(original.replace(b'attempt: 1', b'attempt: 2'))
        self.cli(*args, status=1, violation='answer_mismatch')
        q.write_bytes(original)
        for path, before, after in (
                (q, b'Which base?', b'Changed?'),
                (q, b'writer: worker-1', b'writer: worker-2'),
                (a, b'writer: factory', b'writer: worker-1'),
                (a, b'Use the original base.', b'Use another base.'),
                (a, b'Use the original base.', b'\xff'),
                (a, b'attempt: 1', b'attempt: 2'),
                (a, question['file_sha256'].encode(), question['body_sha256'].encode()),
                (draft, b'writer: factory', b'writer: another-factory'),
                (draft, b'attempt: 2', b'attempt: 2\nassignment: ticket-1'),
                (draft, b'attempt: 2', b'attempt: 2\norchestrator: worker-2'),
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
        self.cli(*args[:-1], self.planning, status=1, violation='invalid_draft')
        for sequence in ('0', 'one'):
            self.cli(*args[:3], sequence, *args[4:], status=1, violation='invalid_sequence')
        brief = Path(json.loads(self.record.read_text())['delivery_root']) / 'ticket-run.md'
        saved = brief.rename(brief.with_suffix('.original'))
        brief.symlink_to(saved)
        self.cli(*args, status=1, violation='invalid_brief')
        brief.unlink()
        saved.rename(brief)
        for path in (draft, Path(answer['answer']), self.record):
            moved = path.rename(path.with_suffix('.saved'))
            path.symlink_to(moved)
            self.cli(*args, status=1)
            path.unlink()
            moved.rename(path)
        destination = self.ticket / 'ticket-dispatch-02.md'
        self.assertFalse(destination.exists())
        for occupied in (Path(str(destination) + '.launch.json'), self.ticket / 'outcome-02.md'):
            occupied.touch()
            self.cli(*args, status=1, violation='dispatch_exists')
            self.assertFalse(destination.exists())
            occupied.unlink()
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

        args = ('question', 'create', *self.scope, '--assignment', 'ticket-1', '--writer', 'worker-1', '--body')
        self.cli(*args, self.ticket, status=1, violation='invalid_body')
        link = self.root / 'link.md'
        link.symlink_to(self.body)
        self.cli(*args, link, status=1, violation='invalid_body')
        original = self.body.read_bytes()
        self.body.write_bytes(b'\xff')
        self.cli(*args, self.body, status=1, violation='invalid_body')
        self.body.write_bytes(original)
        unsafe = self.ticket / 'question-01.md'
        unsafe.symlink_to(self.body)
        self.cli(*args, self.body, status=1, violation='question_corrupt')
        unsafe.unlink()
        unsafe.mkdir()
        self.cli(*args, self.body, status=1, violation='question_corrupt')
        unsafe.rmdir()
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
        paths = layout.RunLayoutFixture.layout(
            self, 'factory', layout.RUN, layout.TICKET, self.factory, '--attempt', '1')
        dispatch = Path(paths['dispatch'])
        claim = Path(str(dispatch) + '.launch.json')
        claim.write_text(json.dumps({'dispatch': str(dispatch), 'outcome': paths['outcome'],
                                     'name': 'worker-1', 'assignment': 'ticket-1'}))
        args = ('assignment', 'reconcile-ticket', *self.scope, '--attempt', '1',
                '--dispatch-sha256', handoff.digest(dispatch))
        moved = self.record.rename(self.record.with_suffix('.saved'))
        self.cli(*args, status=1, violation='delivery_missing')
        moved.rename(self.record)
        original = self.record.read_bytes()
        for key, value in (('run', 'another'), ('ticket', 'PAY-2'), ('factory_run', None)):
            self.record.write_text(json.dumps({**json.loads(original), key: value}))
            self.cli(*args, status=1, violation='invalid_layout')
        self.record.write_bytes(original)
        moved = dispatch.rename(dispatch.with_suffix('.original'))
        self.cli(*args, status=1, violation='dispatch_missing')
        moved.rename(dispatch)
        data = self.cli(*args)
        self.assertEqual((data['status'], data['writer']), ('claimed', 'worker-1'))
        outcome = Path(paths['outcome'])
        outcome.symlink_to(dispatch)
        self.cli(*args, status=1, violation='invalid_layout')
        outcome.unlink()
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
        other = self.base / 'unrelated'
        self.git('init', '-q', '-b', fields['branch'], other)
        for tree in (self.planning, self.planning / 'obsidian-vault', self.base / 'missing', other):
            self.cli('assignment', 'inspect-ticket', *self.scope, '--attempt', '1', '--worktree', tree,
                     status=1, violation='dispatch_identity')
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
