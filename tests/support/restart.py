"""A ticket whose earlier delivery ended in another checkout, and that starts over in this one (ADR-047)."""
from support.permissions import PermissionsFixture

OWNER = ('--authorized-by', 'owner', '--reason', 'The old machine is off')
STATEMENTS = ('--writers-inactive', '--effects-cleared')


class StartsOver:
    """Its first delivery here is that of a ticket that starts over; put this before a journal fixture."""

    def drop_delivery(self):
        """The layout fixture's delivery checkout and branch, which nothing uses yet."""
        self.git('worktree', 'remove', '--force', self.worktree)
        self.git('branch', '-qM', 'delivery', 'main')  # Its only commit is what the project started with.

    def leave(self, *branches, **kwargs):
        named = [part for name, tip in branches for part in ('--branch', f'{name}={tip}')]
        return self.cli('recovery', 'leave', self.ticket, *named, '--found', 'run old in the other checkout', **kwargs)

    def restart(self, *options, **kwargs):
        return self.cli('ticket', 'restart', 'demo', self.ticket, *OWNER, *(options or STATEMENTS), **kwargs)

    def start(self):
        self.plan()
        self.drop_delivery()
        self.leave(('old-work', 'b' * 40))
        self.restart()
        self.git('branch', '-qf', 'main', 'HEAD')  # Its planning is on the base, so the new delivery starts with it.
        prepared = self.save(self.prepared, *self.first_dispatch())
        self.orchestrator = prepared['orchestrator']
        self.git('worktree', 'add', '-qb', 'delivery', self.worktree, prepared['base_revision'])
        return prepared


class RestartFixture(StartsOver, PermissionsFixture):
    """The planning branch with its committed Ready ticket, before any delivery."""
    base_ref = 'main'

    def prepare(self):
        self.plan()
        self.drop_delivery()
        self.note = self.root / 'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-run-summary.md'
        self.ready = self.note.read_bytes()

    def commit(self, message='Note'):
        self.git('add', 'obsidian-vault')
        self.git('commit', '-qm', message)

    def revise(self, status, *changes):
        """Commit the note in another status, with the given (old, new) changes of its text."""
        text = self.note.read_text().replace('status: Ready', f'status: {status}')
        for old, new in changes:
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.note.write_text(text)
        self.commit(status)

    def revision(self, name):
        return self.git('rev-parse', name).stdout.decode().strip()

    def tree_commit(self, message, *parents):
        """A commit that no branch has, on the given parents."""
        options = [part for parent in parents for part in ('-p', parent)]
        return self.git('commit-tree', *options, '-m', message, f'{parents[0]}^{{tree}}').stdout.decode().strip()

    def reserve(self, prepared, **kwargs):
        return self.cli('assignment', 'reserve-ticket', self.factory, self.run_id, self.ticket, '--attempt', '1',
                        '--digest', prepared['sha256'], **kwargs)
