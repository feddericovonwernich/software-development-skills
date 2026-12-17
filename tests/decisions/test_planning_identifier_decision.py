"""Is this a planning ID, and may the vault around it be trusted? (ADR-010)

A planning ID is canonical, `KEY-TYPE-NNN` with an ASCII number padded to three
digits and positive, on every surface that reads one: intake validation, ticket
readiness, the epic parent, the replay owner, allocation's inventory, filenames
and source intakes. Planning's `planning_id` pattern answers it. The governing
policies are read by one reader, and docs validation checks symlinks below each
root, never the root itself.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.cli.docs import symlinked_below
from factorylib.core import Failure

PROJECT = {'projectKey': 'DEM', 'ticketTypes': {'E': {'name': 'Epic', 'level': 'epic'},
                                                'T': {'name': 'Task', 'level': 'ticket'}}}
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


class TicketIdDecisionTest(unittest.TestCase):
    def test_non_ascii_digits_are_refused_everywhere(self):
        # The ticket ID check used int() > 0, which accepts any Unicode digit.
        identifier = f'DEM-T-{ARABIC_ONE}'
        identity = [v['message'] for v in planning.ticket_identity_violations(
            identifier, identifier, True, {'projectKey': 'DEM', 'entity': 'ticket', 'status': 'Ready'}, PROJECT,
            resumed=False, allow_pi=False)]
        self.assertIn('Ticket ID must be a padded positive ID belonging to this project', identity)
        self.assertTrue(planning.epic_parent_violations(f'DEM-E-{ARABIC_ONE}', PROJECT))
        self.assertFalse(planning.replay_required(identifier, {}, PROJECT, identifier))
        self.assertIsNone(planning.ticket_type(identifier))

    def test_canonical_ids_still_pass(self):
        self.assertEqual(planning.ticket_identity_violations(
            'DEM-T-001', 'DEM-T-001-x', True, {'projectKey': 'DEM', 'entity': 'ticket', 'status': 'Ready'}, PROJECT,
            resumed=False, allow_pi=False), [])
        self.assertEqual(planning.epic_parent_violations('DEM-E-010', PROJECT), [])
        self.assertTrue(planning.replay_required('DEM-T-001', {}, PROJECT, 'DEM-T-001'))
        self.assertTrue(planning.replay_required('DEM-T-000 DEM-T-001', {}, PROJECT, 'DEM-T-001'))
        self.assertEqual(planning.ticket_type('DEM-T-001'), 'T')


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
