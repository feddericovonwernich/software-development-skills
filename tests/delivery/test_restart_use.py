"""When a restart is used up, as recovery, a move and a standalone start each see it (ADR-047)."""
import json
import os
import sys
from unittest.mock import patch

from support import ROOT
from support.cli import FACTORY
from support.restart import RestartFixture

sys.path[:0] = [str(ROOT / 'src/sandbox'), str(FACTORY.parent)]
from factorylib.cli import _restart, recovery
from factorylib.core import Failure
from sandboxlib import records, signs


class RestartUseTest(RestartFixture):
    def test_a_start_that_was_cut_still_holds_the_ticket_for_a_later_run_and_for_a_move(self):
        old = ('old-work', 'b' * 40)
        self.leave(old)
        decided = self.restart()['restart']
        folder = self.factory.parent / self.ticket
        with _restart.starting(self.root, self.ticket, self.run_id, decided):
            folder.mkdir()  # And the process dies before the dispatch has its name.
            (folder / 'tmpabc').write_text('half')
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='later'):
            self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket)
        self.revise('Done')

        def moves():
            found = signs.signs(self.root, **records.readers())['tickets']
            return found.get(self.ticket, {}).get('branches')
        self.assertEqual(moves(), [list(old)])
        self.git('reset', '-q', '--hard', 'HEAD~1')
        self.save(self.prepared, *self.first_dispatch())
        self.revise('Done')
        self.assertIsNone(moves())  # Its delivery was here, and is over.

    def test_a_delivery_in_its_worktree_uses_the_restart_up_without_its_planning(self):
        self.leave(('old-work', 'b' * 40))
        decided = self.restart()['restart']
        delivery = self.base / 'delivery'
        self.git('worktree', 'add', '-qb', 'under-way', delivery, 'main')
        with _restart.starting(self.root, self.ticket, self.run_id, decided):
            pass  # As if the dispatch were lost, with its planning checkout.
        self.assertTrue(_restart.waits(self.root, self.ticket))
        run = delivery / '.sdlc/orchestrations' / self.run_id
        run.mkdir(parents=True)
        (run / 'layout.json').write_text(json.dumps(dict(ticket=self.ticket)))
        self.assertFalse(_restart.waits(self.root, self.ticket))
        with patch.dict(os.environ, SOFTWARE_FACTORY_RUN_ID='later'):
            self.assertIn('resume that run', str(self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket, status=1)))
        run.chmod(0o600)
        try:
            self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket, status=1, violation='recovery_unsafe')
        finally:
            run.chmod(0o700)
        (run / 'layout.json').write_text('{')
        self.cli('schedule', 'check', self.manifest, '--ticket', self.ticket, status=1, violation='recovery_unsafe')

    def test_a_restarted_ticket_does_not_start_under_a_journal_that_records_no_launch(self):
        delivery = self.base / 'by hand'
        self.git('worktree', 'add', '-qb', 'by-hand', delivery, 'main')
        self.leave(('old-work', 'b' * 40))
        managed, legacy = self.factory.read_bytes(), b'# Factory run\nLayout: round-first-v1\n'
        for unusable, violation in ((legacy, 'recovery_hold'), (b'', None), (managed[:len(managed) // 2], None),
                                    (managed.replace(self.run_id.encode(), b'f' * 32), 'invalid_journal')):
            self.factory.write_bytes(unusable)
            with self.subTest(unusable=unusable[:20]):
                self.restart(status=1, violation=violation)
        self.factory.unlink()
        self.restart(status=1, violation='invalid_journal')
        self.assertEqual(_restart.current(self.root, self.ticket)['kind'], 'left')  # Nothing was decided.
        self.factory.write_bytes(managed)
        self.restart()
        self.factory.write_bytes(legacy)
        self.cli(*self.first_dispatch(), status=1, violation='recovery_hold')
        self.factory.write_bytes(managed)
        prepared = self.save(self.prepared, *self.first_dispatch())
        self.cli(*self.pin)
        start = (self.root, self.ticket, self.run_id, delivery, str(self.factory))
        with self.assertRaisesRegex(Failure, 'reserve it first'):  # Nobody has asked the permission again.
            recovery.check_start(*start)
        self.reserve(prepared)
        self.assertIsNone(recovery.check_start(*start))
        self.git('-C', delivery, 'commit', '-q', '--allow-empty', '-m', 'Not where it was to start')
        with self.assertRaisesRegex(Failure, 'must start from'):
            recovery.check_start(*start)
        self.factory.write_bytes(legacy)
        with patch.object(self, 'root', delivery):
            self.cli('run', 'init', self.run_id, self.ticket, '--factory-run', self.factory, '--owner', 'owner',
                     status=1, violation='recovery_hold')

    def based(self, base):
        words = [str(word) for word in self.first_dispatch()]
        words[words.index('--base') + 1] = base
        return words

    def test_an_old_branch_that_origin_lacks_is_no_base_even_if_its_default_is_unknown(self):
        old = self.tree_commit('Unfinished', self.revision('main'))
        self.git('branch', 'old-work', old)
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.leave(('old-work', old))
        self.restart()
        self.cli(*self.based('old-work'), status=1, violation='abandoned_base')
        self.cli(*self.based('main'))

    def test_a_tag_is_not_the_branch_that_a_base_names(self):
        self.git('branch', 'delivery', self.tree_commit('Work of somebody else', self.revision('main')))
        self.git('tag', 'origin/main', 'delivery')
        self.cli(*self.based('origin/main'), status=1, violation='dispatch_identity')
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.cli(*self.based('origin/main'), status=1, violation='branch_exists')
        self.git('branch', '-qf', 'delivery', 'main')
        self.git('update-ref', 'refs/remotes/origin/develop', 'main')
        self.cli(*self.based('refs/heads/develop'), status=1, violation='dispatch_identity')  # Only origin has it.
        for base in ('refs/heads/planning~1', 'origin/main^0'):  # A revision is no branch that a delivery can go into.
            self.cli(*self.based(base), status=1, violation='dispatch_identity')
        self.cli(*self.based('origin/main'))
