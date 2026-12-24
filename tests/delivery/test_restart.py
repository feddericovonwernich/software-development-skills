"""Starting a ticket over once its earlier delivery is over somewhere else (ADR-047)."""
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from support import journal
from support.cli import FACTORY
from support.handoff import metadata
from support.publishing import PublishingFixture
from support.restart import OWNER, STATEMENTS, RestartFixture, StartsOver

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _baseline, _durable, _restart, recovery
from factorylib.cli import ticket as ticket_command
from factorylib import runtime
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
        self.leave(('old-work', 'b' * 40), status=1, violation='delivery_exists')  # Its delivery is here, and was not left anywhere.
        _restart._append(_durable.store(self.root), None, self.ticket, 'left', branches=[('old-work', 'b' * 40)], found='a race')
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
        self.note.write_bytes(blocked + b'late edit\n')
        self.restart(status=1, violation='stale_ticket')
        self.note.write_bytes(blocked)
        self.restart()
        self.assertEqual(self.note.read_bytes(), self.ready)

    def test_a_restored_note_that_is_lost_before_its_commit_comes_back(self):
        self.revise('Blocked')
        found = self.restart()
        self.git('restore', 'obsidian-vault')
        self.assertIn(b'Blocked', self.note.read_bytes())
        self.assertEqual(self.restart(), found)
        self.assertEqual(self.note.read_bytes(), self.ready)

    def test_a_start_that_left_no_dispatch_is_open_to_a_later_run(self):
        self.revise('In Progress')
        decided = self.restart()['restart']
        self.commit('Ready again')
        with _restart.starting(self.root, self.ticket, self.run_id, decided):
            pass  # And the process dies before it publishes the dispatch.
        self.assertEqual(_restart.current(self.root, self.ticket)['kind'], 'started')
        check = ('schedule', 'check', self.manifest, '--ticket', self.ticket)
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='later'):
            self.cli(*check)
        with _restart.starting(self.root, self.ticket, 'later', decided):
            pass
        self.assertEqual(_restart.current(self.root, self.ticket)['run'], 'later')
        self.save(self.prepared, *self.first_dispatch())  # Nothing of the later run's dispatch is here either.
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='later'):
            self.cli(*check, status=1)

    def test_an_interrupted_start_still_belongs_to_its_history(self):
        self.git('branch', 'older')
        self.revise('In Progress')
        decided = self.restart()['restart']
        self.commit('Ready again')
        with _restart.starting(self.root, self.ticket, self.run_id, decided):
            pass  # And the process dies before it publishes the dispatch.
        started = _restart.current(self.root, self.ticket)
        self.git('switch', '-q', 'older')
        self.cli(*self.first_dispatch(), status=1, violation='ticket_not_eligible')
        self.git('switch', '-q', 'planning')
        self.save(self.prepared, *self.first_dispatch())
        self.assertEqual(_restart.current(self.root, self.ticket), started)  # The same start, not a second one.

    def test_nobody_takes_a_start_while_its_dispatch_is_being_published(self):
        self.revise('In Progress')
        decided = self.restart()['restart']
        said = []

        def compete():
            try:
                with _restart.starting(self.root, self.ticket, 'later', decided):
                    said.append('started')
            except Failure as reason:
                said.append(reason.code)
        other = threading.Thread(target=compete)
        with _restart.starting(self.root, self.ticket, self.run_id, decided):
            other.start()
            other.join(0.3)  # Without the lock it would have started by now.
            self.assertEqual(said, [])
            path = self.factory.parent / self.ticket / 'ticket-dispatch.md'
            path.parent.mkdir()
            path.write_text('published')
        other.join(10)
        self.assertEqual(said, ['recovery_hold'])
        with self.assertRaises(Failure), _restart.starting(self.root, self.ticket, self.run_id, 'another decision'):
            pass

    def second(self, revision='HEAD'):
        """Another planning checkout of the same repository."""
        other = self.base / 'second'
        self.git('worktree', 'add', '-qb', 'second', other, revision)
        return other

    def test_a_restart_belongs_to_the_history_it_was_decided_on(self):
        older = self.second()  # Where the note is an older Ready version.
        self.revise('In Progress')
        self.restart()
        self.commit('Ready again')
        newer = self.base / 'third'
        self.git('worktree', 'add', '-qb', 'third', newer)
        with self.assertRaises(Failure) as caught:
            recovery.require_access(older, self.ticket, 'other')
        self.assertIn('on the branch planning', str(caught.exception))
        for root in (self.root, newer):
            self.assertIsNone(recovery.require_access(root, self.ticket, 'other'))
        self.git('switch', '-qc', 'older', 'second')  # The same folder, and not the same history.
        self.cli(*self.first_dispatch(), status=1, violation='ticket_not_eligible')
        self.restart()  # The owner decides again, for this one.
        self.save(self.prepared, *self.first_dispatch())
        with self.assertRaises(Failure):
            recovery.require_access(newer, self.ticket, 'other')

    def test_a_dispatch_lost_before_the_launch_can_be_prepared_again(self):
        self.revise('In Progress')
        self.restart()
        self.commit('Ready again')
        prepared = self.save(self.prepared, *self.first_dispatch())
        self.cli(*self.pin)

        def kind():
            return _restart.standing(self.root, self.ticket, 'other')['kind']
        self.assertEqual(kind(), 'started')
        folder, away = self.factory.parent / self.ticket, self.base / 'away'
        index = self.factory.read_bytes()
        for launched, expected in ((False, 'restored'), (True, 'started')):
            if launched:
                self.reserve(prepared)
            folder.rename(away)
            self.factory.write_text('# Factory run\n')
            with self.subTest(launched=launched):
                self.assertEqual(kind(), expected)  # Once claimed, somebody may have worked on it.
            away.rename(folder)
            self.factory.write_bytes(index)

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

    def test_the_base_is_a_branch_and_not_one_of_the_old_delivery(self):
        old = self.tree_commit('Unfinished', self.revision('main'))
        for name in ('old-work', 'copy'):
            self.git('update-ref', f'refs/remotes/origin/{name}', old)
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        self.leave(('old-work', old))
        self.restart()
        self.git('branch', 'old-work', old)
        self.git('update-ref', '-d', 'refs/remotes/origin/old-work')
        self.git('update-ref', 'refs/remotes/upstream/elsewhere', 'main')
        for base, violation in (('old-work', 'abandoned_base'), ('origin/old-work', 'dispatch_identity'), ('HEAD', 'dispatch_identity'),
                                (old, 'dispatch_identity'), ('nowhere', 'dispatch_identity'), ('origin/elsewhere', 'dispatch_identity')):
            with self.subTest(base=base):
                self.cli(*self.based(base), status=1, violation=violation)
        self.git('update-ref', 'refs/remotes/origin/old-work', old)  # Now it can be a branch that others share, such as `develop`.
        self.assertIn("origin's default branch lacks it", self.judgments(*self.based('old-work')))

    def test_a_copy_of_the_old_delivery_as_base_is_a_question(self):
        old = self.tree_commit('Unfinished', self.revision('main'))
        self.git('update-ref', 'refs/remotes/origin/copy', old)
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        self.leave(('old-work', old))
        self.restart()
        self.assertIn("origin's default branch lacks it", self.judgments(*self.based('origin/copy')))

    def test_a_base_that_the_old_folder_was_on_is_judged_by_its_commits(self):
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.git('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')
        self.leave(('main', self.revision('main')))
        self.restart()
        self.git('tag', 'main', self.tree_commit('A tag of the same name', self.revision('main')))
        prepared = self.save(self.prepared, *self.first_dispatch())
        self.assertEqual(prepared['base_revision'], self.revision('refs/heads/main'))

    def based(self, base):
        words = [str(word) for word in self.first_dispatch()]
        words[words.index('--base') + 1] = base
        return words

    def judgments(self, *words):
        from support import factory_process
        done = factory_process.run([FACTORY, '--root', self.root, *(words or self.first_dispatch())], capture_output=True, text=True, timeout=10)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return ' '.join(json.loads(done.stdout)['judgment_required'])

    def test_the_pushes_of_a_delivery_say_nothing_about_a_later_one(self):
        first = dict(ticket=self.ticket, branch='delivery', base_revision='a' * 40, restart='r')
        parent, head = self.revision('main'), self.tree_commit('More', self.revision('main'))
        _baseline.note_push(self.root, self.root, first, parent, 'seen')
        for later, foreign in ((first, False), (dict(first, restart='s'), True), (dict(first, recovery='o'), True),
                               (dict(first, ticket='DEM-T-009'), True)):
            for remote in (parent, head):
                with self.subTest(later=later, remote=remote):
                    self.assertEqual(_baseline.foreign_remote(self.root, self.root, later, remote, 'c' * 40), foreign)

    def test_unknown_old_branches_are_a_question_and_not_a_refusal(self):
        self.revise('In Progress')
        self.restart()
        self.commit('Ready again')
        self.assertIn('not known here', self.judgments())

    def test_an_ordinary_ticket_does_not_start_on_commits_of_somebody_else(self):
        self.git('branch', 'delivery', self.tree_commit('Somebody else', self.revision('main')))
        self.cli(*self.first_dispatch(), status=1, violation='branch_exists')
        self.cli(*self.first_dispatch('--base-revision', self.revision('main')), status=1, violation='dispatch_identity')
        self.cli(*self.based('nowhere'), status=1, violation='dispatch_identity')  # Nothing to compare the branch with.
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

    def test_only_a_push_of_this_delivery_makes_the_branch_its_own(self):
        self.deliver()
        self.grant('push', tickets=[self.ticket])
        first = self.head()
        self.git('push', '-q', 'origin', f'{first}:refs/heads/delivery')
        self.further()
        self.assertEqual(self.problems('push'), ['branch_exists'])  # Its commit is ours, and somebody else put it there.
        self.git('push', '-q', 'origin', ':refs/heads/delivery')
        self.assertEqual(self.publish('push')['state'], 'pushed')
        # Somebody adds to it, as with "Update branch" on GitHub, and the delivery takes that in.
        self.further()
        self.git('push', '-q', 'origin', f'{self.head()}:refs/heads/delivery')
        self.further()
        self.assertEqual(self.publish('push')['state'], 'pushed')

    def test_a_push_that_the_remote_did_not_take_proves_nothing(self):
        self.deliver()
        self.grant('push', tickets=[self.ticket])
        hook = self.root / '.git/hooks/pre-push'
        hook.parent.mkdir(exist_ok=True)
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        self.publish('push', status=1)
        hook.unlink()
        self.git('push', '-q', 'origin', f'{self.head()}:refs/heads/delivery')
        self.further()
        self.assertEqual(self.problems('push'), ['branch_exists'])

    def test_a_branch_made_between_the_check_and_the_push_stays(self):
        self.deliver()
        started = metadata(Path(self.pinned['dispatch']))['base_revision']
        self.git('push', '-q', 'origin', f'{started}:refs/heads/delivery')
        with self.assertRaises(Failure):
            runtime.push_commit(self.worktree, self.head(), 'delivery', new=True)
        self.assertEqual(self.remote('rev-parse', 'delivery'), started)
        runtime.push_commit(self.worktree, self.head(), 'delivery', new=False)
        runtime.push_commit(self.worktree, self.head(), 'another', new=True)
        self.assertEqual({self.remote('rev-parse', name) for name in ('delivery', 'another')}, {self.head()})

    def head(self):
        return self.git('-C', self.worktree, 'rev-parse', 'HEAD').stdout.decode().strip()

    def further(self):
        self.git('-C', self.worktree, '-c', 'user.name=T', '-c', 'user.email=t@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'More')


if __name__ == '__main__':
    unittest.main()
