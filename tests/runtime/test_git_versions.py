"""Every version of a file that this repository's history holds (ADR-046)."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.core import Failure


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
        # A closed pull's branch may have vanished. Fetch its pinned commit only while missing.
        commit = runtime.revision(root, 'HEAD')
        refuses(self, 'git_error', runtime.blob, root, commit)
        missing_root = root / 'absent'
        for action, ref in ((runtime.blob, commit), (runtime.revision, commit), (runtime.fetch_branch, 'main')):
            refuses(self, 'command_failed', action, missing_root, ref)
        git('update-ref', 'refs/pull/7/head', commit)
        clone = root / 'empty'
        git('init', '-q', clone)
        git('remote', 'add', 'origin', clone)
        refuses(self, 'publication_remote', runtime.remote_default, root)
        git('-C', clone, 'remote', 'add', 'origin', root)
        runtime.fetch_pull(clone, 7, commit)
        self.assertEqual(runtime.revision(clone, 'FETCH_HEAD'), commit)
        # A newer pull head does not establish that the reviewed revision is present.
        with self.assertRaises(Failure) as missing:
            runtime.fetch_pull(clone, 7, 'a' * len(commit))
        self.assertEqual(missing.exception.code, 'git_error')
        git('update-ref', '-d', 'refs/pull/7/head')
        runtime.fetch_pull(clone, 7, commit)
        self.assertEqual(runtime.revision(clone, commit), commit)
        refuses(self, 'publication_remote', runtime.origin, clone)
        git('-C', clone, 'remote', 'set-url', 'origin', 'https://example.invalid/team/name.git')
        self.assertEqual(runtime.origin(clone), ('example.invalid', 'team/name'))
        git('-C', clone, 'remote', 'set-url', '--push', 'origin', 'git@example.invalid:team/other.git')
        refuses(self, 'publication_remote', runtime.origin, clone)

        where = dict(host='example.invalid', name='team/name')
        page = subprocess.CompletedProcess([], 0, stdout='[{}' + ',{}' * 99 + ']')
        with patch.object(subprocess, 'run', return_value=page):
            refuses(self, 'github_incomplete', runtime.pulls_of, clone, where, 'side')
            page.stdout = '{"viewerDefaultMergeMethod":"unknown"}'
            refuses(self, 'invalid_github_response', runtime.default_merge_method, clone, where)


if __name__ == '__main__':
    unittest.main()
