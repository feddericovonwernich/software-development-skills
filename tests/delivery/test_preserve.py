import hashlib
import sys
import unittest
from unittest.mock import patch

from support import question
from support import rounds
from support import run_layout as layout

with patch.object(sys, 'path', [str(layout.HELPER.parent), *sys.path]):
    from factorylib.cli._preserve import inspect_source, preserve, verify
    from factorylib.core import Failure


class PreserveTest(unittest.TestCase):
    git = layout.RunLayoutFixture.git
    cli = rounds.RoundFixture.factory

    def setUp(self):
        layout.RunLayoutFixture.setUp(self)
        self.delivery = self.root
        self.root = self.worktree
        self.delivery.mkdir(parents=True)
        self.brief = self.delivery / 'ticket-run.md'
        self.old = self.base / 'lost planning'
        factory = self.old / self.factory.relative_to(self.planning)
        self.record = factory.parent / layout.TICKET / 'delivery.json'
        self.brief.write_text(f'# Ticket Run\n\nRun: {layout.RUN}; Ticket: {layout.TICKET}; layout: round-first-v1.\n'
                              f'Delivery root: {self.delivery}\nLocator: {self.record}\nFactory: {factory}\n')
        self.dest = self.planning / '.git/archive'

    def inspect(self):
        return inspect_source(self.planning, self.worktree, layout.RUN, layout.TICKET)

    def test_generated_brief_requires_missing_planning_and_consistent_identity(self):
        self.brief.unlink()
        (self.factory.parent / layout.TICKET).mkdir()
        question.QuestionFixture.dispatch(self, 1)
        self.cli('run', 'init', layout.RUN, layout.TICKET, '--factory-run', self.factory, '--owner', 'worker-1')
        with self.assertRaises(Failure):
            self.inspect()
        original = self.brief.read_text().replace(str(self.planning), str(self.old))
        self.brief.write_text(original)
        with self.assertRaises(Failure):
            self.inspect()
        (self.delivery / 'factory-record').write_text(f'{self.record}\n')
        self.assertEqual(self.inspect()['record'], str(self.record))
        self.brief.write_text(original.replace(str(self.delivery), str(self.base)))
        with self.assertRaises(Failure):
            self.inspect()

    def test_legacy_identity_requires_registered_checkout_and_canonical_missing_root(self):
        source = self.inspect()
        self.assertEqual(source['planning_root'], str(self.old))
        self.assertEqual(source['brief_sha256'], hashlib.sha256(self.brief.read_bytes()).hexdigest())
        other = self.base / 'unrelated'
        self.git('init', '-q', other)
        alias = self.base / 'alias'
        alias.symlink_to(self.worktree)
        for root, tree, ticket in [(other, self.worktree, layout.TICKET), (self.worktree, self.worktree, layout.TICKET),
                                   (self.planning, alias, layout.TICKET), (self.planning, self.worktree, 'OTHER')]:
            with self.subTest(root=root, tree=tree, ticket=ticket), self.assertRaises(Failure):
                inspect_source(root, tree, layout.RUN, ticket)
        self.old.symlink_to(self.base / 'absent')
        with self.assertRaises(Failure):
            self.inspect()

    def test_separate_index_candidate_and_evidence_preserve_exact_bytes_and_retry(self):
        tracked = self.worktree / 'work.bin'
        tracked.write_bytes(b'staged\0')
        self.git('add', 'work.bin', cwd=self.worktree)
        tracked.write_bytes(b'current\xff')
        tracked.chmod(0o755)
        evidence = self.delivery / 'gate/round-01/outcome.md'
        evidence.parent.mkdir(parents=True)
        evidence.write_text('rejected')
        (self.worktree / '.gitignore').write_text('/.sdlc/orchestrations/\nignored\n')
        (self.worktree / 'new').write_text('untracked')
        excluded = ['ignored', '.env.local', '.software-factory/bin/tool', 'credentials.json', '.sdlc/other', 'app.key']
        for name in excluded:
            path = self.worktree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('not for copying')
        skills = self.worktree / '.omp/skills'
        skills.mkdir(parents=True)
        (skills / 'delivery').symlink_to('../../.software-factory/skills/delivery')
        # A Claude Code lane's skill links and local settings are never copied either (ADR-030).
        claude = self.worktree / '.claude'
        (claude / 'skills').mkdir(parents=True)
        (claude / 'skills/delivery').symlink_to('../../.software-factory/skills/delivery')
        (claude / 'settings.local.json').write_text('{"env": {"TOKEN": "secret"}}')
        self.git('add', 'credentials.json', '.omp', '.claude', cwd=self.worktree)
        excluded.extend(['.omp', '.claude'])
        source = self.inspect()
        snapshot = preserve(source, self.dest)
        self.assertEqual(snapshot, hashlib.sha256((self.dest / 'manifest.json').read_bytes()).hexdigest())
        candidate = self.dest / 'candidate'
        self.assertEqual((candidate / 'work.bin').read_bytes(), tracked.read_bytes())
        self.assertTrue((candidate / 'work.bin').stat().st_mode & 0o100)
        self.assertEqual((candidate / 'new').read_text(), 'untracked')
        self.assertEqual((self.dest / 'index/work.bin').read_bytes(), b'staged\0')
        self.assertEqual((self.dest / 'evidence/gate/round-01/outcome.md').read_text(), 'rejected')
        for name in excluded + ['.git']:
            self.assertFalse((candidate / name).exists())
            self.assertFalse((self.dest / 'index' / name).exists())
        self.assertEqual(preserve(source, self.dest), snapshot)
        verify(source, self.dest, snapshot)
        for path in (tracked, evidence):
            original = path.read_bytes()
            path.write_bytes(b'drift')
            with self.assertRaises(Failure):
                verify(source, self.dest, snapshot)
            path.write_bytes(original)
        with self.assertRaises(Failure):
            verify(dict(source, ticket='OTHER'), self.dest, snapshot)
        archived = candidate / 'new'
        archived.chmod(0o600)
        archived.write_text('tampered')
        archived.chmod(0o400)
        with self.assertRaises(Failure):
            verify(source, self.dest, snapshot)
        with self.assertRaises(Failure):
            preserve(source, self.dest)
        self.assertEqual(archived.read_text(), 'tampered')

    def test_unreadable_hold_ledger_cannot_appear_clear(self):
        holds = self.delivery / 'holds'
        holds.mkdir()
        (holds / 'event-000001.md').write_text('incomplete')
        self.assertEqual(self.inspect()['holds'][0]['state'], 'unknown')

    def test_staged_drift_is_detected_even_when_candidate_and_status_match(self):
        path = self.worktree / 'code'
        path.write_text('first')
        self.git('add', 'code', cwd=self.worktree)
        path.write_text('candidate')
        source = self.inspect()
        snapshot = preserve(source, self.dest)
        path.write_text('second')
        self.git('add', 'code', cwd=self.worktree)
        path.write_text('candidate')
        self.assertEqual(self.inspect(), source)
        with self.assertRaises(Failure):
            verify(source, self.dest, snapshot)

    def test_links_and_incomplete_archives_fail_closed(self):
        for link in (self.worktree / 'link', self.delivery / 'link', self.dest):
            link.symlink_to(self.planning)
            with self.subTest(link=link), self.assertRaises(Failure):
                preserve(self.inspect(), self.dest)
            link.unlink()
        self.dest.mkdir()
        with self.assertRaises(Failure):
            preserve(self.inspect(), self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])
