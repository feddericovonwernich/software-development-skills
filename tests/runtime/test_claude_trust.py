"""Trusting a repository in Claude Code's own configuration, which Claude Code and other lanes write too (ADR-042)."""
from argparse import Namespace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from support import ROOT
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import runtime as commands
from factorylib.core import Failure
from factorylib.runtime import _claude


class ClaudeTrustTest(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(folder)))
        self.config, self.lock = folder / '.claude.json', folder / '.claude.json.lock'

    def trusted(self):
        return sorted(json.loads(self.config.read_text())['projects'])

    def test_it_waits_for_whoever_holds_the_lock_and_keeps_what_they_write(self):
        self.lock.mkdir()

        def other(_seconds):
            self.config.write_text(json.dumps({'theme': 'dark', 'projects': {'/b': {'hasTrustDialogAccepted': True}}}))
            self.lock.rmdir()

        with patch.object(_claude.time, 'sleep', side_effect=other) as waited:
            _claude.trust(Path('/a'))
        self.assertEqual((waited.call_count, self.trusted()), (1, ['/a', '/b']))
        self.assertEqual(json.loads(self.config.read_text())['theme'], 'dark')
        self.assertFalse(self.lock.exists())

    def test_it_holds_the_lock_while_it_writes(self):
        replace = os.replace

        def replaced(*paths):
            self.assertTrue(self.lock.is_dir())
            replace(*paths)

        with patch.object(_claude.os, 'replace', side_effect=replaced):
            _claude.trust(Path('/a'))
        self.assertEqual(self.trusted(), ['/a'])

    def test_the_command_refuses_outside_a_container(self):
        with patch.object(runtime, 'IDENTITY', self.config), self.assertRaisesRegex(Failure, 'trust the project yourself'):
            commands.claude_trust(Namespace(root=ROOT))
        self.assertFalse(self.config.exists())

    def test_a_lock_that_nobody_releases_is_named_and_stays(self):
        self.lock.mkdir()
        os.utime(self.lock, (0, 0))
        with patch.object(_claude.time, 'sleep'), patch.object(_claude.time, 'monotonic', side_effect=(0, 1, 31)), \
                self.assertRaisesRegex(Failure, 'claude.json.lock has been held'):
            _claude.trust(Path('/a'))
        self.assertTrue(self.lock.is_dir())
        self.assertFalse(self.config.exists())

    def test_a_write_that_fails_leaves_nothing_behind(self):
        with patch.object(_claude.os, 'replace', side_effect=OSError), self.assertRaises(OSError):
            _claude.trust(Path('/a'))
        self.assertEqual(list(self.config.parent.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
