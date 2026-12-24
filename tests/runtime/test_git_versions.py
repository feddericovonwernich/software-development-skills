"""Every version of a file that this repository's history holds (ADR-046)."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime


class VersionsTest(unittest.TestCase):
    def test_each_text_once_from_every_branch(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()

        def git(*args):
            subprocess.run(['git', '-C', root, '-c', 'user.name=T', '-c', 'user.email=t@example.invalid', *args], check=True, capture_output=True)
        git('init', '-q', '-b', 'main')
        note = root / 'note.md'
        for text in (b'one', b'two', b'one'):
            note.write_bytes(text)
            git('add', '-A')
            git('commit', '-qm', 'Change')
        git('checkout', '-qb', 'side')
        note.write_bytes(b'three')
        git('commit', '-qam', 'Aside')
        git('checkout', '-q', 'main')
        git('rm', '-q', 'note.md')
        git('commit', '-qm', 'Drop')
        self.assertEqual(sorted(runtime.versions(root, 'note.md')), [b'one', b'three', b'two'])
        git('merge', '-q', '--no-edit', '-s', 'ours', 'side')  # The text of that branch lost, and its branch is gone.
        git('branch', '-D', 'side')
        self.assertEqual(sorted(runtime.versions(root, 'note.md')), [b'one', b'three', b'two'])
        self.assertEqual(runtime.versions(root, 'other.md'), [])


if __name__ == '__main__':
    unittest.main()
