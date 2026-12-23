"""Starting a ticket over once its earlier delivery is over somewhere else (ADR-047)."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support import journal
from support.cli import FACTORY
from support.handoff import metadata
from support.publishing import PublishingFixture
from support.restart import OWNER, STATEMENTS, RestartFixture, StartsOver

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _restart
from factorylib.cli import ticket as ticket_command
from factorylib.core import Failure


class RestartTest(RestartFixture):
    def test_a_ticket_left_behind_is_held_everywhere_until_it_is_cleared(self):
        self.leave(('old-work', 'b' * 40))
        check = ('schedule', 'check', self.manifest, '--ticket', self.ticket)
        start = ('ticket', 'transition', 'demo', self.ticket, '--to', 'In Progress', '--preflight', '--authorize', '--reason', 'start')
        self.assertIn('left behind', str(self.cli(*check, status=1)))
        self.cli(*self.first_dispatch(), status=1, violation='ticket_not_eligible')
        self.cli(*start, status=1, violation='recovery_hold')
        self.cli('run', 'init', 'bypass', self.ticket, status=1, violation='recovery_hold')
        self.assertEqual(self.cli('recovery', 'status', self.ticket)['restart']['kind'], 'left')
        self.restart()
        self.cli(*check)
        self.cli('run', 'init', 'bypass', self.ticket, status=1, violation='recovery_hold')  # A coordinator starts it.
        self.assertEqual(self.save(self.prepared, *self.first_dispatch())['base'], 'main')

    def test_a_mark_made_after_the_preparation_holds_the_launch(self):
        prepared = self.save(self.prepared, *self.first_dispatch())
        self.cli(*self.pin)
        self.launch(1)
        self.leave(('old-work', 'b' * 40))
        self.launch(1, status=1, violation='recovery_hold')
        self.reserve(prepared, status=1, violation='recovery_hold')

    launch = journal.JournalFixture.launch

    def reserve(self, prepared, **kwargs):
        return self.cli('assignment', 'reserve-ticket', self.factory, self.run_id, self.ticket, '--attempt', '1',
                        '--digest', prepared['sha256'], **kwargs)

    # Which note, and what it needs

    def test_the_last_ready_version_returns_and_its_changes_are_named(self):
        self.revise('In Progress', ('- Read only local records.', '- Read remote records too.'))
        self.restart('--writers-inactive', status=1, violation='authorization_required')
        self.assertIn(b'In Progress', self.note.read_bytes())
        found = self.restart()
        self.assertEqual(self.note.read_bytes(), self.ready)
        self.assertEqual(found['restored'], self.revision('HEAD~1'))
        self.assertIn('Constraints/Assumptions', ' '.join(found['replaced']))
        self.assertEqual(self.restart(), found)  # Finished by its record, whatever the note says now.
        self.note.write_bytes(self.ready.replace(b'- Read only local records.', b'- Read remote records too.'))
        self.assertEqual(self.restart(), found)
        self.commit('A section comes back')
        self.save(self.prepared, *self.first_dispatch())

    def test_what_may_not_start_over(self):
        self.restart(status=1, violation='invalid_transition')  # Ready, and nothing was left behind.
        self.note.write_bytes(self.ready.replace(b'status: Ready', b'status: Blocked'))
        self.restart(status=1, violation='ticket_uncommitted')
        self.commit()
        self.git('switch', '-q', '-c', 'other', 'main')
        self.git('checkout', '-q', 'planning', '--', 'obsidian-vault')
        self.commit('Never Ready here')
        self.restart(status=1, violation='no_ready_version')
        self.git('switch', '-q', 'planning')
        self.note.write_bytes(self.note.read_bytes().replace(b'status: Blocked', b'status: Done'))
        self.commit()
        self.restart(status=1, violation='invalid_transition')
        self.git('switch', '-q', 'main')
        self.cli('ticket', 'restart', 'demo', self.ticket, *OWNER, *STATEMENTS, status=1)

    def test_a_delivery_that_this_repository_still_holds_is_not_started_over(self):
        self.revise('In Progress')
        runs = self.root / '.sdlc/orchestrations'
        for path, content in (('old/factory-record', f'/gone/factory/{self.ticket}/delivery.json\n'),
                              ('old/layout.json', json.dumps(dict(ticket=self.ticket))),
                              ('old/ticket-run.md', f'---\nticket: {self.ticket}\n---\n'),
                              ('old/ticket-run.md', f'# Ticket run\nTicket: {self.ticket}\n'),
                              (f'old/factory/{self.ticket}/ticket-dispatch.md', 'cut short')):
            with self.subTest(path=path):
                (runs / path).parent.mkdir(parents=True, exist_ok=True)
                (runs / path).write_text(content)
                self.restart(status=1, violation='delivery_exists')
                (runs / path).unlink()
        (runs / f'old/factory/{self.ticket}').rmdir()
        (runs / 'old/layout.json').write_text('{')
        self.restart(status=1, violation='recovery_unsafe')
        (runs / 'old/layout.json').write_text(json.dumps(dict(ticket='DEM-T-002')))
        self.restart()

    # One decision, that can be repeated

    def interrupted(self):
        """The restart as if its process died after the record and before the note."""
        args = SimpleNamespace(root=self.root, slug='demo', id=self.ticket, authorized_by='owner', reason='The old machine is off',
                               writers_inactive=True, effects_cleared=True)
        with patch.object(ticket_command, 'replace_note', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            _restart.restart(args)

    def test_an_interrupted_restart_holds_the_ticket_and_is_finished_where_it_began(self):
        self.revise('Blocked')
        blocked = self.note.read_bytes()
        self.interrupted()
        self.assertEqual(self.note.read_bytes(), blocked)
        self.assertEqual(self.cli('recovery', 'status', self.ticket)['restart']['kind'], 'restart')
        self.cli('run', 'init', 'bypass', self.ticket, status=1, violation='recovery_hold')
        self.git('switch', '-qc', 'elsewhere')
        self.restart(status=1, violation='recovery_hold')
        self.git('switch', '-q', 'planning')
        self.note.write_bytes(blocked + b'late edit\n')
        self.restart(status=1, violation='stale_ticket')
        self.note.write_bytes(blocked)
        self.restart()
        self.assertEqual(self.note.read_bytes(), self.ready)

    def test_the_first_dispatch_uses_the_restart_up(self):
        self.revise('In Progress')
        restart = self.restart()
        self.commit('Ready again')
        prepared = self.save(self.prepared, *self.first_dispatch())
        fields = metadata(Path(prepared['dispatch']))
        self.assertEqual((fields['restart'], fields['base_revision']), (restart['restart'], self.revision('main')))
        self.assertEqual(self.save(self.prepared, *self.first_dispatch()), prepared)  # The same preparation again.
        self.restart(status=1, violation='recovery_hold')
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='competing'):
            self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket, status=1)
        dispatch = Path(prepared['dispatch'])
        dispatch.write_text(''.join(line for line in dispatch.read_text().splitlines(keepends=True) if not line.startswith('restart:')))
        self.cli('assignment', 'inspect-ticket', self.factory, self.run_id, self.ticket, '--attempt', '1',
                 status=1, violation='invalid_recovery')

    # Where the new delivery starts

    def test_the_new_branch_must_not_exist_when_prepared_nor_when_reserved(self):
        self.leave(('old-work', 'b' * 40))
        self.restart()
        self.git('branch', 'delivery', 'main')
        self.cli(*self.first_dispatch(), status=1, violation='branch_exists')
        self.git('branch', '-qD', 'delivery')
        self.git('update-ref', 'refs/remotes/origin/delivery', 'main')
        self.cli(*self.first_dispatch(), status=1, violation='branch_exists')
        self.git('update-ref', '-d', 'refs/remotes/origin/delivery')
        prepared = self.save(self.prepared, *self.first_dispatch())
        self.cli(*self.pin)
        self.git('branch', 'delivery', 'main')
        self.reserve(prepared, status=1, violation='branch_exists')
        self.git('branch', '-qD', 'delivery')
        self.reserve(prepared)
        self.reserve(prepared, status=1, violation='launch_conflict')

    def test_the_base_may_not_hold_the_last_commit_of_the_old_delivery(self):
        base = self.revision('main')
        shared = self.tree_commit('Work that went into the base too', base)
        old = self.tree_commit('Unfinished', shared)
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.leave(('old-work', old))
        self.restart()
        for tip, status, violation in ((old, 1, 'abandoned_base'), (shared, 0, None)):
            self.git('branch', '-qf', 'main', tip)
            report = self.cli(*self.first_dispatch(), status=status, violation=violation) if status else self.judgments()
        self.assertIn(shared[:12], report)
        self.cli(*self.first_dispatch('--base-revision', old), status=1, violation='dispatch_identity')

    def judgments(self):
        from support import factory_process
        done = factory_process.run([FACTORY, '--root', self.root, *self.first_dispatch()], capture_output=True, text=True, timeout=10)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return ' '.join(json.loads(done.stdout)['judgment_required'])

    def test_unknown_old_branches_are_a_question_and_not_a_refusal(self):
        self.revise('In Progress')
        self.restart()
        self.commit('Ready again')
        self.assertIn('not known here', self.judgments())

    def test_an_ordinary_ticket_does_not_start_on_commits_of_somebody_else(self):
        self.git('branch', 'delivery', self.tree_commit('Somebody else', self.revision('main')))
        self.cli(*self.first_dispatch(), status=1, violation='branch_exists')
        self.cli(*self.first_dispatch('--base-revision', self.revision('main')), status=1, violation='dispatch_identity')
        self.git('branch', '-qf', 'delivery', 'main')  # An empty branch at the base brings nothing.
        self.assertNotIn('base_revision', self.save(self.prepared, *self.first_dispatch()))

    def test_a_damaged_ledger_lets_nothing_start(self):
        self.leave(('old-work', 'b' * 40))
        event, = (self.root / '.git/software-factory/v1/restarts' / self.ticket).glob('*.json')
        event.chmod(0o600)
        event.write_bytes(event.read_bytes().replace(b'"left"', b'"left" '))
        event.chmod(0o400)
        self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket, status=1, violation='invalid_recovery')
        with self.assertRaises(Failure):
            _restart.current(self.root, self.ticket)

    def test_a_second_move_adds_its_branches_and_a_started_ticket_takes_no_mark(self):
        self.leave(('old-work', 'b' * 40))
        self.assertEqual(len(self.leave(('old-work', 'b' * 40), ('older', 'c' * 40))['old']), 2)
        self.leave(('short', 'abc'), status=1, violation='invalid_recovery')
        self.restart()
        self.leave(('late', 'd' * 40), status=1, violation='invalid_recovery')


class RestartedDeliveryTest(StartsOver, journal.JournalFixture):
    """The rest of the delivery goes by the rules of any delivery, from the commit its first dispatch names."""
    base_ref = 'main'

    def setUp(self):
        super().setUp()
        self.git('checkout', '-qb', 'planning')

    def test_a_blocked_attempt_is_replaced_from_the_same_start(self):
        self.replace_blocked(preflight=False)
        first, second = (metadata(Path(self.factory.parent / self.ticket / name))
                         for name in ('ticket-dispatch.md', 'ticket-dispatch-02.md'))
        self.assertEqual({key: second[key] for key in ('restart', 'base', 'base_revision')},
                         {key: first[key] for key in ('restart', 'base', 'base_revision')})
        brief = self.worktree / '.sdlc/orchestrations' / self.run_id / 'ticket-run.md'
        self.assertIn(first['base_revision'], brief.read_text())


class RestartedPublishTest(StartsOver, PublishingFixture):
    def test_the_first_push_never_takes_over_a_branch_of_somebody_else(self):
        self.deliver()
        self.grant('push', 'pull-request', 'merge', tickets=[self.ticket])
        self.git('push', '-q', 'origin', 'main~0:refs/heads/delivery')
        started = metadata(Path(self.pinned['dispatch']))['base_revision']
        self.git('push', '-q', '-f', 'origin', f'{started}:refs/heads/delivery')
        self.assertEqual(self.problems('push'), ['branch_exists'])
        self.publish('push', status=1)
        self.assertEqual(self.remote('rev-parse', 'delivery'), started)
        self.git('push', '-q', 'origin', ':refs/heads/delivery')
        self.open_pull_request()
        self.assertEqual(self.publish('push')['state'], 'pushed')  # A repeat, as after a lost answer.
        self.assertEqual(self.publish('merge')['state'], 'merged')


if __name__ == '__main__':
    unittest.main()
