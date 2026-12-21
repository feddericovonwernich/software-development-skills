"""New vault notes are written in the YAML style Markdown formatters keep; delivery records keep theirs (#183)."""
import sys
import unittest

import yaml

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib._records import render, render_note

FIELDS = {'entity': 'ticket', 'version': 1.4, 'status': 'Draft', 'tags': ['tickets-system', 'ticket'],
          'created': '2026-12-21', 'epic': None, 'title': 'Scope: a colon needs quotes',
          'ticketTypes': {'T': {'name': 'Task', 'level': 'ticket'}},
          'name': 'A long project name: ' + 'notifications, approvals and acknowledged results ' * 3}


def header(text):
    return text.split('---\n', 2)[1]


class NoteStyleTest(unittest.TestCase):
    def test_quotes_are_double_and_lists_indented(self):
        written = header(render_note(FIELDS, '# Title\n'))
        self.assertNotIn("'", written)
        self.assertIn('created: "2026-12-21"\n', written)
        self.assertIn('title: "Scope: a colon needs quotes"\n', written)
        self.assertIn('tags:\n  - tickets-system\n  - ticket\n', written)
        self.assertIn('ticketTypes:\n  T:\n    name: Task\n', written)
        self.assertIn(f'name: "{FIELDS["name"]}"\n', written)  # Never folded: formatters rewrite a folded scalar.

    def test_the_note_reads_back_as_written(self):
        text = render_note(FIELDS, '# Title\n')
        metadata = yaml.safe_load(header(text))
        self.assertEqual({key: metadata[key] for key in FIELDS}, FIELDS)
        self.assertEqual(set(metadata) - set(FIELDS), {'factoryBuild', 'factorySourceRevision'})
        self.assertTrue(text.endswith('---\n# Title\n'))

    def test_records_keep_their_style(self):
        # A record a newer build replays must keep the bytes it was published with.
        self.assertIn("created: '2026-12-21'\n", header(render(FIELDS, '')))


if __name__ == '__main__':
    unittest.main()
