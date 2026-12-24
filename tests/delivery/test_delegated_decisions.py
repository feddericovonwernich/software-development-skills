"""A decision the factory takes itself, from its record to the closure and the pull request that show it (ADR-045)."""
import fcntl
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.handoff import metadata
from support.publishing import PublishingFixture
from support.vault import ADR

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import decision

PATH = 'docs/ADR-001-zero.md'


class DelegatedDecisionsTest(PublishingFixture):
    def decide(self, *args, **kwargs):
        with self.as_owner():
            return self.reviews.factory('decision', *args, **kwargs)

    def write_adr(self, text):
        path = self.worktree / PATH
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        self.git('add', PATH, cwd=self.worktree)
        self.git('commit', '-qm', 'Record the decision', cwd=self.worktree)
        f = self.reviews
        f.head = self.git('rev-parse', 'HEAD', cwd=self.worktree).stdout.decode().strip()
        f.artifacts[f.head] = f.retain(f.head + '.txt', (self.worktree / 'summary').read_text())

    def refused_closure(self):
        """Why the closure is refused."""
        body = self.base / 'narrative.md'
        body.write_text('Replayed the summary command and saw the empty count.')
        passed = [part for check in self.reviews.checks for part in ('--passed', check['name'], check['evidence'])]
        with self.as_owner(), patch.object(self, 'root', self.worktree):
            return self.refused('closure', 'prepare', str(self.record), '--body', body, '--baseline', 'red', *passed)['violations'][0]['message']

    def test_it_needs_the_permission_and_its_adr(self):
        self.begin()
        arguments = ('record', self.record, '--question', 'Show zero?', '--adr', PATH)
        self.decide(*arguments, status=1, violation='permission_required')
        self.grant('decide', tickets=[self.ticket])
        self.decide(*arguments, status=1, violation='decision_adr_missing')
        self.write_adr(ADR)
        self.reviews.factory('decision', *arguments, status=1)  # Only the ticket's active owner records one.
        found, = self.decide(*arguments)['decisions']
        self.withdraw('decide', ticket=self.ticket)
        self.assertEqual(self.decide('withdraw', self.record, '1', '--reason', 'Not needed'), dict(decisions=[]))
        self.assertEqual(found['adr'], PATH)

    def test_no_withdrawal_can_enter_while_it_is_recorded(self):
        self.begin()
        self.grant('decide', tickets=[self.ticket])
        self.write_adr(ADR)
        ledger, held, replace = self.root / '.git/software-factory/v1/permissions/demo', [], decision.replace

        def replacing(*args):
            fd = os.open(ledger, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(True)
            finally:
                os.close(fd)
            return replace(*args)
        with self.as_owner(), patch.object(decision, 'replace', replacing):
            decision.record(SimpleNamespace(root=self.worktree, record=self.record, question='Show zero?', adr=PATH, replaces=None))
        self.assertEqual(held, [True])

    def test_its_review_its_closure_and_its_pull_request_show_it(self):
        self.begin()
        self.grant('decide', 'push', 'pull-request', tickets=[self.ticket])
        arguments = ('record', self.record, '--question', 'Show zero?', '--adr', PATH)
        self.write_adr(ADR.replace('Accepted', 'Proposed'))
        self.decide(*arguments, status=1, violation='decision_adr_incomplete')
        self.write_adr(ADR)
        self.decide(*arguments)
        self.write_adr(ADR.replace('Accepted', 'Proposed'))
        f = self.reviews
        f.retain_inputs()
        f.review('final', mode='light', violation='decision_not_reviewed')
        adr = f.retain('ADR-001-zero.md', (self.worktree / PATH).read_text())
        f.final[0]['requirements'].append(adr)
        f.review('final', mode='light', number=3, violation='decision_adr_incomplete')
        self.write_adr(ADR.replace('shows zero', 'shows zero runs'))
        f.retain_inputs()
        f.final[0]['requirements'].append(f.retain('ADR-001-zero.md', (self.worktree / PATH).read_text()))
        f.review('final', mode='light', number=4)
        dispatches = [path.read_text() for path in f.delivery.rglob('dispatch.md') if 'Decisions the factory took' in path.read_text()]
        self.assertTrue(dispatches and all(PATH in text for text in dispatches))
        self.write_adr(ADR)
        self.assertIn('is not in the reviewed change as it is now', self.refused_closure())  # Another text was reviewed.
        f.retain_inputs()
        f.final[0]['requirements'].append(f.retain('ADR-001-zero.md', ADR))
        f.review('final', mode='light', number=5)
        with self.as_owner():
            closure = f.prepare_closure(f.checks, '--baseline', 'red')
        report = metadata(Path(closure['report']))
        self.assertEqual([(entry['number'], entry['adr']) for entry in report['decisions']], [(1, PATH)])
        self.open_pull_request()
        self.assertIn(f'- Show zero? See `{PATH}`.', self.github()['pulls'][0]['body'])
        self.set_pull(1, body=self.github()['pulls'][0]['body'].replace('\n', '\r\n') + 'The owner adds this.')
        self.assertTrue(self.publish('pull-request', '--check')['decisions_listed'])
        self.decide('withdraw', self.record, '1', '--reason', 'Not needed')
        self.assertFalse(self.publish('pull-request', '--check')['decisions_listed'])
        self.withdraw('pull-request', ticket=self.ticket)
        self.publish('pull-request', status=1, violation='permission_required')
        self.grant('pull-request', tickets=[self.ticket])
        self.assertTrue(self.publish('pull-request')['decisions_listed'])
        body = self.github()['pulls'][0]['body']
        self.assertNotIn(PATH, body)
        self.assertIn('The owner adds this.', body)


if __name__ == '__main__':
    unittest.main()
