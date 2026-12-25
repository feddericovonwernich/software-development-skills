"""One module says whether a native answer counts for the owner; the rule catches a second one (ADR-053)."""
from pathlib import Path
import shutil
import tempfile
import textwrap
import unittest

from guards import rules
from guards.rules.code import approvals


class ApprovalsRuleTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(rules.ROOT / 'src/bin/factorylib', root / 'src/bin/factorylib', ignore=shutil.ignore_patterns('__pycache__'))
        self.context = rules.Context(root=root)

    def test_a_command_that_judges_an_answer_itself_is_refused(self):
        self.assertEqual(list(approvals.one_door_for_answers(self.context)), [])
        (self.context.factorylib / 'cli/stray.py').write_text(textwrap.dedent('''
            from ..delivery import ticket
            from ..planning import answered_by

            def apply(entries, form, offered, events, now):
                approval = ticket.owner_approval(entries, form, field='f', label='l', session='s')
                return answered_by(approval, offered, events, now)
        '''))
        found = [(path.name, line, message.split(' itself')[0]) for path, line, message in approvals.one_door_for_answers(self.context)]
        self.assertEqual(sorted(found), [('stray.py', 3, 'asks answered_by'), ('stray.py', 6, 'asks owner_approval'), ('stray.py', 7, 'asks answered_by')])


if __name__ == '__main__':
    unittest.main()
