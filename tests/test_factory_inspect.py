import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from support import factory_process
from support.cli import FACTORY, project


class FactoryInspectionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory inspection ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / 'checkout'
        self.root.mkdir()

    def snapshot(self):
        return {p: (p.lstat().st_ctime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.base.rglob('*')}

    def inspect(self, *args, status=0):
        before = self.snapshot()
        result = factory_process.run(
            [FACTORY, '--root', self.root, *args], cwd=self.base,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0)
        self.assertEqual(bool(report['violations']), status != 0)
        return report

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

        for args in [('inspect',), ('preflight', 'DEM-T-001')]:
            with self.subTest(args=args):
                report = self.inspect('git', *args)
                data = report['data']
                self.assertEqual(data['head'], head)
                self.assertEqual(data['branch'], 'demo')
                self.assertEqual(data['staged'], ['staged.txt'])
                self.assertEqual(data['unstaged'], ['tracked.txt'])
                self.assertEqual(data['untracked'], ['local notes.txt'])
                if args[0] == 'preflight':
                    self.assertTrue(report['judgment_required'])

    def test_verify_retained_original(self):
        run = self.root / 'run'
        run.mkdir()
        path = run / 'result.bin'
        content = b'original\x00\xff'
        digest = hashlib.sha256(content).hexdigest()
        args = ('evidence', 'verify', run, path, digest)
        self.inspect(*args, status=1)
        path.write_bytes(content)
        data = self.inspect(*args)['data']
        self.assertEqual(data['path'], str(path))
        self.assertEqual(data['sha256'], digest)
        path.write_bytes(b'tampered')
        self.inspect(*args, status=1)
        path.unlink()
        other = run / 'copy.bin'
        other.write_bytes(content)
        path.symlink_to(other)
        self.inspect(*args, status=1)
        outside = self.root / 'outside.bin'
        outside.write_bytes(content)
        self.inspect('evidence', 'verify', run, outside, digest, status=1)

    def test_architecture_templates_validate_service_references_and_headings(self):
        templates = FACTORY.parents[1] / 'skills/software-development/project-architecture-design/references/templates'
        docs = self.root / 'obsidian-vault/docs/demo'
        docs.mkdir(parents=True)
        service = self.base / 'service'
        service.mkdir()
        (service / 'api.py').write_text('def serve(): return 42')
        args = ('docs', 'validate', 'demo', '--implementation-root', f'api={service}')
        for name, heading in [('adr', 'Decision'), ('interface-contract', 'Provider'), ('flow-doc', 'Trigger'),
                              ('module-readme', 'Interfaces'), ('project-architecture-overview', 'System Context')]:
            path = docs / (name + '.md')
            text = (templates / (name + '.template.md')).read_text()
            text = re.sub(r'\[\[docs/<project>/[^\]]+\]\]', '[[docs/demo/adr]]', text)
            text = re.sub(r'<path/to/[^>]+>', 'api:api.py', text)
            path.write_text(text.replace('## ' + heading + '\n', ''))
            self.assertIn('Missing ' + heading, json.dumps(self.inspect(*args, status=1)))
            path.write_text(text)
        self.inspect(*args)
        self.inspect('docs', 'validate', 'demo', status=1)
        (service / 'api.py').unlink()
        self.inspect(*args, status=1)

    def test_docs_missing_then_broken_and_repaired_wikilink(self):
        project(self.root)
        args = ('docs', 'validate', 'demo')
        self.inspect(*args, status=1)
        docs = self.root / 'obsidian-vault/docs/demo'
        docs.mkdir(parents=True)
        (docs / 'README.md').write_text('# Demo\n\n[[docs/demo/storage]]\n')
        broken = self.inspect(*args, status=1)
        self.assertIn('storage', json.dumps(broken['violations']))
        (docs / 'storage.md').write_text('# Storage\n\nDemo stores orders in SQLite.\n')
        self.assertTrue(self.inspect(*args)['judgment_required'])
