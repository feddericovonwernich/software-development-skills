"""Read-only inspection commands, checked to leave the checkout untouched."""
import json
from pathlib import Path
import tempfile
import unittest

from support import factory_process
from support.cli import FACTORY


class InspectionFixture(unittest.TestCase):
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
