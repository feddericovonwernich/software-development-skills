"""A note body with patch text is refused when a transition records it (#183, ADR-039), asked with plain values."""
import sys
import time
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.core import Failure

FENCE = '```'


class PatchTextTest(unittest.TestCase):
    def test_diff_markers_markdown_does_not_write(self):
        for body in ('+- Blocker: pasted\n+\n', '+* item\n', '+## Notes\n', '@@ -1,4 +1,5 @@ Notes\n',
                     '--- a/ticket.md\n', '+++ b/ticket.md\n', 'diff --git a/x b/x\n',
                     '+- 2 days of slack\n',  # Plus-minus written as +- reads as a marker too (ADR-039).
                     FENCE + '\ncode\n' + FENCE + '\n+- after the fence\n',
                     FENCE + 'example `inline`\n+- Blocker: no fence opens here\n+\n' + FENCE + '\n',
                     '````\n+- fenced\n' + FENCE + '\nstill fenced\n````\n+- after the longer fence\n',
                     '+-\tBlocker: a tab after the marker\n',
                     # The fence a list item holds closes where it does, so what follows is still read.
                     '- ' + FENCE + 'diff\n  - old\n  + new\n  ' + FENCE + '\n\n## Notes\n+- Blocker: Missing baseline\n+\n',
                     '- Example:\n  - ' + FENCE + 'diff\n    - old\n    + new\n    ' + FENCE + '\n\n## Notes\n+- Blocker: x\n+\n',
                     # A list item or block quote that ends ends its fence, closed or not (CommonMark).
                     '- ' + FENCE + 'diff\n  - old\n\n## Notes\n+- Blocker: Missing baseline\n+\n',
                     '- ' + FENCE + 'diff\n+- Blocker: x\n+\n',
                     '> ' + FENCE + '\n> code\n\n+- Blocker: x\n',
                     '> ' + FENCE + 'diff\n> + example\n\n## Notes\n+- Blocker: Missing baseline\n+\n',
                     '- Example:\n\n  ' + FENCE + 'diff\n  +- x\n\n## Notes\n+- Blocker: y\n',
                     'Example:\n\n    ' + FENCE + '\n+- Blocker: indented code opens no fence\n',
                     FENCE + 'markdown\n> ' + FENCE + '\n+- quoted\n' + FENCE + '\n+- after the outer fence\n',
                     # A fence at the margin that never closes hides nothing (ADR-039).
                     FENCE + '\n+- an unclosed fence hides nothing\n',
                     '   ' + FENCE + '\ntext\n' + FENCE + '\n+- Blocker: after a closed indented fence\n',
                     # A fence a list item holds, by its indent, ends with the item; also an empty or lazy one.
                     '- item\n\n   ' + FENCE + '\n+- Blocker: x\n' + FENCE + '\n',
                     '+\n   ' + FENCE + '\n+- Blocker: x\n' + FENCE + '\n',
                     '- item\ntext\n\n  ' + FENCE + 'diff\n+- Blocker: x\n' + FENCE + '\n'):
            with self.subTest(body=body):
                self.assertIn('patch text', planning.patch_text(body))

    def test_markdown_and_quoted_diffs_are_left_alone(self):
        for body in ('+1 from review\n', '+text\n', '+-5% tolerance\n', '- item\n- \n-\n', '---\n', '* item\n',
                     'Notes:\n+\n', '+ First item\n+\n+ Third item\n+   \n',  # A lone + is an empty list item.
                     FENCE + 'diff\n+- quoted\n+\n@@ -1 +1 @@\n' + FENCE + '\nafter\n', '~~~\n+\n~~~\n',
                     '~~~ a`b\n+- a tilde fence may name backticks\n~~~\n',
                     '- ' + FENCE + 'diff\n  +- quoted in a list item\n  +\n  ' + FENCE + '\n',
                     '> ' + FENCE + 'diff\n> +- quoted in a block quote\n> ' + FENCE + '\n',
                     # Inside a fence, a fence line in another container is content: a diff of Markdown.
                     FENCE + 'diff\n- ' + FENCE + '\n+- added item\n+\n' + FENCE + '\n',
                     FENCE + 'diff\n+ ' + FENCE + '\n+- added item\n' + FENCE + '\n',
                     FENCE + 'markdown\n> ' + FENCE + '\n+- Blocker: quoted example\n+\n' + FENCE + '\n' + FENCE + '\n',
                     '````\n+- fenced\n' + FENCE + '\n+- a shorter fence closes nothing\n````\n',
                     '  ' + FENCE + 'diff\n+- quoted in a fence indented at the margin\n  ' + FENCE + '\n',
                     '- item\n\n  ' + FENCE + 'diff\n  +- quoted in a list item\n  ' + FENCE + '\n'):
            with self.subTest(body=body):
                self.assertIsNone(planning.patch_text(body))

    def test_long_container_prefixes_read_in_linear_time(self):
        started = time.perf_counter()
        self.assertIsNone(planning.patch_text(('-  ' * 20000 + 'text\n') * 3 + '> ' * 20000 + 'text\n'))
        self.assertLess(time.perf_counter() - started, 2)

    def test_the_refusal_names_the_markers_that_decided_it_first(self):
        problem = planning.patch_text('+- one\n+\n+- two\n+- three\n+- four\n')
        self.assertIn("'+- one'; '+- two'; '+- three'; ...", problem)
        self.assertNotIn('four', problem)
        problem = planning.patch_text('+ First\n+\n+\n+\n+ Last\n\n## Notes\n+- Blocker: Missing baseline\n')
        self.assertIn("('+- Blocker: Missing baseline'; '+'; '+'; ...)", problem)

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
