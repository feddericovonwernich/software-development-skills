"""A note body with patch text is refused when a transition records it (#183, ADR-039), asked with plain values."""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.core import Failure

FENCE = '```'


class PatchTextTest(unittest.TestCase):
    def test_diff_markers_at_the_margin(self):
        for body in ('+- Blocker: pasted\n+\n', '+* item\n', '+## Notes\n', '@@ -1,4 +1,5 @@ Notes\n',
                     '--- a/ticket.md\n', '+++ b/ticket.md\n', 'diff --git a/x b/x\n', '+-\tBlocker: a tab\n',
                     '+- 2 days of slack\n',  # Plus-minus written as +- reads as a marker too.
                     # Fenced at the margin too: a line-based reading cannot tell every fence from text that only
                     # looks like one, as in an HTML comment, and a misread one would hide the incident's lines.
                     FENCE + 'diff\n+- quoted at the margin\n' + FENCE + '\n',
                     '<!--\n' + FENCE + '\n-->\n\n## Notes\n+- Blocker: Missing baseline\n+\n\n' + FENCE + '\nexample\n' + FENCE + '\n'):
            with self.subTest(body=body):
                self.assertIn('patch text', planning.patch_text(body))

    def test_markdown_and_indented_diffs_are_left_alone(self):
        for body in ('+1 from review\n', '+text\n', '+-5% tolerance\n', '- item\n- \n-\n', '---\n', '* item\n',
                     'Notes:\n+\n', '+ First item\n+\n+ Third item\n+   \n',  # A lone + is an empty list item.
                     '- Diff:\n\n  ' + FENCE + 'diff\n  diff --git a/x b/x\n  @@ -1 +1 @@\n  +- quoted\n  +\n  ' + FENCE + '\n',
                     '    +- indented code\n', '> +- quoted in a block quote\n'):
            with self.subTest(body=body):
                self.assertIsNone(planning.patch_text(body))

    def test_the_refusal_names_the_markers_that_decided_it_first(self):
        problem = planning.patch_text('+- one\n+\n+- two\n+- three\n+- four\n')
        self.assertIn("'+- one'; '+- two'; '+- three'; ...", problem)
        self.assertNotIn('four', problem)
        self.assertNotIn('...', planning.patch_text('+- one\n+- two\n+- three\n'))
        problem = planning.patch_text('+ First\n+\n+\n+\n+ Last\n\n## Notes\n+- Blocker: Missing baseline\n')
        self.assertIn("('+- Blocker: Missing baseline'; '+'; '+'; ...)", problem)
        self.assertIn('quote a diff indented', problem)

    def test_blocking_or_finishing_refuses_patch_text_and_starting_reads_it_as_recorded(self):
        body = '## Notes\n- Waiting for sandbox access\n'
        patched = body.replace('- W', '+- W')
        for old, to in (('In Progress', 'Blocked'), ('In Progress', 'Done')):
            with self.subTest(old=old, to=to):
                planning.admit_transition(old, to, 'Waiting for sandbox access', body)
                with self.assertRaises(Failure) as caught:
                    planning.admit_transition(old, to, 'Waiting for sandbox access', patched)
                self.assertEqual(caught.exception.code, 'patch_text')
        for old in ('Ready', 'Blocked'):  # A handoff may bind these bytes; resuming must not refuse them.
            with self.subTest(old=old, to='In Progress'):
                planning.admit_transition(old, 'In Progress', 'Resume delivery', patched)

    def test_readiness_asks_a_person_and_refuses_nothing(self):
        self.assertEqual(planning.ticket_content_judgments('## Notes\n- fine\n'), ())
        judgment, = planning.ticket_content_judgments('## Notes\n+- pasted\n')
        self.assertIn("'+- pasted'", judgment)
        self.assertIn('Blocking or finishing the ticket is refused', judgment)


if __name__ == '__main__':
    unittest.main()
