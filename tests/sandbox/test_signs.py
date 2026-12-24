"""What a project's checkouts show of work that is not finished (src/sandbox/sandboxlib/signs.py, ADR-047)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support import ROOT
from support.cli import FACTORY
from support.unfinished import RUNS, Project, git

sys.path[:0] = [str(ROOT / 'src/sandbox'), str(FACTORY.parent)]
from factorylib.cli import hold
from factorylib.core import Failure
from factorylib.planning.model.identity import TICKET_ID
from sandboxlib import records, signs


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
        self.effect(resolved=True)
        self.project.event('recovery', 'DEM-T-001', state='adopted')
        self.project.event('restarts', 'DEM-T-001', kind='started')
        for status in ('Done', 'Cancelled'):
            self.project.note('DEM-T-001', status)
            self.project.commit(status)
            self.assertEqual(self.seen(), ([], [], []))

    def effect(self, resolved=False):
        """The ledger of a delivery with one external effect, written by the factory's own code; returns its evidence."""
        run = self.root / RUNS / 'old'
        (run / 'holds').mkdir(parents=True)
        events = []
        hold._append(run / 'holds', events, dict(action='record', attempt='replay', effects=['sent a message']))
        proof = self.project.write(f'{RUNS}/old/evidence/seen.txt', 'nothing was sent')
        if resolved:
            hold._append(run / 'holds', events, dict(action='resolve', attempt='replay', authorized=True, replaces=None,
                                                     evidence='evidence/seen.txt', sha256=hashlib.sha256(proof.read_bytes()).hexdigest()))
        return proof

    def test_an_effect_is_open_exactly_when_the_delivery_says_so(self):
        def both():
            run = self.root / RUNS / 'old'
            found = signs.open_effects(run)
            self.assertEqual(found, [one['attempt'] for one in hold.holds_at(run) if one['state'] != 'resolved'])
            return found
        proof = self.effect(resolved=True)
        self.assertEqual(both(), [])
        proof.write_text('something else')
        self.assertEqual(both(), ['replay'])
        kept = proof.rename(proof.with_name('moved'))
        self.assertEqual(both(), ['replay'])
        proof.symlink_to(kept)
        self.assertEqual(both(), ['replay'])
        last = self.root / RUNS / 'old/holds/event-000002.md'
        text = last.read_text()
        last.chmod(0o600)
        for damage in (text.replace('sequence: 2', 'sequence: 3'), text.replace('authorized: true', 'authorized: false'),
                       text.replace('attempt: replay', 'attempt: other')):
            with self.subTest(damage=damage):
                last.write_text(damage)
                with self.assertRaises(Failure):
                    hold.holds_at(self.root / RUNS / 'old')
                with self.assertRaises(signs.Unreadable):
                    signs.signs(self.root)
        last.write_text(text.replace('replaces: null', 'replaces: 7'))  # Only the factory's own code looks at this.
        with self.assertRaisesRegex(signs.Unreadable, 'malformed'):
            signs.signs(self.root, **records.readers())

    def test_every_ticket_id_of_the_factory_is_one_here(self):
        for ticket in ('DEM-T-001', 'SHOP-E2E-001', 'A1-B2-1000', 'dem-t-001', 'DEM-T', 'DEM--001', '1A-T-001', 'DEM-T-000', 'DEM-T-01', 'DEM-T-010'):
            with self.subTest(ticket=ticket):
                self.assertEqual(bool(signs.TICKET.fullmatch(ticket)), bool(TICKET_ID.fullmatch(ticket)))
        self.project.write(f'{RUNS}/old/factory/SHOP-E2E-001/ticket-dispatch.md', 'cut short')
        self.assertEqual(self.seen()[1], ['SHOP-E2E-001'])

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

    def test_a_status_is_read_as_the_factory_reads_it(self):
        for status in ('Blocked # waits for the owner', '"Blocked"', "'In Progress' # again"):
            with self.subTest(status=status):
                self.project.note('DEM-T-001', status)
                self.assertEqual(self.seen()[1], ['DEM-T-001'])
        for note, plain in (('status: Ready\nstatus: Blocked', None), ('"status": Blocked', 'Blocked'), ('{status: Blocked}', 'Blocked'),
                            ('status: "\\x42locked"', 'Blocked'), ('status: !!str Blocked', 'Blocked'), ('status: &a Blocked', 'Blocked'),
                            ('status: In\n  Progress', 'In Progress'), ('status: >-\n  Blocked', 'Blocked'),
                            ('more:\n  status: Done\n"st\\x61tus": Blocked', 'Blocked')):
            self.project.write('obsidian-vault/tickets-system/demo/tickets/DEM-T-001-work.md', f'---\n{note}\n---\nTicket ID: DEM-T-001\n')
            with self.subTest(note=note):
                with self.assertRaisesRegex(signs.Unreadable, 'not one plain line'):
                    signs.signs(self.root)
                if plain:
                    self.assertEqual(list(signs.signs(self.root, **records.readers())['tickets']), ['DEM-T-001'])
                else:
                    with self.assertRaises(signs.Unreadable):
                        signs.signs(self.root, **records.readers())

    def test_a_finished_ticket_goes_on_only_where_its_end_is_known(self):
        old = self.project.worktree('old', 'old')
        self.project.note('DEM-T-001', 'In Progress', old)
        self.project.commit('Started', old)
        self.project.note('DEM-T-001', 'Done')
        self.project.commit('Done')
        self.assertEqual(self.seen()[1], [])
        again = self.project.worktree('again', 'again')  # From the commit that finished it.
        self.project.note('DEM-T-001', 'Blocked', again)
        self.assertEqual(self.seen()[1], ['DEM-T-001'])
        path = self.project.note('DEM-T-001', 'Done')
        path.write_text(path.read_text() + 'A correction of the text.\n')
        self.project.commit('Not what finished it')
        apart = self.project.worktree('apart', 'apart')
        git(apart, 'checkout', '-q', '--orphan', 'unrelated')
        self.project.note('DEM-T-002', 'Done')
        self.project.commit('Another ticket is over')
        self.assertEqual(self.seen()[1], ['DEM-T-001'])
        self.project.note('DEM-T-002', 'Blocked', apart)  # Nothing says that this is older.
        self.assertEqual(self.seen()[1], ['DEM-T-001', 'DEM-T-002'])
        self.project.note('DEM-T-002', 'Done', apart)
        self.assertEqual(self.seen()[1], ['DEM-T-001'])
        git(self.root, 'mv', path, path.with_name('DEM-T-001-renamed.md'))
        self.project.commit('Nor this')
        self.assertEqual(self.seen()[1], ['DEM-T-001'])
        self.project.commit('Blocked', again)
        git(self.root, 'merge', '-q', '-s', 'ours', '-m', 'What was taken up again ended here', 'again')
        self.assertEqual(self.seen()[1], [])

    def test_a_ticket_finished_in_a_linked_checkout_stands_open_only_for_a_move(self):
        self.project.note('DEM-T-001', 'In Progress')
        self.project.commit('Started')
        tree = self.project.worktree('planning', 'planning')
        self.project.note('DEM-T-001', 'Done', tree)
        self.project.commit('Done', tree)
        self.assertEqual(self.seen()[1], ['DEM-T-001'])  # What travels says that it goes on.
        self.assertEqual(signs.signs(self.root, anywhere=True)['tickets'], {})

    def test_what_holds_a_ticket_moves_with_it_whatever_its_note_says(self):
        self.project.note('DEM-T-001', 'Done')
        self.project.commit('Done')
        old = [['old-work', 'b' * 40]]
        self.project.event('restarts', 'DEM-T-001', kind='left', branches=old)
        self.assertEqual(signs.signs(self.root)['tickets']['DEM-T-001']['branches'], old)
        self.assertEqual(signs.signs(self.root, anywhere=True)['tickets'], {})  # Nobody has to do anything here.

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
        found = signs.signs(self.root)['tickets']['DEM-T-001']  # Its dispatch was never published, so the mark still counts.
        self.assertEqual((found['branches'], 'no first dispatch' in found['found'][0]), (old, True))
        self.project.event('archive', 'old', files=[dict(path='/gone/factory/DEM-T-001/delivery.json')])
        found = signs.signs(self.root)['tickets']['DEM-T-001']
        self.assertEqual((found['branches'], len(found['found'])), (old, 1))

    def test_recoveries_and_effects_under_way_are_never_left(self):
        self.project.event('recovery', 'DEM-T-001', state='retired')
        self.effect()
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

    def test_a_common_commit_that_cannot_be_read_hides_nothing(self):
        self.project.note('DEM-T-001', 'In Progress')
        self.project.commit('Started')
        tree = self.project.worktree('old', 'old')
        lost = [git(self.root, 'rev-parse', f'HEAD:{path}') for path in (
            'obsidian-vault/tickets-system/demo/tickets/DEM-T-001-work.md', 'obsidian-vault/tickets-system/demo/tickets')]
        self.project.note('DEM-T-001', 'Done')
        self.project.commit('Done')
        self.project.note('DEM-T-001', 'Blocked', tree)
        self.project.commit('Blocked', tree)
        self.assertEqual(self.seen()[1], [])
        for oid in lost:  # First only the note, then the folder that lists it too.
            (self.root / '.git/objects' / oid[:2] / oid[2:]).unlink()
            with self.subTest(oid=oid):
                self.assertEqual(self.seen()[1], ['DEM-T-001'])

    def test_the_reader_runs_from_standard_input_and_finds_each_project_once(self):
        tree = self.project.worktree('delivery', 'feature/one')
        self.project.delivery(tree)
        broken = Project(self.root.parent / 'broken')
        broken.write(f'{RUNS}/old/layout.json', '{')
        crashed = Project(self.root.parent / 'crashed')
        (crashed.root / '.git/HEAD').write_text('')
        program = '\n'.join((ROOT / path).read_text() for path in (
            'src/bin/factorylib/delivery/ticket/runs.py', 'src/sandbox/sandboxlib/signs.py'))
        done = subprocess.run([sys.executable, '-I', '-', tree, self.root, self.root / 'obsidian-vault', self.root.parent, broken.root, crashed.root / 'obsidian-vault', '/none'],
                              input=program, capture_output=True, text=True, timeout=30)
        found = json.loads(done.stdout)
        self.assertEqual(sorted(found), sorted(map(str, (self.root, broken.root, crashed.root))), done.stderr)
        self.assertIn('git rev-parse failed', found[str(crashed.root)]['error'])
        self.assertIn('DEM-T-001', found[str(self.root)]['tickets'])
        self.assertIn('cannot be read', found[str(broken.root)]['error'])


if __name__ == '__main__':
    unittest.main()
