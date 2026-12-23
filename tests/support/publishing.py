"""A ticket delivered, reviewed, closed and accepted in a managed run, with its repository on a GitHub for tests."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from support import factory_process
from support.cli import FACTORY
from support.closure_reviews import ClosureReviews
from support.continuity import agent, bind
from support.github import GitHubFixture
from support.permissions import PermissionsFixture


class Reviews(ClosureReviews):
    """The review steps of a delivery that another fixture prepared."""

    def __init__(self, root, record, delivery, owner, intake):
        super().__init__('runTest')
        self.intake = intake
        self.root, self.record, self.delivery, self.owner = root, record, delivery, owner
        self.artifacts, self.originals, self.reports = {}, {}, 0

    def runTest(self):
        """This object only lends its steps."""

    def retain_inputs(self):
        super().retain_inputs()
        self.final[0]['requirements'] = [self.requirements, self.retain('intake.md', self.intake.read_text())]


class PublishingFixture(GitHubFixture, PermissionsFixture):
    base_ref = 'main'

    def prepare(self):
        self.git('branch', 'main', 'delivery')  # The delivery checkout of the layout fixture starts from the base.
        self.prepared_ticket = self.start()
        self.install_github(self.root)
        self.git('merge', '-q', '--ff-only', 'planning', cwd=self.worktree)
        with (self.root / '.git/info/exclude').open('a') as output:
            output.write(''.join(f'/{name}\n' for name in ('scope.md', '*.json', 'body.md', '*.log', '*.diff', 'verification*.md',
                                                          'requirements.txt', 'summary-*.txt', 'handoff.md', '*.txt')))
        self.pinned = self.cli(*self.pin)
        self.record = Path(self.pinned['record'])

    @property
    def note(self):
        return self.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'

    @property
    def intake(self):
        return self.root / 'obsidian-vault/tickets-system/demo/intakes/DEM-R-001-run-summary.md'

    def as_owner(self):
        """Run the block as the ticket's own session."""
        return patch.dict(os.environ, {'SOFTWARE_FACTORY_' + key: value for key, value in dict(
            COMPONENT='ticket_orchestrator', RUN_ID=self.run_id, TICKET_ID=self.ticket, DELIVERY_RECORD=str(self.record),
            WORKER_NAME=self.orchestrator, ASSIGNMENT_ID=self.prepared_ticket['assignment'], ATTEMPT='1').items()})

    def begin(self):
        """Launch the ticket, commit its change and open its first round."""
        claim = Path(self.pinned['dispatch'] + '.launch.json')
        claim.write_text(json.dumps(dict(dispatch=self.pinned['dispatch'], record=str(self.record), name=self.orchestrator,
                                         outcome=self.pinned['outcome'], dispatch_sha256=self.pinned['dispatch_sha256'])))
        bind(self.pinned['dispatch'], 'w2:p1', 'ticket-session')
        owner = json.loads(self.snapshot.read_text())['agents'][0]
        self.observe(owner, agent('w2:p1', 'ticket-session', 'original', 'done', self.worktree))
        with patch.object(self, 'root', self.worktree):
            opened = self.cli('run', 'init', self.run_id, self.ticket, '--factory-run', self.factory, '--owner', self.orchestrator)
        f = self.reviews = Reviews(self.worktree, self.record, Path(opened['delivery_root']), self.orchestrator, self.intake)
        f.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--replay-required', '--reason', 'Local')
        f.round = Path(f.factory('round', 'create', self.record, 'final', '1', '--mode', 'light', '--binding', 'a' * 64,
                                 '--decision', 'Capture baseline')['round'])
        self.transition('In Progress', '--preflight')
        f.base = f.commit_summary('No summary\n')
        self.git('push', '-q', 'origin', 'HEAD:main', cwd=self.worktree)  # What the change starts from is on the base.
        f.head = f.commit_summary('Show all run counts, including zero\n')

    def transition(self, target, *flags):
        self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--reason', 'Verified', '--to', target, *flags)

    def close(self):
        """Review and close the change, and accept its handoff."""
        f = self.reviews
        f.retain_inputs()
        f.check('light', [f.review('final', mode='light')])
        self.transition('Done', '--manifest', f.root / 'closure.json')
        handoff = f.root / 'handoff.md'
        handoff.write_text('Verified summary counts, including zero.\n')
        with self.as_owner():
            f.factory('assignment', 'submit-ticket', self.record, '--body', handoff)
        self.save(self.inspection, *self.inspect)
        self.cli(*self.accept)

    def deliver(self):
        self.begin()
        self.close()

    def publish(self, action, *args, target=None, **kwargs):
        return self.cli('publish', action, target or self.record, *args, **kwargs)

    def problems(self, action='merge', *args, target=None):
        """The codes that hold an action now, from --check."""
        found = self.publish(action, '--check', *args, target=target)
        return sorted({item['code'] for item in found['problems']})

    def open_pull_request(self):
        body = self.base / 'pull.md'
        body.write_text('Shows the run count.\n')
        self.publish('push')
        return self.publish('pull-request', '--title', 'Show run summary', '--body', body)['pull_request']

    def refused(self, *args):
        """The whole report of a command that must fail."""
        done = factory_process.run([FACTORY, '--root', self.root, *args], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        return json.loads(done.stdout)
