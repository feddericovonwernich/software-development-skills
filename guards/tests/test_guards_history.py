"""guards/HISTORY.md records every rule, and only rules that exist or existed."""
from pathlib import Path
import re
import unittest

from guards import rules

HISTORY = Path(__file__).resolve().parents[1] / 'HISTORY.md'
FIELDS = ('Scope', 'Added', 'Prevents', 'Incident', 'Comply')


def entries(section):
    text = HISTORY.read_text()
    body = text.split(f'\n## {section}\n', 1)[1].split('\n## ', 1)[0]
    return {match.group(1): match.group(2) for match in re.finditer(r'^### (\S+)\n(.*?)(?=^### |\Z)', body, re.M | re.S)}


class HistoryTest(unittest.TestCase):
    def test_every_active_rule_has_one_entry_and_every_entry_a_rule(self):
        registered = {rule.id for rule in rules.registry()}
        self.assertEqual(set(entries('Active')), registered,
                         'Add a guards/HISTORY.md entry for each new rule; move a removed rule to Retired')

    def test_entries_give_every_field_and_the_rule_scope(self):
        scopes = {rule.id: rule.scope for rule in rules.registry()}
        for rule_id, body in entries('Active').items():
            with self.subTest(rule=rule_id):
                for field in FIELDS:
                    self.assertRegex(body, rf'(?m)^- \*\*{field}:\*\* \S', f'{rule_id} lacks {field}')
                self.assertRegex(body, rf'(?m)^- \*\*Scope:\*\* {scopes[rule_id]}$')
                self.assertRegex(body, r'(?m)^- \*\*Added:\*\* .*#\d+')

    def test_retired_rules_are_not_registered(self):
        retired = set(entries('Retired'))
        self.assertFalse(retired & {rule.id for rule in rules.registry()})
        for rule_id, body in entries('Retired').items():
            with self.subTest(rule=rule_id):
                self.assertRegex(body, r'(?m)^- \*\*Retired:\*\* .*#\d+', 'Say which PR retired it and why')


if __name__ == '__main__':
    unittest.main()
