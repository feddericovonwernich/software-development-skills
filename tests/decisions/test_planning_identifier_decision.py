"""Is this a planning ID, and may the vault around it be trusted? (ADR-010)

A planning ID is canonical, `KEY-TYPE-NNN` with an ASCII number padded to three
digits and positive, on every surface that reads one: intake validation, ticket
readiness, the epic parent, the replay owner, allocation's inventory, filenames
and source intakes. Planning's `planning_id` pattern answers it, and a note whose
filename and body disagree about its ID, or a second note that issues it, is refused. The governing
policies are read by one reader, and docs validation checks symlinks below each
root, never the root itself.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest

from support.cli import FACTORY
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.cli.docs import symlinked_below
from factorylib.core import Failure

PROJECT = {'projectKey': 'DEM', 'ticketTypes': {'E': {'name': 'Epic', 'level': 'epic'},
                                                'T': {'name': 'Task', 'level': 'ticket'}}}
LEGACY_TYPES = {**PROJECT['ticketTypes'], 'R': {'name': 'Request Intake', 'level': 'ticket'}}
ARABIC_ONE = '\u0660\u0660\u0661'  # '001' in Arabic-Indic digits: str.isdigit() and int() accept it


def intake_accepts(identifier):
    messages = [v['message'] for v in planning.intake_violations(identifier, {}, '', PROJECT, 'demo')]
    return 'Intake ID must belong to this project' not in messages


def issued(identifier):
    try:
        planning.IssuedIds('DEM', False, False).add(identifier, 'p')
    except Failure:
        return False
    return True


def inventoried(stem):
    try:
        return planning.inventory_filename_id('DEM', stem, 'p')
    except Failure:
        return None


class IntakeIdDecisionTest(unittest.TestCase):
    def test_every_intake_surface_agrees(self):
        # Intake validation used to accept DEM-R-1, which no inventory, filename or source intake recognizes.
        for identifier, canonical in (('DEM-R-001', True), ('DEM-R-1234', True), ('DEM-R-1', False),
                                      ('DEM-R-01', False), ('DEM-R-000', False), (f'DEM-R-{ARABIC_ONE}', False)):
            with self.subTest(identifier=identifier):
                answers = {
                    'intake': intake_accepts(identifier),
                    'filename': planning.filename_id(identifier + '-slug') == identifier,
                    'source': planning.source_intake_id('', identifier + '-slug') == identifier,
                    'inventory': inventoried(identifier + '-slug') == identifier,
                    'issued': issued(identifier),
                }
                self.assertEqual(answers, dict.fromkeys(answers, canonical))
        # The body's own ID wins over the filename's.
        self.assertEqual(planning.source_intake_id('Request Intake ID: DEM-R-002\n', 'DEM-R-001-x'), 'DEM-R-002')


class TicketIdDecisionTest(unittest.TestCase):
    def test_every_ticket_surface_takes_canonical_ids_and_refuses_non_ascii_digits(self):
        # The ticket ID check used int() > 0, which accepts any Unicode digit.
        identifier = f'DEM-T-{ARABIC_ONE}'
        identity = [v['message'] for v in planning.ticket_identity_violations(
            identifier, identifier, True, {'projectKey': 'DEM', 'entity': 'ticket', 'status': 'Ready'}, PROJECT,
            resumed=False, allow_pi=False)]
        self.assertIn('Ticket ID must be a padded positive ID belonging to this project', identity)
        self.assertTrue(planning.epic_parent_violations(f'DEM-E-{ARABIC_ONE}', PROJECT))
        self.assertFalse(planning.replay_required(identifier, {}, PROJECT, identifier))
        self.assertIsNone(planning.ticket_type(identifier))
        # Canonical IDs still pass.
        self.assertEqual(planning.ticket_identity_violations(
            'DEM-T-001', 'DEM-T-001-x', True, {'projectKey': 'DEM', 'entity': 'ticket', 'status': 'Ready'}, PROJECT,
            resumed=False, allow_pi=False), [])
        self.assertEqual(planning.epic_parent_violations('DEM-E-010', PROJECT), [])
        self.assertTrue(planning.replay_required('DEM-T-001', {}, PROJECT, 'DEM-T-001'))
        self.assertTrue(planning.replay_required('DEM-T-000 DEM-T-001', {}, PROJECT, 'DEM-T-001'))
        self.assertEqual(planning.ticket_type('DEM-T-001'), 'T')


class NoteIdentityTest(unittest.TestCase):
    def test_a_note_answers_to_the_id_its_filename_and_body_agree_on(self):
        ticket, other = 'DEM-T-001', 'DEM-T-002'
        for file_id, body_id, answer in ((ticket, ticket, True), ('', ticket, True), (other, other, False),
                                         (ticket, '', 'conflict'), (other, ticket, 'conflict'), (ticket, other, 'conflict')):
            with self.subTest(file_id=file_id, body_id=body_id):
                if answer == 'conflict':
                    refuses(self, 'conflicting_id', planning.note_matches, ticket, file_id, body_id, 'Ticket ID', 'p')
                else:
                    self.assertEqual(planning.note_matches(ticket, file_id, body_id, 'Ticket ID', 'p'), answer)
        # An intake numbered by filename alone still answers to its ID.
        self.assertTrue(planning.note_matches('DEM-R-001', 'DEM-R-001', '', 'Request Intake ID', 'p'))
        self.assertEqual(planning.only_note(['a'], 'X'), 'a')
        refuses(self, 'not_found', planning.only_note, [], 'X')
        refuses(self, 'ambiguous_id', planning.only_note, ['a', 'b'], 'X')

    def test_link_targets_stay_in_the_project(self):
        self.assertEqual(planning.link_target('[[tickets-system/demo/epics/DEM-E-001-x]]', 'demo', 'Parent', 'epics'),
                         'DEM-E-001-x.md')
        self.assertEqual(planning.link_target('[[tickets-system/demo/intake.md|Intake]]', 'demo', 'Source', ''), 'intake.md')
        for value in ('', '[[tickets-system/shop/epics/DEM-E-001-x]]', '[[tickets-system/demo/epics/../x]]'):
            refuses(self, 'invalid_link', planning.link_target, value, 'demo', 'Parent', 'epics')

    def test_an_id_is_issued_once(self):
        ids = planning.IssuedIds('DEM', shared=True, managed_r=False)
        ids.add('DEM-T-001', 'a')
        ids.add('DEM-R-001', 'b')
        ids.add('DEM-T-001', 'external', external=True)
        self.assertEqual(ids.found, {('T', 1): 'external', ('R', 1): 'b'})
        for identifier in ('DEM-T-001', 'DEM-E-001', 'DEM-T-000', 'OTH-T-002'):
            refuses(self, 'allocation_failed', ids.add, identifier, 'c')
        # Where intakes take their numbers from the shared counter, they collide with tickets too.
        for first, second in (('DEM-R-001', 'DEM-T-001'), ('DEM-T-001', 'DEM-R-001')):
            ids = planning.IssuedIds('DEM', shared=True, managed_r=True)
            ids.add(first, 'a')
            refuses(self, 'allocation_failed', ids.add, second, 'b')
        per_type = planning.IssuedIds('DEM', shared=False, managed_r=False)
        per_type.add('DEM-T-001', 'a')
        per_type.add('DEM-E-001', 'b')

    def test_the_inventory_reads_one_id_from_each_note(self):
        self.assertEqual(planning.inventory_filename_id('DEM', 'notes', 'p'), '')
        refuses(self, 'allocation_failed', planning.inventory_filename_id, 'DEM', 'DEM-T-01-x', 'p')
        types = PROJECT['ticketTypes']
        for file_id, text, known, answer in (
                ('DEM-T-001', 'Ticket ID: DEM-T-001\n', types, ('DEM-T-001', 'T')), ('DEM-T-001', '', types, ('DEM-T-001', 'T')),
                ('', 'Ticket ID: unallocated\n', types, ('', None)), ('', 'Ticket ID: DEM-PI-002\n', types, ('DEM-PI-002', 'PI')),
                ('', 'Request Intake ID: DEM-R-001\n', types, ('DEM-R-001', 'R')),
                ('', 'Request Intake ID: DEM-R-001\n', LEGACY_TYPES, ('DEM-R-001', 'R'))):
            self.assertEqual(planning.inventory_note_id('DEM', file_id, text, known, 'p'), answer)
        for file_id, text in (('', 'Ticket ID: DEM-T-001\nEpic ID:\n'), ('', 'Ticket ID: nonsense\n'), ('', 'Ticket ID: DEM-R-001\n'),
                              ('DEM-T-001', 'Ticket ID: DEM-T-002\n'), ('', 'Ticket ID: DEM-X-001\n'), ('', 'Ticket ID: DEM-E-001\n')):
            refuses(self, 'allocation_failed', planning.inventory_note_id, 'DEM', file_id, text, types, 'p')


class PolicyReaderDecisionTest(unittest.TestCase):
    def test_unreadable_and_undecodable_policies_fail_alike(self):
        # Bootstrap used to catch only OSError, so a non-UTF-8 policy escaped as a crash.
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / 'GOOD.md').write_text('rules')
            (folder / 'BINARY.md').write_bytes(b'\xff\xfe')
            self.assertEqual(planning.read_policies(folder, ('GOOD.md',), 'allocation_failed'), ('rules',))
            for name in ('MISSING.md', 'BINARY.md'):
                for code in ('allocation_failed', 'bootstrap_invalid'):
                    with self.subTest(name=name, code=code), self.assertRaises(Failure) as raised:
                        planning.read_policies(folder, ('GOOD.md', name), code)
                    self.assertEqual(raised.exception.code, code)
                    self.assertTrue(str(raised.exception).startswith('Cannot read governing policies: '))


class DocsSymlinkDecisionTest(unittest.TestCase):
    def test_links_below_the_root_count_and_the_root_does_not(self):
        # Implementation references used to count a symlinked root; link targets never did.
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base / 'real' / 'src').mkdir(parents=True)
            (base / 'real' / 'src' / 'a.py').write_text('')
            os.symlink(base / 'real', base / 'root')
            os.symlink(base / 'real' / 'src', base / 'real' / 'linked')
            root = base / 'root'
            self.assertFalse(symlinked_below(root / 'src' / 'a.py', root))
            self.assertTrue(symlinked_below(root / 'linked' / 'a.py', root))
            os.symlink(base / 'real' / 'src' / 'a.py', base / 'real' / 'src' / 'b.py')
            self.assertTrue(symlinked_below(root / 'src' / 'b.py', root))
