"""Where a project's development log goes (ADR-047)."""
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
import unittest

from support.cli import PROJECT, project
from factorylib.cli.project import log
from factorylib.core import Failure


class DevelopmentLogTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='factory log ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'project'
        self.root.mkdir()
        self.git('init', '-q')
        self.note = project(self.root) / 'project.md'

    def git(self, *args, cwd=None):
        subprocess.run(['git', *args], cwd=cwd or self.root, check=True)

    def track(self, *names, root=None):
        root = root or self.root
        for name in names:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text('# Log\n')
            self.git('add', '-f', name, cwd=root)

    def declare(self, value):
        self.note.write_text(PROJECT.replace('name: Demo', f'name: Demo\ndevelopmentLog: {value}'))

    def answer(self, checkout=None):
        return log(SimpleNamespace(root=self.root, slug='demo', checkout=checkout))

    def test_the_declared_place_wins_and_a_single_log_is_found(self):
        undecided = self.answer()
        self.assertEqual(undecided['data'], dict(path=None, source='undecided', found=[]))
        self.assertTrue(undecided['judgment_required'])
        self.track('docs/DEVELOPMENT-LOG.md', '.hidden/DEVELOPMENT-LOG.md')
        self.assertEqual(self.answer()['data'], dict(path='docs/DEVELOPMENT-LOG.md', source='existing'))
        self.track('DEVELOPMENT-LOG.md')
        self.assertEqual(self.answer()['data']['source'], 'undecided')
        self.declare('docs/history/LOG.md')
        self.assertEqual(self.answer()['data'], dict(path='docs/history/LOG.md', source='declared'))

    def test_a_place_that_is_not_the_projects_is_refused(self):
        for value in ('/etc/LOG.md', '../LOG.md', 'docs/../LOG.md', '.software-factory/LOG.md', 'docs/LOG.txt', 'docs//LOG.md', '', '7'):
            with self.subTest(value=value):
                self.declare(value)
                with self.assertRaises(Failure) as caught:
                    self.answer()
                self.assertEqual(caught.exception.code, 'invalid_project')
        (self.root / 'docs').write_text('')
        (self.root / 'LOG.md').mkdir()
        for value in ('docs/LOG.md', 'LOG.md'):
            self.declare(value)
            with self.assertRaisesRegex(Failure, 'cannot be a file there'):
                self.answer()
        (self.root / 'docs').unlink()
        (self.root / 'docs').symlink_to(self.root.parent)
        self.declare('docs/LOG.md')
        with self.assertRaises(Failure) as caught:
            self.answer()
        self.assertEqual(caught.exception.code, 'unsafe_path')

    def test_the_checkout_where_the_change_is_made_decides(self):
        self.track('DEVELOPMENT-LOG.md')
        other = self.root.parent / 'implementation'
        other.mkdir()
        self.git('init', '-q', cwd=other)
        self.track('docs/DEVELOPMENT-LOG.md', root=other)
        self.assertEqual(self.answer(other)['data']['path'], 'docs/DEVELOPMENT-LOG.md')
        with self.assertRaises(Failure) as caught:
            self.answer(other / 'docs')
        self.assertEqual(caught.exception.code, 'invalid_checkout')


if __name__ == '__main__':
    unittest.main()
