#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from guards.rules.tests import process_policy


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


@process_policy.real_processes('entry-point')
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

            def command(*args, cwd=root):
                result = subprocess.run(
                    args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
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

            cli = installed / 'factory'
            command(cli, 'project', 'init', 'garden', '--key', 'GDN',
                    '--name', 'Garden Planner', '--workspace', target, cwd=target)
            self.assertTrue((target / 'garden').is_dir())
            created = project.parent / 'garden/project.md'
            command('git', 'init', '-q', cwd=target)
            (target / '.gitignore').write_text('.sdlc/orchestrations/\n')
            pin = json.loads(command(cli, 'run', 'init', 'garden-run', 'GDN-T-001', cwd=target))['data']
            self.assertIn('## Checkpoint', Path(pin['ticket_run']).read_text())
            edited = created.read_bytes() + b'\n## Application Lifecycle\n\nPilot with local growers.\n'
            created.write_bytes(edited)

            # Simulate a previous updater that did not yet ship runtime guides.
            manifest = installed.parent / '.install-manifest.json'
            previous = json.loads(manifest.read_text())
            for guide in (installed.parent / 'docs').iterdir():
                del previous['files'][guide.relative_to(target).as_posix()]
                guide.unlink()
            (installed.parent / 'docs').rmdir()
            manifest.write_text(json.dumps(previous))
            self.assertTrue(command(installed / 'install-software-factory', 'build-id').startswith('sha256:'))

            # Change the executable in a disposable source so update cannot be a no-op.
            source = root / 'updated source'
            for asset in ('bin', 'deploy', 'docs', 'extensions', 'skills', 'obsidian-vault'):
                shutil.copytree(REPO / asset, source / asset,
                                ignore=shutil.ignore_patterns('node_modules', '__pycache__'))
            updated = source / 'bin/factory'
            with updated.open('ab') as script:
                script.write(b'\n# Updated local release\n')
            command(installed / 'install-software-factory', 'update', '--source', source)
            self.assertEqual((installed / 'factory').read_bytes(), updated.read_bytes())
            check_installation()
            for guide in ('factory-closure.md', 'factory-records.md'):
                self.assertEqual((installed.parent / 'docs' / guide).read_bytes(),
                                 (source / 'docs' / guide).read_bytes())
            self.assertEqual(created.read_bytes(), edited)
            garden = json.loads(command(cli, 'project', 'inspect', 'garden', cwd=target))['data']
            self.assertEqual(garden['projectKey'], 'GDN')
            self.assertEqual(garden['lifecycle'], 'Pilot with local growers.')


if __name__ == '__main__':
    unittest.main()
