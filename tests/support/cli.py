"""The factory CLI under test and a minimal project."""
from pathlib import Path

from support import ROOT


FACTORY = ROOT / 'bin/factory'


PROJECT = '''---
name: Demo
projectKey: DEM
ticketTypes:
  E: {name: Epic, level: epic}
  T: {name: Task, level: ticket}
  PI: {name: Process Improvement, level: ticket}
nextTicketNumbers:
  E: 1
  T: 1
  PI: 1
nextIntakeNumber: 1
---
# Demo
'''


def project(root: Path, slug='demo') -> Path:
    folder = root / 'obsidian-vault/tickets-system' / slug
    (folder / 'epics').mkdir(parents=True)
    (folder / 'tickets').mkdir()
    (folder / 'project.md').write_text(PROJECT)
    return folder
