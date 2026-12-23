"""What a project's checkouts show of work that is not finished (src/sandbox/sandboxlib/signs.py, ADR-047)."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support import ROOT
from support.unfinished import RUNS, Project, git

sys.path.insert(0, str(ROOT / 'src/sandbox'))
from sandboxlib import signs


class SignsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='signs ')
        self.addCleanup(temp.cleanup)
        self.project = Project(Path(temp.name).resolve() / 'shop')
        self.root = self.project.root

    def seen(self):
        found = signs.signs(self.root)
        return found['runs'], sorted(found['tickets']), found['refused']

    def test_a_finished_project_shows_nothing(self):
        self.assertEqual(self.seen(), ([], [], []))
        self.project.delivery(self.root)
        self.project.write(f'{RUNS}/old/factory/ended-owners/x', '')
        self.project.write(f'{RUNS}/old/holds/event-000001.md', '---\nsequence: 1\naction: record\nattempt: replay\n---\n')
        self.project.write(f'{RUNS}/old/holds/event-000002.md', '---\nsequence: 2\naction: resolve\nattempt: replay\n---\n')
        self.project.event('recovery', 'DEM-T-001', state='adopted')
        self.project.event('restarts', 'DEM-T-001', kind='started')
        for status in ('Done', 'Cancelled'):
            self.project.note('DEM-T-001', status)
            self.project.commit(status)
            self.assertEqual(self.seen(), ([], [], []))

    def test_a_delivery_counts_whatever_its_note_says_and_brings_its_branches(self):
        tree = self.project.worktree('delivery', 'feature/one')
        self.project.delivery(tree)
        tip = self.project.commit('Work', self.project.write('work', 'x', tree).parent)
        self.assertEqual(signs.signs(self.root)['tickets']['DEM-T-001']['branches'], [['feature/one', tip]])
        for name, content in ((f'{RUNS}/old/factory-record', '/plan/factory/DEM-T-001/delivery.json\n'),
                              (f'{RUNS}/old/ticket-run.md', '---\nticket: DEM-T-001\n---\n'),
                              (f'{RUNS}/old/ticket-run.md', '# Ticket run\nTicket: DEM-T-001\n'),
                              (f'{RUNS}/old/factory/factory-run.md', '---\nattempts:\n- ticket: DEM-T-001\n---\n'),
                              (f'{RUNS}/old/factory/DEM-T-001/ticket-dispatch.md', '---\nbranch: feature/one\n---\n')):
            with self.subTest(name=name):
                (tree / f'{RUNS}/old/layout.json').unlink(missing_ok=True)
                path = self.project.write(name, content)
                self.assertEqual(self.seen()[1], ['DEM-T-001'])
                path.unlink()
                if path.parent.name == 'DEM-T-001':
                    path.parent.rmdir()
        self.assertEqual(self.seen(), ([], [], []))

    def test_the_branch_that_a_dispatch_names_is_an_old_one_too(self):
        git(self.root, 'branch', 'feature/two')
        self.project.write(f'{RUNS}/old/factory/DEM-T-001/ticket-dispatch.md', '---\nbranch: feature/two\n---\n')
        self.assertEqual(signs.signs(self.root)['tickets']['DEM-T-001']['branches'], [['feature/two', git(self.root, 'rev-parse', 'HEAD')]])

    def test_a_note_under_way_counts_committed_or_not_unless_the_ticket_travels_finished(self):
        tree = self.project.worktree('planning', 'planning')
        self.project.note('DEM-T-001', 'In Progress', tree)
        self.assertEqual(self.seen()[1], ['DEM-T-001'])
        self.project.commit('Started', tree)
        self.assertEqual(self.seen()[1], ['DEM-T-001'])
        self.project.note('DEM-T-001', 'Done')
        self.assertEqual(self.seen()[1], ['DEM-T-001'])  # Done here, but not in the commit that travels.
        self.project.commit('Done')
        self.assertEqual(self.seen()[1], [])

    def test_a_run_that_nobody_released_counts_without_a_ticket(self):
        self.project.write(f'{RUNS}/old/factory/owner.lock/owner.json', '{}')
        self.assertEqual((len(self.seen()[0]), self.seen()[1:]), (1, ([], [])))

    def test_marks_and_archived_deliveries_count_with_every_old_branch(self):
        old = [['old-work', 'b' * 40]]
        self.project.event('restarts', 'DEM-T-001', kind='left', branches=old)
        self.assertEqual(signs.signs(self.root)['tickets']['DEM-T-001']['branches'], old)
        self.project.event('restarts', 'DEM-T-001', 1, kind='restart')
        self.project.event('restarts', 'DEM-T-001', 2, kind='restored')
        self.assertEqual(signs.signs(self.root)['tickets']['DEM-T-001']['branches'], old)
        self.project.event('restarts', 'DEM-T-001', 3, kind='started')
        self.assertEqual(self.seen()[1], [])
        self.project.event('archive', 'old', files=[dict(path='/gone/factory/DEM-T-001/delivery.json')])
        self.assertEqual(self.seen()[1], ['DEM-T-001'])

    def test_recoveries_and_effects_under_way_are_never_left(self):
        self.project.event('recovery', 'DEM-T-001', state='retired')
        self.project.write(f'{RUNS}/old/holds/event-000001.md', '---\nsequence: 1\naction: record\nattempt: replay\n---\n')
        refused = ' '.join(self.seen()[2])
        self.assertIn('it is retired', refused)
        self.assertIn('external effects of replay', refused)

    def test_what_cannot_be_read_or_says_two_things_is_said(self):
        path = self.project.write(f'{RUNS}/old/layout.json', '{')
        event = self.project.event('restarts', 'DEM-T-001', kind='left')
        for damage in (lambda: None, lambda: path.write_text(json.dumps(dict(ticket='DEM-T-002'))),
                       lambda: (path.unlink(), event.write_bytes(b'{"kind": "started"}'))):
            damage()
            self.project.write(f'{RUNS}/old/factory-record', '/plan/factory/DEM-T-001/delivery.json')
            with self.assertRaises(signs.Unreadable):
                signs.signs(self.root)

    def test_the_reader_runs_from_standard_input_and_finds_each_project_once(self):
        tree = self.project.worktree('delivery', 'feature/one')
        self.project.delivery(tree)
        broken = Project(self.root.parent / 'broken')
        broken.write(f'{RUNS}/old/layout.json', '{')
        program = '\n'.join((ROOT / path).read_text() for path in (
            'src/bin/factorylib/delivery/ticket/runs.py', 'src/sandbox/sandboxlib/signs.py'))
        done = subprocess.run([sys.executable, '-I', '-', tree, self.root, self.root / 'obsidian-vault', self.root.parent, broken.root, '/none'],
                              input=program, capture_output=True, text=True, timeout=30)
        found = json.loads(done.stdout)
        self.assertEqual(sorted(found), sorted(map(str, (self.root, broken.root))), done.stderr)
        self.assertIn('DEM-T-001', found[str(self.root)]['tickets'])
        self.assertIn('cannot be read', found[str(broken.root)]['error'])


if __name__ == '__main__':
    unittest.main()
