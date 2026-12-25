"""The owner's answers to a checked decision: more rounds at its limit, and the answer to an OWNER item (ADR-051)."""
import json
from pathlib import Path

from support.checked import CheckedFixture, finding, item, ref
from support.handoff import metadata
from support.vault import ADR


class OwnerAnswerTest(CheckedFixture):
    def test_five_rounds_then_the_owner_grants_more_or_the_ticket_blocks(self):
        """O6, N5, A6: at the limit nothing is corrected, dispatched or opened until the owner answers."""
        self.ask_owner(self.rejected('r1'), '--rounds', '1', status=1, violation='answer_not_due')
        for number in range(2, 5):
            self.rejected(f'r{number}')
        self.assertEqual(self.next()['action'], 'correct')
        path = self.rejected('r5')
        step = self.next()
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('limit', 'owner', True), step)
        self.producing('tests', violation='round_limit')
        self.open_review('tests', self.last_inputs, violation='round_limit')
        request = self.ask_owner(path, '--rounds', '1')
        self.assertIn('5 of 5', request['form'])
        self.owner_says(request, approved=False, status=1, violation='reset_denied')
        self.producing('tests', violation='round_limit')
        self.owner_says(self.ask_owner(path, '--rounds', '1'))
        self.assertEqual(self.next()['action'], 'correct')
        path = self.rejected('r6')
        self.assertEqual(self.next()['action'], 'limit')
        self.producing('tests', violation='round_limit')

    def test_a_question_holds_the_decision_until_its_answer_is_judged(self):
        """P1, D1: the checker rules once more on the same verdicts, and that ruling is still the first."""
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'OWNER', ref(a), why='Does an empty list count as zero?')])
        self.refused_gate(path)
        step = self.next()
        self.assertEqual((step['action'], step['actor'], step['canBlock']), ('ask', 'owner', True), step)
        self.open_review('tests', self.last_inputs, violation='owner_answer_required')
        self.producing('tests', violation='owner_answer_required')
        self.ask_item(path, 'T9', status=1, violation='answer_not_due')
        request = self.ask_item(path, 'T1')
        self.assertIn('Does an empty list count as zero?', request['form'])
        self.assertEqual(self.cli('review', 'answer-form', self.ticket, '--request', request['request'])['form'], request['form'])
        event = self.owner_says(request)
        self.assertEqual(self.cli('review', 'answer-apply', self.record, '--request', request['request']), event)
        self.assertEqual(self.next()['command'][3], 'checker')
        self.prepare_lane(path, 'fresh-b', status=1, violation='review_closed')
        checker = self.prepare_lane(path, 'checker')
        self.assertIn('An empty list counts as zero.', (Path(checker['dispatch']).parent / 'owner-answers.md').read_text())
        self.rule(path, [item('T1', 'OWNER')], prepared=checker, status=1, violation='ruling_incomplete')
        self.rule(path, [item('T1', 'GAP')], prepared=checker)
        self.refused_gate(path)  # A gap of a first ruling blocks once.
        self.assertEqual(self.next()['action'], 'correct')

    def test_an_answer_holds_only_for_the_history_the_owner_saw(self):
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'OWNER', ref(a)), item('T2', 'OWNER')])
        first, second = self.ask_item(path, 'T1'), self.ask_item(path, 'T2')
        self.owner_says(first)
        self.owner_says(second, status=1, violation='answer_stale')
        self.assertEqual(self.next()['action'], 'ask')
        # A changed request or event is no answer.
        folder = self.reviews.delivery / 'owner-answers'
        event = folder / 'event-000001.json'
        event.chmod(0o600)
        event.write_text(json.dumps(dict(json.loads(event.read_text()), answer='Something else')))
        self.call('gate', 'check', path, '--binding', metadata(path)['binding'], status=1, violation='invalid_answers')

    def test_the_factory_answers_only_an_implementation_question_and_only_by_permission(self):
        note = self.worktree / 'docs/ADR-001-zero.md'
        note.parent.mkdir()
        path = self.round_of_tests()
        decide = ('review', 'answer-decide', self.record, path, '--item')

        def record(name, *replaces):
            (self.worktree / f'docs/{name}.md').write_text(ADR)
            self.call('decision', 'record', self.record, '--question', f'Show zero, by {name}?', '--adr', f'docs/{name}.md', *replaces)
        a, _ = self.both(path, a='REQUEST_CHANGES', found_a=[finding(), finding('F2', data_risk=True)])
        checker = self.prepare_lane(path, 'checker')
        with self.as_owner():
            self.call('decision', 'record', self.record, '--question', 'Zero?', '--adr', 'docs/none.md', status=1,
                      violation='permission_required')
        self.grant('decide')
        with self.as_owner():
            record('ADR-001-zero')  # While the checker still works: it cannot answer what nobody asked.
        self.rule(path, [item('T1', 'OWNER', ref(a)), item('T2', 'OWNER', ref(a, 'F2'))], prepared=checker)
        with self.as_owner():
            self.call(*decide, 'T1', '--decision', '1', status=1, violation='invalid_answer')
            self.call(*decide, 'T1', '--decision', '2', status=1, violation='invalid_answer')
            record('ADR-002-zero')
            self.call(*decide, 'T2', '--decision', '2', status=1, violation='owner_answer_required')
            self.call(*decide, 'T1', '--decision', '2')
        self.owner_says(self.ask_item(path, 'T2'))
        checker = self.prepare_lane(path, 'checker')
        self.assertIn('Show zero, by ADR-002-zero?', (Path(checker['dispatch']).parent / 'owner-answers.md').read_text())
