"""A factory coordinator whose owner answers its permission forms in the native ask."""
import json
from pathlib import Path
import unittest

from support import journal
from support import transcripts
from support.continuity import StructuredHerdr, agent

LABEL = 'Approve these permissions'
FIELD = 'standing_permissions'
CHECK = 'CI/test'


class PermissionsFixture(StructuredHerdr, unittest.TestCase):
    """The planning checkout on a dedicated branch, with project `demo`, its ticket and an acquired schedule."""
    fixture = journal.JournalFixture
    ticket = fixture.ticket
    git, cli, save = fixture.git, fixture.cli, fixture.save
    plan, first_dispatch, start = fixture.plan, fixture.first_dispatch, fixture.start

    def setUp(self):
        self.fixture.setUp(self)
        self.install_snapshot()
        self.git('checkout', '-qb', 'planning')
        for key, value in (('user.name', 'Test'), ('user.email', 'test@example.invalid')):
            self.git('config', key, value)
        self.session = self.base / 'owner.jsonl'
        transcripts.write(self.session, transcripts.omp_header('owner', self.root))
        owner = agent('w1:p1', 'owner', 'factory', 'working', self.root)
        owner['agent_session'].update(kind='path', value=str(self.session))
        self.observe(owner)
        self.calls = 0
        self.prepare()

    def prepare(self):
        self.start()

    @property
    def permissions_note(self):
        return self.root / 'obsidian-vault/tickets-system/demo/standing-permissions.md'

    def request(self, *names, tickets=(), checks=None, **kwargs):
        checks = (CHECK,) if checks is None and 'merge' in names else checks or ()
        options = [part for flag, values in (('--grant', names), ('--ticket', tickets), ('--check', checks))
                   for value in values for part in (flag, value)]
        return self.cli('permission', 'request', 'demo', *options, **kwargs)

    def reply(self, form, *, approved=True):
        self.calls += 1
        call = f'call-{self.calls}'
        transcripts.write(self.session, [transcripts.omp_ask(form, call),
                                         transcripts.omp_answer(FIELD, LABEL, approved=approved, call=call)])

    def apply(self, request, **kwargs):
        return self.cli('permission', 'apply', 'demo', '--request', request['request'], **kwargs)

    def grant(self, *names, **options):
        request = self.request(*names, **options)
        self.reply(request['form'])
        return self.apply(request)

    def ask_to_confirm(self, *intakes, **kwargs):
        """The request for the owner to confirm these intakes, or those that waiting tickets come from."""
        return self.cli('intake', 'confirm-request', 'demo', *(intakes or ('--ready',)), **kwargs)

    def answer(self, asks, *, approved=True):
        """The owner answers each native ask of a request to confirm, in order."""
        for ask in asks:
            self.calls += 1
            transcripts.write(self.session, [transcripts.omp_ask(ask['html'], f'call-{self.calls}'), transcripts.omp_answer(
                'intake_confirmation', 'Confirm this scope', approved=approved, call=f'call-{self.calls}')])

    def confirm_apply(self, request, **kwargs):
        return self.cli('intake', 'confirm-apply', 'demo', '--request', request['request'], **kwargs)

    def confirm(self, *intakes):
        request = self.ask_to_confirm(*(intakes or ('DEM-R-001',)))
        self.answer(request['asks'])
        return self.confirm_apply(request)

    def withdraw_intake(self, intake='DEM-R-001'):
        return self.cli('intake', 'withdraw', 'demo', intake, '--reason', 'The owner said so')

    def withdraw(self, *names, ticket=None):
        return self.cli('permission', 'withdraw', 'demo', *names, '--reason', 'The owner said so',
                        *(('--ticket', ticket) if ticket else ()))

    def allowed(self, action, target='demo', ticket=None):
        return self.cli('permission', 'check', action, target, *(('--ticket', ticket) if ticket else ()))

    def verdict(self, *args, **kwargs):
        return self.allowed(*args, **kwargs)['answer']

    def revisions(self):
        return self.git('log', '--format=%H', '--', self.permissions_note).stdout.split()
