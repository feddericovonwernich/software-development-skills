from pathlib import Path
import unittest

import test_factory_round


class FactoryDispatchTest(unittest.TestCase):
    setUp = test_factory_round.FactoryRoundTest.setUp
    factory = test_factory_round.FactoryRoundTest.factory

    def test_inspect_returns_registered_reviewer_launch_identity(self):
        body = self.root / 'instructions.md'
        body.write_text('Review AC1 against the supplied diff.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'contextual-a',
                                '--assignment', 'code-review-a', '--attempt', '2',
                                '--writer', 'reviewer-a', '--body', body)
        data = self.factory('dispatch', 'inspect', prepared['dispatch'])
        expected = {
            'name': 'reviewer-a', 'assignment_id': 'code-review-a', 'gate': 'code',
            'round': '1', 'attempt': '2', 'dispatch': prepared['dispatch'],
            'assignment_role': 'reviewer', 'role': 'review', 'workflow_mode': 'full',
            'review_mode': 'contextual', 'review_scope': 'ticket',
            'workflow_version': 'sdlc-v1', 'layout': 'round-first-v1',
            'review_binding_id': 'a' * 64, 'verdict': prepared['outcome'],
        }
        self.assertEqual({key: data[key] for key in expected}, expected)

    def test_planning_tab_is_not_an_assignment_lane(self):
        body = self.root / 'instructions.md'
        body.write_text('Plan AC1.')
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Plan slices')
        for gate, scope in [('architecture', 'ticket'), ('tests', 'plan')]:
            record = self.factory('round', 'create', self.record, gate, '1', '--scope', scope,
                                  '--decision', 'Plan?', '--binding', 'a' * 64)
            for lane, role in [('author', 'planner'), ('fixer', 'fixer')]:
                prepared = self.factory('dispatch', 'prepare', record['round'], lane, '--assignment', lane,
                                        '--attempt', '1', '--writer', 'alice', '--body', body)
                data = self.factory('dispatch', 'inspect', prepared['dispatch'])
                self.assertEqual((data['assignment_role'], data['role']), (role, 'planning'))

    def test_inspect_rejects_unregistered_copied_and_modified_dispatches(self):
        body = self.root / 'instructions.md'
        body.write_text('Implement AC1.\n')
        unassigned = self.round.read_bytes()
        prepared = self.factory('dispatch', 'prepare', self.round, 'author',
                                '--assignment', 'code-author', '--attempt', '1',
                                '--writer', 'implementer', '--body', body)
        dispatch = Path(prepared['dispatch'])
        copy = self.root / 'dispatch.md'
        copy.write_bytes(dispatch.read_bytes())
        self.factory('dispatch', 'inspect', copy, status=1)

        registered = self.round.read_bytes()
        self.round.write_bytes(unassigned)
        self.factory('dispatch', 'inspect', dispatch, status=1)
        self.round.write_bytes(registered)
        self.assertEqual(self.factory('dispatch', 'inspect', dispatch)['name'], 'implementer')
        with dispatch.open('a') as output:
            output.write('Changed instructions.\n')
        self.factory('dispatch', 'inspect', dispatch, status=1)
