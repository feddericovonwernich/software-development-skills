"""Reading the frontmatter of records (core.parse_frontmatter): equal text is parsed once, and nobody shares the value."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from support.cli import FACTORY

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib import core


class FrontmatterTest(unittest.TestCase):
    def test_equal_text_is_parsed_once_and_a_caller_cannot_change_what_the_next_one_reads(self):
        text = 'name: unique to this test\nitems: [{id: 1}]\nday: 2026-12-25\n'
        with patch.object(core.yaml, 'load', wraps=core.yaml.load) as load:
            first = core.parse_frontmatter(text)
            first['items'][0]['id'] = 2
            first['more'] = True
            self.assertEqual(core.parse_frontmatter(text)['items'], [{'id': 1}])
            self.assertNotIn('more', core.parse_frontmatter(text))
            self.assertEqual(load.call_count, 1)

    def test_a_changed_file_is_read_again_and_a_wrong_one_is_refused_every_time(self):
        with tempfile.TemporaryDirectory() as root:
            note = Path(root, 'note.md')
            for state in ('one', 'two'):
                note.write_text(f'---\nstate: {state}\n---\nBody\n')
                self.assertEqual(core.load_note(note), ({'state': state}, 'Body\n'))
            note.write_text('---\nstate: one\nstate: two\n---\n')
            for _ in range(2):
                with self.assertRaises(core.Failure) as refused:
                    core.load_note(note)
                self.assertEqual(refused.exception.code, 'invalid_frontmatter')


if __name__ == '__main__':
    unittest.main()
