"""git inspect and preflight report the checkout without changing it."""
import subprocess

from support.inspection import InspectionFixture


class GitInspectionTest(InspectionFixture):
    def test_git_inspection_and_preflight_preserve_dirty_checkout_and_index(self):
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root, text=True).strip()

        git('init', '-q', '-b', 'demo', '--template=')
        tracked = self.root / 'tracked.txt'
        tracked.write_text('initial\n')
        git('add', tracked.name)
        git('-c', 'user.name=Demo', '-c', 'user.email=demo@example.org',
            '-c', 'core.hooksPath=/dev/null', 'commit', '--no-gpg-sign', '-qm', 'Initial')
        head = git('rev-parse', 'HEAD')
        tracked.write_text('edited\n')
        (self.root / 'staged.txt').write_text('ready\n')
        git('add', 'staged.txt')
        (self.root / 'local notes.txt').write_text('private\n')

        for args in [('inspect',), ('preflight', 'DEM-T-001', '--base', 'HEAD')]:
            with self.subTest(args=args):
                report = self.inspect('git', *args)
                data = report['data']
                self.assertEqual(data['head'], head)
                self.assertEqual(data['branch'], 'demo')
                self.assertEqual(data['staged'], ['staged.txt'])
                self.assertEqual(data['unstaged'], ['tracked.txt'])
                self.assertEqual(data['untracked'], ['local notes.txt'])
                if args[0] == 'preflight':
                    self.assertEqual(data['base'], head)
                    self.assertTrue(data['base_is_ancestor'])
                    self.assertTrue(report['judgment_required'])
        invalid = self.inspect('git', 'preflight', 'DEM-T-001', '--base=--help', status=1)
        self.assertEqual(invalid['violations'][0]['code'], 'invalid_revision')
        git('switch', '--detach', '-q')
        report = self.inspect('git', 'preflight', 'DEM-T-001', status=1)
        self.assertIsNone(report['data']['branch'])
        self.assertEqual([v['code'] for v in report['violations']], ['detached_head'])
