"""Is this a valid note body? (ADR-014)

TicketDelivery's `require_markdown` answers it for every note a ticket owner writes: nonempty
Markdown without frontmatter or control characters. The brief and the handoff asked it; the
verification narrative accepted control characters and the blocked report checked only that
the body was not blank. Each surface keeps its own failure code.
"""
import os
from unittest import TestCase
from unittest.mock import patch

from support import closure

BODIES = ('  \n', '---\nstatus: COMPLETE\n---\nInjected', 'Blocked on \x1b[31mred\x1b[0m output\n')


class NoteBodyDecisionTest(TestCase):
    def setUp(self):
        f = self.fixture = closure.ClosureFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        _, _, _, _, self.outcome, _, _ = f.blocked_factory()
        self.actor = {'SOFTWARE_FACTORY_' + key: value for key, value in dict(
            COMPONENT='ticket_orchestrator', RUN_ID='run-2', TICKET_ID='DEM-T-001', DELIVERY_RECORD=str(f.record),
            WORKER_NAME='original', ASSIGNMENT_ID='ticket-1', ATTEMPT='1').items()}

    def test_every_note_refuses_the_same_bodies(self):
        f = self.fixture
        body = f.root / 'note.md'
        surfaces = {
            'brief': (('run', 'brief', f.record, '--body', body), 'invalid_body'),
            'handoff': (('assignment', 'submit-ticket', f.record, '--body', body), 'invalid_body'),
            'narrative': (('closure', 'prepare', f.record, '--body', body, '--passed', 'replay', body), 'invalid_closure'),
            'blocked': (('assignment', 'block-ticket', f.record, '--attempt', '1', '--body', body), 'invalid_report'),
        }
        for text in BODIES:
            body.write_text(text)
            for name, (args, code) in surfaces.items():
                with self.subTest(body=text, surface=name), patch.dict(os.environ, self.actor):
                    f.factory(*args, status=1, violation=code)
        self.assertFalse(self.outcome.exists())
