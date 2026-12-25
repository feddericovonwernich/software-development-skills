"""How does the factory name the sessions it starts? (ADR-044)

Assignment's naming decides every name: the coordinator's, each ticket owner's and each worker's. Before, models chose
them, so two factories named the same seats differently and the Herdr name carried a hash to stay unique.
"""
import json
from pathlib import Path
import re
import sys
import unittest

import yaml

from support import factory_process, rounds
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.assignment import (coordinator_label, coordinator_name, factory_writer, owner_name,
                                            session_name)
from factorylib.delivery.assignment.model.naming import LANE_WORDS, LIMIT, decision_word
from factorylib.delivery.assignment.model.vocabulary import LANES

HERDR = re.compile(r'[a-z][a-z0-9_-]{0,31}')


class SessionNameDecisionTest(unittest.TestCase):
    def test_every_lane_and_decision_has_a_herdr_name(self):
        self.assertEqual(set(LANE_WORDS), set(LANES))
        # A four-digit ticket, slice 99 and a lane's tenth session still fit with the project key shortened.
        for gate in ('architecture', 'tests', 'code', 'documentation', 'final'):
            for scope in ('ticket', 'cumulative', 'slice-99'):
                for lane in LANES:
                    used = [(gate, scope, lane, f'used-{n}') for n in range(9)]
                    name = session_name('DEMO-T-9999', gate, scope, lane, used)
                    self.assertRegex(name, HERDR, (gate, scope, lane))
                    self.assertTrue(name.endswith('-10'), name)
        with self.assertRaises(Failure) as refused:
            decision_word('code', 'slice-1')
        self.assertEqual(refused.exception.code, 'invalid_route')
        with self.assertRaises(Failure) as refused:
            session_name('DEM-T-001', 'code', 'ticket', 'reviewer', [])
        self.assertEqual(refused.exception.code, 'invalid_role')

    def test_a_name_says_which_ticket_decision_and_lane_it_serves(self):
        names = {('architecture', 'ticket', 'author'): 'dem-t-002-arch-author-1',
                 ('tests', 'plan', 'contextual-a'): 'dem-t-002-plan-a-1',
                 ('tests', 'slice-01', 'fixer'): 'dem-t-002-tests-s01-fixer-1',
                 ('code', 'slice-01', 'fresh-b'): 'dem-t-002-code-s01-b-1',
                 ('code', 'cumulative', 'verifier'): 'dem-t-002-code-all-verifier-1',
                 ('documentation', 'ticket', 'author'): 'dem-t-002-docs-author-1',
                 ('final', 'ticket', 'independent'): 'dem-t-002-final-review-1'}
        for (gate, scope, lane), name in names.items():
            self.assertEqual(session_name('DEM-T-002', gate, scope, lane, []), name)
        self.assertEqual(owner_name('DEM-T-002', 3), 'dem-t-002-owner-3')
        self.assertEqual((coordinator_name('DEM'), factory_writer('DEM-T-002')), ('dem-factory', 'dem-factory'))
        self.assertEqual((coordinator_label('DEM'), coordinator_label(None)), ('Software Factory - DEM', 'Software Factory'))
        # A standalone delivery's ID names its sessions too, from its start; a Herdr name starts with a letter.
        self.assertEqual(session_name('TASK-42', 'architecture', 'ticket', 'author', []), 'task-42-arch-author-1')
        self.assertEqual(owner_name('4B', 1), 't4b-owner-1')
        # A dispatch's writer needs a planning ID, whose key names the project.
        for name in (lambda: owner_name('no ticket', 1), lambda: owner_name(42, 1), lambda: factory_writer('TASK-42')):
            with self.assertRaises(Failure) as refused:
                name()
            self.assertEqual(refused.exception.code, 'dispatch_identity')

    def test_each_new_session_takes_the_next_number_and_a_continuation_keeps_its_name(self):
        writers = [('code', 'slice-01', 'contextual-a', 'dem-t-001-code-s01-a-1'),
                   ('code', 'slice-01', 'fresh-b', 'dem-t-001-code-s01-b-1'),
                   ('code', 'slice-02', 'contextual-a', 'dem-t-001-code-s02-a-1')]
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'contextual-a', writers), 'dem-t-001-code-s01-a-2')
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'contextual-a', writers,
                                      original='dem-t-001-code-s01-a-1'), 'dem-t-001-code-s01-a-1')
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'author', writers), 'dem-t-001-code-s01-author-1')
        # A name an earlier record already holds, under another decision, is skipped rather than shared.
        writers.append(('tests', 'slice-01', 'author', 'dem-t-001-code-s01-author-1'))
        self.assertEqual(session_name('DEM-T-001', 'code', 'slice-01', 'author', writers), 'dem-t-001-code-s01-author-2')
        # So is one an earlier release gave a ticket owner.
        self.assertEqual(session_name('DEM-T-001', 'architecture', 'ticket', 'author', [],
                                      taken={'dem-t-001-arch-author-1'}), 'dem-t-001-arch-author-2')
        self.assertEqual(owner_name('DEM-T-001', 2, {'dem-t-001-owner-2', 'dem-t-001-owner-2-2'}),
                         'dem-t-001-owner-2-3')

    def test_the_next_owner_skips_every_name_the_ticket_dispatches_hold(self):
        # prepare-replacement and question bind-answer both ask replacement_owner (each command's own test hands over
        # under the suffixed name): it skips an earlier attempt's owner, assignment and factory writer, and keeps the
        # owner an interrupted preparation of the attempt already published.
        from factorylib.cli import _session_names
        opened = dict(ticket_run='/nonexistent/ticket-run.md', delivery_root='/nonexistent', record='/nonexistent/r')
        rows = [(1, None, dict(orchestrator='original', writer='dem-t-001-owner-2'), 'original-01', 'original'),
                (2, None, dict(orchestrator='dem-t-001-owner-3', writer='f'), 'dem-t-001-owner-2-2', 'dem-t-001-owner-3')]
        decide = _session_names.replacement_owner
        self.assertEqual(decide(opened, 'DEM-T-001', 3, rows), 'dem-t-001-owner-3-2')
        self.assertEqual(decide(opened, 'DEM-T-001', 2, rows), 'dem-t-001-owner-3')
        self.assertEqual(decide(opened, 'DEM-T-001', 2, rows[:1]), 'dem-t-001-owner-2-2')

    def test_a_long_project_key_is_shortened_and_a_name_that_cannot_fit_is_refused(self):
        name = session_name('ABCDEFGHIJ-T-002', 'tests', 'slice-01', 'verifier', [])
        self.assertEqual(name, 'abcde-t-002-tests-s01-verifier-1')
        self.assertEqual(len(name), LIMIT)
        self.assertEqual(session_name('DEM-T-999999', 'documentation', 'slice-9999', 'verifier', []),
                         'd-t-999999-docs-s9999-verifier-1')
        self.assertEqual(coordinator_name('A' * 40), 'a' * (LIMIT - len('-factory')) + '-factory')
        with self.assertRaises(Failure) as refused:
            session_name('DEM-T-999999', 'documentation', 'slice-999999', 'verifier', [])
        self.assertEqual(refused.exception.code, 'name_unavailable')


class PreparedNameTest(rounds.RoundFixture):
    """dispatch prepare names the session it prepares, and refuses a caller's name. A replay keeps the name its
    published dispatch holds (tests/delivery/test_round.py)."""
    initial_gate = 'architecture'

    def prepare(self, role, assignment, attempt):
        body = self.root / f'{assignment}-{attempt}.md'
        body.write_text('Implement AC1.\n')
        return self.factory('dispatch', 'prepare', self.round, role, '--assignment', assignment,
                            '--attempt', str(attempt), '--body', body)

    def test_prepare_names_each_session_from_the_lane_and_its_sessions(self):
        first = self.prepare('author', 'author-1', 1)
        self.assertEqual(first['writer'], 'dem-t-001-arch-author-1')
        self.assertEqual(self.prepare('author', 'author-2', 2)['writer'], 'dem-t-001-arch-author-2')
        self.assertEqual(self.prepare('fixer', 'fixer-1', 1)['writer'], 'dem-t-001-arch-fixer-1')
        self.factory('dispatch', 'prepare', self.round, 'verifier', '--assignment', 'verifier-1', '--attempt', '1',
                     '--writer', 'chosen', '--body', self.root / 'author-1-1.md', status=2, violation='usage')

    def test_an_interrupted_preparation_holds_the_name_it_published(self):
        # Interrupted after publishing its dispatch and before the round registered it: another preparation
        # must not take that name, or the replay would register a second session under it.
        (self.root / 'author-1-1.md').write_text('Implement AC1.\n')  # The checkout both preparations start from.
        before = self.round.read_bytes()
        held = self.prepare('author', 'author-2', 2)
        self.round.write_bytes(before)
        self.assertEqual(held['writer'], 'dem-t-001-arch-author-1')
        self.assertEqual(self.prepare('author', 'author-1', 1)['writer'], 'dem-t-001-arch-author-2')
        self.assertEqual(self.prepare('author', 'author-2', 2)['writer'], held['writer'])
        # A ticket dispatch can only salvage names, never YAML values of another type.
        from factorylib.cli import _session_names
        ticket = self.root / 'ticket-dispatch.md'
        ticket.write_text('---\norchestrator: owner\nassignment: job\nwriter: [factory]\n---\n')
        self.assertIsNone(_session_names.published_ticket(ticket))

    def test_only_a_path_the_layout_gives_an_attempt_of_a_registered_round_holds_a_name(self):
        # A worker's scratch may hold anything, even a copy shaped like a published dispatch; only a lane's canonical
        # attempt path in a registered round holds a name.
        scratch = self.delivery / 'scratch/notes/round-01/author/attempt-01'
        scratch.mkdir(parents=True)
        (scratch / 'dispatch.md').write_text('Not a dispatch.\n')
        (scratch.parent / 'attempt-02').mkdir()
        (scratch.parent / 'attempt-02/dispatch.md').write_text(
            f'---\nrecord: {self.record}\nrole: author\nwriter: dem-t-001-arch-author-1\n---\nCopied.\n')
        # Nor does a path in that round which the layout never gives an attempt.
        lane = self.round.parent / 'author'
        for name, text in (('attempt-001', 'Not a dispatch.\n'), ('attempt-00', '---\nwriter: dem-t-001-arch-author-1\n---\n')):
            (lane / name).mkdir(parents=True)
            (lane / name / 'dispatch.md').write_text(text)
        self.assertEqual(self.prepare('author', 'author-1', 1)['writer'], 'dem-t-001-arch-author-1')
        # At an attempt's own path, a dispatch that names another location, or a malformed identity, is a damaged
        # record and refused; one that names its own location is an interrupted publication whose name is held.
        round_fields = yaml.safe_load(self.round.read_text().split('---\n', 2)[1])
        (lane / 'attempt-03').mkdir()
        published = dict({key: round_fields[key] for key in ('record', 'gate', 'scope', 'round')}, role='author',
                         attempt=3, assignment='author-3', writer='dem-t-001-arch-author-2',
                         outcome=str(lane / 'attempt-03/outcome.md'))
        for changes, violation in ((dict(role='fixer'), 'invalid_round'), (dict(round=2), 'invalid_round'),
                                   (dict(attempt=True), 'invalid_dispatch'), (dict(writer=[]), 'invalid_dispatch')):
            (lane / 'attempt-03/dispatch.md').write_text('---\n' + yaml.safe_dump({**published, **changes}) + '---\n')
            self.prepare_refused('author', 'author-2', 2, violation)
        (lane / 'attempt-03/dispatch.md').write_text('---\n' + yaml.safe_dump(published) + '---\n')
        self.assertEqual(self.prepare('author', 'author-2', 2)['writer'], 'dem-t-001-arch-author-3')

    def test_a_damaged_interrupted_preparation_is_refused_by_its_replay_and_by_others(self):
        # Replaying it and preparing another attempt read the same published dispatch, so both refuse it alike and
        # leave the round as it was; restored, it replays under its own name.
        (self.root / 'author-2-2.md').write_text('Implement AC1.\n')  # The checkout both preparations start from.
        before = self.round.read_bytes()
        held = self.prepare('author', 'author-1', 1)
        self.round.write_bytes(before)
        dispatch = Path(held['dispatch'])
        saved = dispatch.read_bytes()
        self.assertEqual(saved.count(b'\nattempt: 1\n'), 1)
        dispatch.chmod(0o600)
        dispatch.write_bytes(saved.replace(b'\nattempt: 1\n', b'\nattempt: true\n'))
        for assignment, attempt in (('author-1', 1), ('author-2', 2)):
            self.assertEqual(self.refusal('author', assignment, attempt),
                             ('invalid_dispatch', f'Dispatch identity is malformed: {dispatch}'))
        self.assertEqual(self.round.read_bytes(), before)
        dispatch.write_bytes(saved)
        self.assertEqual(self.prepare('author', 'author-1', 1)['writer'], held['writer'])

    def refusal(self, role, assignment, attempt):
        """The violation dispatch prepare reports for this attempt, which it must refuse."""
        body = self.root / f'{assignment}-{attempt}.md'
        body.write_text('Implement AC1.\n')
        result = factory_process.run([FACTORY, '--root', self.root, 'dispatch', 'prepare', self.round, role,
                                      '--assignment', assignment, '--attempt', str(attempt), '--body', body,
                                      '--prerequisite', 'ac1'], cwd=self.root, capture_output=True, text=True, timeout=10)
        payload = json.loads(result.stdout)
        self.assertEqual((result.returncode, payload['ok']), (1, False), result.stdout + result.stderr)
        violation, = payload['violations']
        return violation['code'], violation['message']

    def test_a_link_among_a_lanes_attempts_is_refused_whichever_attempt_is_prepared(self):
        lane = self.round.parent / 'author'
        lane.mkdir(parents=True)
        elsewhere, empty = self.delivery / 'scratch/notes/elsewhere', self.delivery / 'scratch/notes/empty'
        empty.mkdir(parents=True)
        elsewhere.mkdir()
        (elsewhere / 'dispatch.md').write_text('Not a dispatch.\n')
        (self.root / 'author-2-2.md').write_text('Implement AC1.\n')  # The checkout every preparation starts from.
        # A link at attempt 1's own path refuses another attempt's preparation, naming it.
        (lane / 'attempt-01').symlink_to(elsewhere, target_is_directory=True)
        code, message = self.refusal('author', 'author-2', 2)
        self.assertEqual(code, 'invalid_round')
        self.assertIn(str(lane / 'attempt-01'), message)
        (lane / 'attempt-01').unlink()
        # A link under a name the layout never gives an attempt is no attempt at all.
        (lane / 'attempt-001').symlink_to(elsewhere, target_is_directory=True)
        self.assertEqual(self.prepare('author', 'author-1', 1)['writer'], 'dem-t-001-arch-author-1')
        # At attempt 3's own path, a link to a dispatch, a dangling one and one to an empty directory are refused
        # alike, whether attempt 3 itself or another attempt is being prepared.
        for target in (elsewhere, self.delivery / 'missing', empty):
            (lane / 'attempt-03').symlink_to(target, target_is_directory=True)
            for assignment, attempt in (('author-2', 2), ('author-3', 3)):
                code, message = self.refusal('author', assignment, attempt)
                self.assertEqual(code, 'invalid_round', (target, attempt))
                self.assertIn(str(lane / 'attempt-03'), message)
            (lane / 'attempt-03').unlink()
        # A noncanonical entry sorts first but maps to the same unsafe canonical attempt.
        (lane / 'attempt-003').touch()
        (lane / 'attempt-03').symlink_to(elsewhere)
        self.prepare_refused('author', 'author-2', 2, 'invalid_layout')
        (lane / 'attempt-03').unlink()
        (lane / 'attempt-003').unlink()
        # Inside a real attempt-03, a linked dispatch (to a file or dangling) or outcome is refused the same way.
        (lane / 'attempt-03').mkdir()
        for name, target in (('dispatch.md', elsewhere / 'dispatch.md'), ('dispatch.md', self.delivery / 'missing'),
                             ('outcome.md', elsewhere / 'dispatch.md')):
            (lane / 'attempt-03' / name).symlink_to(target)
            for assignment, attempt in (('author-2', 2), ('author-3', 3)):
                code, message = self.refusal('author', assignment, attempt)
                self.assertEqual(code, 'invalid_round', (name, target, attempt))
                self.assertIn(str(lane / 'attempt-03' / name), message)
            (lane / 'attempt-03' / name).unlink()
        (lane / 'attempt-03').rmdir()
        self.assertEqual(self.prepare('author', 'author-2', 2)['writer'], 'dem-t-001-arch-author-2')

    def test_the_names_a_brief_holds_are_checked_before_they_are_gathered_and_then_skipped(self):
        brief = self.delivery / 'ticket-run.md'
        _, frontmatter, body = brief.read_text().split('---\n', 2)
        for key, value, violation in (('rounds', None, 'invalid_route'), ('rounds', 'round.md', 'invalid_route'),
                                      ('ownership', 1, 'invalid_brief'),
                                      ('ownership', [dict(owner=[], attempt=1, after_reports=0)], 'invalid_brief')):
            fields = yaml.safe_load(frontmatter)
            fields[key] = value
            brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n' + body)
            self.prepare_refused('author', 'author-1', 1, violation)
        # An earlier release gave this name to the ticket's owner.
        fields = dict(yaml.safe_load(frontmatter), owner='dem-t-001-arch-author-1')
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n' + body)
        self.assertEqual(self.prepare('author', 'author-1', 1)['writer'], 'dem-t-001-arch-author-2')

    def prepare_refused(self, role, assignment, attempt, violation):
        body = self.root / f'{assignment}-{attempt}.md'
        body.write_text('Implement AC1.\n')
        self.factory('dispatch', 'prepare', self.round, role, '--assignment', assignment, '--attempt', str(attempt),
                     '--body', body, status=1, violation=violation)

    def test_a_malformed_writer_history_is_refused_not_raised(self):
        self.prepare('author', 'author-1', 1)
        _, frontmatter, body = self.round.read_text().split('---\n', 2)
        for writer in ([], None):
            fields = yaml.safe_load(frontmatter)
            fields['assignments'][0]['writer'] = writer
            self.round.write_text('---\n' + yaml.safe_dump(fields) + '---\n' + body)
            self.factory('dispatch', 'prepare', self.round, 'fixer', '--assignment', 'fixer-1', '--attempt', '1',
                         '--body', self.root / 'author-1-1.md', status=1, violation='invalid_round')


if __name__ == '__main__':
    unittest.main()
