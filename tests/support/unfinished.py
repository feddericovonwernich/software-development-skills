"""A project's checkout with the marks that unfinished work leaves, made with Git alone (ADR-047)."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

RUNS = '.sdlc/orchestrations'
NOTE = '---\nentity: ticket\nstatus: {status}\n---\nTicket ID: {ticket}\n'


def git(root, *args, **options):
    environment = {**os.environ, 'GIT_AUTHOR_NAME': 'Test', 'GIT_AUTHOR_EMAIL': 'test@example.invalid', 'GIT_COMMITTER_NAME': 'Test',
                   'GIT_COMMITTER_EMAIL': 'test@example.invalid'}
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True, env=environment, **options).stdout.strip()


class Project:
    def __init__(self, root, **files):
        self.root = Path(root)
        self.root.mkdir(parents=True)
        git(self.root, 'init', '-q', '-b', 'main')
        self.write('.gitignore', '/.sdlc/\n')
        self.note('DEM-T-001', 'Ready')
        for name, content in files.items():
            self.write(name, content)
        self.commit('Start')

    def write(self, name, content, root=None):
        path = Path(root or self.root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def note(self, ticket, status, root=None):
        return self.write(f'obsidian-vault/tickets-system/demo/tickets/{ticket}-work.md', NOTE.format(ticket=ticket, status=status), root)

    def commit(self, message, root=None):
        git(root or self.root, 'add', '-A')
        git(root or self.root, 'commit', '-qm', message)
        return git(root or self.root, 'rev-parse', 'HEAD')

    def worktree(self, name, branch):
        path = self.root.parent / name
        git(self.root, 'worktree', 'add', '-q', '-b', branch, path)
        return path

    def delivery(self, root, run='old', ticket='DEM-T-001'):
        """A pinned delivery of a ticket in a checkout, as every layout since round-first-v1 leaves it."""
        self.write(f'{RUNS}/{run}/layout.json', json.dumps(dict(ticket=ticket, run=run)), root)

    def event(self, ledger, ticket, number=0, **fields):
        """An event of a private ledger, named by its digest."""
        raw = json.dumps(fields).encode()
        folder = self.root / '.git/software-factory/v1' / ledger / ticket
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f'{number:06}-{hashlib.sha256(raw).hexdigest()}.json'
        path.write_bytes(raw)
        return path
