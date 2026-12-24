"""One owner's answer, whichever command asks and whoever runs it (ADR-045).

tests/decisions/test_permission_decision.py covers every state of the ledger and the record. Here a few of them pass through all
the commands that act on the answer, so that none of them reads the authority in its own way.
"""
import os
from unittest.mock import patch

from support.publishing import PublishingFixture

NAMES = ('commit', 'decide', 'push', 'pull-request', 'merge')


class PermissionSurfacesTest(PublishingFixture):
    def lanes(self):
        """The coordinator, the ticket's owner, and that owner resumed under another name."""
        yield patch.dict(os.environ)
        yield self.as_owner()
        resumed = self.as_owner()
        resumed.values.update(SOFTWARE_FACTORY_ATTEMPT='2', SOFTWARE_FACTORY_WORKER_NAME='another')
        yield resumed

    def answers(self, name):
        """Every surface's answer about one action of the ticket."""
        found = {self.verdict(name, ticket=self.ticket)}
        for lane in self.lanes():
            with lane:
                found.add(self.verdict(name, self.record))
        if name in ('push', 'pull-request', 'merge'):
            found.add(self.publish(name, '--check')['permission'])
        if name == 'commit':
            checked = self.cli('git', 'checkpoint-check', '--milestone', 'tests', '--record', self.record)
            found.add(checked['permission']['answer'])
        if name == 'decide':
            code = self.recorded()
            self.assertIn(code, ('permission_required', 'decision_adr_missing'))
            found.add('ask' if code == 'permission_required' else 'allowed')
        return found

    def recorded(self):
        """Why the ticket's owner cannot record a decision whose ADR is not written yet."""
        with self.as_owner(), patch.object(self, 'root', self.worktree):
            report = self.refused('decision', 'record', str(self.record), '--question', 'Which?', '--adr', 'docs/none.md')
        return report['violations'][0]['code']

    def test_every_command_gives_the_same_answer(self):
        self.begin()

        def expect(**answers):
            for name in NAMES:
                with self.subTest(name=name, answers=answers):
                    self.assertEqual(self.answers(name), {answers.get(name.replace('-', '_'), answers['rest'])})
        expect(rest='ask')
        self.grant(*NAMES)
        expect(rest='allowed')
        kept = self.permissions_note.read_text()
        self.withdraw('push', 'decide')
        expect(rest='allowed', push='ask', decide='ask')
        self.permissions_note.write_text(kept)  # An old version of the record brings nothing back.
        expect(rest='allowed', push='ask', decide='ask')
        self.git('checkout', '-q', '--', self.permissions_note)
        self.withdraw('merge', ticket=self.ticket)
        expect(rest='allowed', push='ask', decide='ask', merge='ask')
        self.assertEqual(self.verdict('merge'), 'allowed')  # The limit is this ticket's.
        self.grant('push', 'merge', tickets=[self.ticket])
        expect(rest='allowed', decide='ask')
        event = next((self.root / '.git/software-factory/v1/permissions/demo').glob('event-*1.json'))
        event.chmod(0o600)
        event.write_text('{}')
        for command in (('permission', 'check', 'push', 'demo'), ('publish', 'push', str(self.record), '--check'),
                        ('git', 'checkpoint-check', '--milestone', 'tests', '--record', str(self.record))):
            self.assertEqual(self.refused(*command)['violations'][0]['code'], 'invalid_permissions')
        self.assertEqual(self.recorded(), 'invalid_permissions')
