"""What the factory writes for one lane of a checked round, without a run (ADR-051)."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib.cli._lane_inputs import _changes


class ChangesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def version(self, *files):
        """A bound version whose files the evidence directory keeps under their digests, as (name, text)."""
        artifact = []
        for name, text in files:
            digest = hashlib.sha256(text.encode()).hexdigest()
            path = self.root / digest / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
            artifact.append(dict(path=f'{digest}/{name}', sha256=digest))
        return dict(artifact=artifact)

    def test_two_files_with_one_name_are_both_compared(self):
        """The name was the key, so the last of them hid the others: a change was missing from changes.diff."""
        before = self.version(('conftest.py', 'a = 1\n'), ('conftest.py', 'b = 1\n'), ('test_x.py', 'x = 1\n'))
        after = self.version(('conftest.py', 'a = 2\n'), ('conftest.py', 'b = 1\n'), ('test_x.py', 'x = 1\n'))
        text = _changes(self.root, before, after)
        self.assertEqual([line for line in text.splitlines() if line[0] in '+-'],
                         ['--- before/conftest.py', '+++ after/conftest.py', '-a = 1', '+a = 2'])
        # The unchanged one keeps its name wherever it stands in the list.
        text = _changes(self.root, before, dict(artifact=after['artifact'][::-1]))
        self.assertNotIn('b = 1', text)
        text = _changes(self.root, before, self.version(('conftest.py', 'b = 1\n')))
        self.assertIn('-a = 1', text)
        self.assertNotIn('-b = 1', text)

    def test_nothing_changed(self):
        version = self.version(('test_x.py', 'x = 1\n'))
        self.assertEqual(_changes(self.root, version, version), 'Nothing changed in the files under review.\n')


if __name__ == '__main__':
    unittest.main()
