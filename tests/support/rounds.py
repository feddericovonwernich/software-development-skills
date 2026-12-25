"""A run with a pinned ticket, and CLI calls that check their exit status and violation."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

from support import factory_process
from support.cli import FACTORY

REVIEW_ROLES = ('contextual-a', 'fresh-b', 'independent')


def default_prerequisite(round_file, role):
    """The fixtures' prerequisite: producers share ac1; each review lane has its own (ADR-035)."""
    if role not in REVIEW_ROLES:
        return 'ac1'
    fields = yaml.safe_load(Path(round_file).read_text().split('---\n', 2)[1])
    return f"ac1-{fields['gate']}-{fields['scope']}-{role}"


class RoundFixture(unittest.TestCase):
    def factory(self, *args, status=0, violation=None, says=''):
        if args[:2] == ('dispatch', 'prepare') and '--prerequisite' not in args:
            args += ('--prerequisite', default_prerequisite(args[2], args[3]))
        result = factory_process.run([FACTORY, '--root', self.root, *args], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0, report)
        self.assertEqual(bool(report['violations']), status != 0, report)
        if violation:
            self.assertEqual(report['violations'][0]['code'], violation, report)
            self.assertIn(says, report['violations'][0]['message'])
        return report['data']

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory round ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        (self.root / '.gitignore').write_text('.sdlc/orchestrations/\n')
        self.delivery = self.root / '.sdlc/orchestrations/run-1'
        self.record = self.delivery / 'layout.json'
        gate = getattr(self, 'initial_gate', 'code')
        self.round = self.delivery / gate / 'round-01/round.md'
        self.factory('run', 'init', 'run-1', 'DEM-T-001')
        self.factory('round', 'create', self.record, gate, '1', '--mode', 'light' if gate == 'final' else 'full',
                     '--decision', 'Does the change satisfy AC1?', '--binding', 'a' * 64)
