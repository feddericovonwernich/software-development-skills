"""The commands-take-no-session-name rule, on a copy of src/bin/factorylib with one defect introduced at a time."""
from pathlib import Path
import shutil
import tempfile
import unittest

from guards import rules
from guards.rules.code import naming

SOURCE = rules.ROOT / 'src/bin/factorylib'


class SessionNameRuleTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(SOURCE, root / 'src/bin/factorylib', ignore=shutil.ignore_patterns('__pycache__'))
        # The CLI's modules load the run-layout program beside factorylib when imported.
        shutil.copy2(rules.ROOT / 'src/bin/factory-run-layout', root / 'src/bin/factory-run-layout')
        self.context = rules.Context(root=root)
        self.lib = self.context.factorylib

    def breaches(self):
        return [(Path(path).relative_to(self.context.root).as_posix(), line, message)
                for path, line, message in naming.commands_take_no_session_name(self.context)]

    def replace(self, relative, old, new):
        module = self.lib / relative
        source = module.read_text()
        self.assertEqual(source.count(old), 1, old)
        module.write_text(source.replace(old, new))

    def test_a_command_that_lets_its_caller_name_a_session_is_refused(self):
        self.assertEqual(self.breaches(), [])
        # dispatch prepare took --writer before ADR-044, and prepare-ticket --orchestrator.
        self.replace('cli/dispatch.py', "    action.add_argument('--body', required=True",
                     "    action.add_argument('--writer')\n    action.add_argument('--body', required=True")
        found = self.breaches()
        self.assertEqual([(path, message.split(':')[0]) for path, _, message in found],
                         [('src/bin/factorylib/cli/dispatch.py', '`factory dispatch prepare` takes --writer')])
        self.assertIn('Assignment', found[0][2])
        self.assertIn("'--writer'", (self.lib / 'cli/dispatch.py').read_text().splitlines()[found[0][1] - 1])

    def test_a_command_that_checks_a_name_is_accepted_and_one_that_no_longer_does_is_stale(self):
        # handoff accept checks the observed writer: an attestation, not a name the caller chooses.
        self.replace('cli/handoff.py', "            action.add_argument('--writer', required=True)\n", '')
        (path, line, message), = naming.commands_take_no_session_name(self.context)
        self.assertEqual((path, message), (rules.ROOT / 'guards/rules/code/naming.py',
                                           '`factory handoff accept` no longer takes --writer: remove it from ATTESTING'))
        self.assertIn("('handoff', 'accept', '--writer')", path.read_text().splitlines()[line - 1])


if __name__ == '__main__':
    unittest.main()
