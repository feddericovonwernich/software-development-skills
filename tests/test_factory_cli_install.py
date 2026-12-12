#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
PROJECT = b'''---
name: Orchard Planner
projectKey: ORC
ticketTypes:
  E:
    name: Epic
    level: epic
  T:
    name: Task
    level: ticket
  PI:
    name: Process Improvement
    level: ticket
nextTicketNumbers:
  E: 1
  T: 1
  PI: 1
nextIntakeNumber: 1
---

Owner's planning notes.
'''


class FactoryCliInstallTest(unittest.TestCase):
    def test_installed_and_updated_cli_match_source_and_preserve_project(self):
        with tempfile.TemporaryDirectory(prefix='factory test ') as directory:
            root = Path(directory)
            target = root / 'project with spaces'
            project = target / 'obsidian-vault/tickets-system/orchard'
            (project / 'epics').mkdir(parents=True)
            (project / 'tickets').mkdir()
            metadata = project / 'project.md'
            metadata.write_bytes(PROJECT)
            notes = target / 'notes.md'
            notes.write_bytes(b'Local notes\n')

            def command(*args):
                result = subprocess.run(
                    args, cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                    text=True, timeout=30,
                    env={**os.environ, 'HOME': directory, 'PYTHONPATH': ''},
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stdout

            inspect = ('--root', target, 'project', 'inspect', 'orchard')
            expected = json.loads(command(REPO / 'bin/factory', *inspect))
            self.assertIs(expected['ok'], True)
            self.assertEqual(expected['violations'], [])
            installed = target / '.software-factory/bin'

            def check_installation():
                cli = installed / 'factory'
                self.assertIn('project', command(cli, '--help'))
                self.assertEqual(json.loads(command(cli, *inspect)), expected)
                self.assertEqual(metadata.read_bytes(), PROJECT)
                self.assertEqual(notes.read_bytes(), b'Local notes\n')

            command(REPO / 'bin/install-software-factory', 'install', target, '--source', REPO)
            check_installation()

            # Change the executable in a disposable source so update cannot be a no-op.
            source = root / 'updated source'
            for asset in ('bin', 'deploy', 'extensions', 'skills', 'obsidian-vault'):
                shutil.copytree(REPO / asset, source / asset,
                                ignore=shutil.ignore_patterns('node_modules', '__pycache__'))
            updated = source / 'bin/factory'
            with updated.open('ab') as script:
                script.write(b'\n# Updated local release\n')
            command(installed / 'install-software-factory', 'update', '--source', source)
            self.assertEqual((installed / 'factory').read_bytes(), updated.read_bytes())
            check_installation()


if __name__ == '__main__':
    unittest.main()
