"""Fixtures install the files being changed, not the last commit."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from support import worktree


class WorktreeRevisionTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'test')
        self.git('config', 'user.email', 'test@localhost.invalid')
        (self.root / '.gitignore').write_text('ignored.txt\n')
        (self.root / 'tracked.txt').write_text('committed\n')
        (self.root / 'staged.txt').write_text('committed\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.head = self.git('rev-parse', 'HEAD')

    def git(self, *args):
        return subprocess.run(['git', '-C', self.root, *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def show(self, revision, path):
        return subprocess.run(['git', '-C', self.root, 'show', f'{revision}:{path}'], capture_output=True,
                              text=True)

    def test_clean_tree_is_head(self):
        self.assertEqual(worktree.revision.__wrapped__(self.root), self.head)

    def test_snapshot_holds_the_working_tree_and_leaves_the_repository_alone(self):
        (self.root / 'tracked.txt').write_text('modified\n')
        (self.root / 'staged.txt').write_text('staged\n')
        self.git('add', 'staged.txt')
        (self.root / 'untracked.txt').write_text('new\n')
        (self.root / 'ignored.txt').write_text('ignored\n')
        before = (self.git('status', '--porcelain'), self.git('diff', '--cached'), self.git('show-ref'))

        revision = worktree.revision.__wrapped__(self.root)

        self.assertNotEqual(revision, self.head)
        self.assertEqual(self.git('rev-parse', f'{revision}^'), self.head)
        self.assertEqual(self.show(revision, 'tracked.txt').stdout, 'modified\n')
        self.assertEqual(self.show(revision, 'staged.txt').stdout, 'staged\n')
        self.assertEqual(self.show(revision, 'untracked.txt').stdout, 'new\n')
        self.assertNotEqual(self.show(revision, 'ignored.txt').returncode, 0)
        self.assertEqual((self.git('status', '--porcelain'), self.git('diff', '--cached'), self.git('show-ref')),
                         before)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertEqual(worktree.revision.__wrapped__(self.root), revision)


if __name__ == '__main__':
    unittest.main()
