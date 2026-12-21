"""A note body with patch text is refused before any ticket transition (#183), asked with plain values."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.core import Failure

FENCE = '```'


class PatchTextTest(unittest.TestCase):
    def test_diff_markers_markdown_never_writes(self):
        for body in ('Notes:\n+\n', '+- Blocker: pasted\n', '+* item\n', '+## Notes\n', '@@ -1,4 +1,5 @@ Notes\n',
                     '--- a/ticket.md\n', '+++ b/ticket.md\n', 'diff --git a/x b/x\n',
                     FENCE + '\ncode\n' + FENCE + '\n+- after the fence\n'):
            with self.subTest(body=body):
                self.assertIn('patch text', planning.patch_text(body))

    def test_markdown_and_quoted_diffs_are_left_alone(self):
        for body in ('+1 from review\n', '+text\n', '+-5% tolerance\n', '- item\n- \n-\n', '---\n', '* item\n',
                     FENCE + 'diff\n+- quoted\n+\n@@ -1 +1 @@\n' + FENCE + '\nafter\n', '~~~\n+\n~~~\n',
                     FENCE + '\n+- an unclosed fence runs to the end\n'):
            with self.subTest(body=body):
                self.assertIsNone(planning.patch_text(body))

    def test_the_refusal_names_the_first_lines(self):
        problem = planning.patch_text('+- one\n+\n+- three\n+- four\n')
        self.assertIn("'+- one'; '+'; '+- three'; ...", problem)
        self.assertNotIn('four', problem)

    def test_every_transition_refuses_patch_text(self):
        body = '## Notes\n- Waiting for sandbox access\n'
        for old, to in (('Ready', 'In Progress'), ('Blocked', 'In Progress'), ('In Progress', 'Blocked'),
                        ('In Progress', 'Done')):
            with self.subTest(old=old, to=to):
                planning.admit_transition(old, to, 'Waiting for sandbox access', body)
                with self.assertRaises(Failure) as caught:
                    planning.admit_transition(old, to, 'Waiting for sandbox access', body.replace('- W', '+- W'))
                self.assertEqual(caught.exception.code, 'patch_text')


if __name__ == '__main__':
    unittest.main()
