"""Questions raised from dispatches."""
from pathlib import Path
import unittest

import yaml

from support import handoff
from support import rounds
from support import run_layout as layout
from support import vault


class QuestionFixture(unittest.TestCase):
    git = layout.RunLayoutFixture.git

    cli = rounds.RoundFixture.factory

    def setUp(self):
        layout.RunLayoutFixture.setUp(self)
        self.ticket = self.factory.parent / layout.TICKET
        self.ticket.mkdir()
        self.record = self.ticket / 'delivery.json'
        self.dispatch(1)
        self.root = self.worktree
        self.cli('run', 'init', self.run_id, layout.TICKET, '--factory-run', self.factory, '--owner', 'worker-1')
        self.root = self.planning
        self.scope = (self.factory, self.run_id, layout.TICKET)
        self.body = self.root / 'body.md'
        self.body.write_text('Which base should we use?\n')

    def dispatch(self, attempt, draft=False, writer='factory'):
        paths = layout.RunLayoutFixture.layout(
            self, 'factory', self.run_id, layout.TICKET, self.factory, '--attempt', str(attempt))
        identity = {'run': self.run_id, 'ticket': layout.TICKET, 'assignment': f'ticket-{attempt}',
                    'attempt': attempt, 'orchestrator': f'worker-{attempt}', 'writer': writer,
                    'repository': str(self.planning), 'base': 'HEAD', 'branch': 'delivery',
                    'factory_run': str(self.factory), 'record': paths['record'], 'outcome': paths['outcome'],
                    'intake': {'id': 'DEM-R-001'}}  # Nobody confirmed it, so these deliveries wait for it.
        if not (self.planning / 'obsidian-vault').exists():
            vault.start_ticket(self.planning, layout.TICKET)
        if draft:  # ADR-044: the factory names the replacement owner and its assignment.
            del identity['assignment'], identity['orchestrator']
        else:
            identity.update(getattr(self, 'provenance', {}))  # What the ticket's own dispatches name besides their identity.
        path = self.planning / 'draft.md' if draft else Path(paths['dispatch'])
        path.write_text('---\n' + yaml.safe_dump(identity) + '---\nDeliver AC1.\n')
        return path

    def exchange(self, attempt=1, writer='factory'):
        self.body.write_bytes(b'Which base?\r\nFor AC1.\r\n')
        question = self.cli('question', 'create', *self.scope, '--assignment', f'ticket-{attempt}',
                            '--writer', f'worker-{attempt}', '--body', self.body)
        self.assertEqual(question['body_sha256'], handoff.digest(self.body))
        self.body.write_bytes(b'Use the original base.\r\nOnly for AC1.\r\n')
        answer = self.cli('question', 'answer', *self.scope, str(question['sequence']),
                          '--assignment', f'ticket-{attempt}', '--writer', writer, '--body', self.body)
        self.assertEqual(answer['body_sha256'], handoff.digest(self.body))
        return question, answer
