import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import journal
from support import run_layout as layout
from support.cli import FACTORY
from support.ticket import refuses

with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
    from factorylib.cli import _durable
    from factorylib.core import Failure


class DurableCoordinationTest(unittest.TestCase):
    git = journal.JournalFixture.git
    cli = journal.JournalFixture.cli
    ticket = journal.JournalFixture.ticket
    save = journal.JournalFixture.save
    plan, first_dispatch, start = journal.JournalFixture.plan, journal.JournalFixture.first_dispatch, journal.JournalFixture.start
    history = ('archive', 'inspect', layout.RUN)

    def setUp(self):
        journal.JournalFixture.setUp(self)
        self.common = self.planning / '.git/software-factory'

    def test_history_survives_planning_worktree_loss_but_does_not_replace_live_pin(self):
        # Run the coordinator in a disposable linked checkout, not the main checkout.
        original = self.planning
        self.root = self.planning = self.base / 'temporary plan'
        self.git('worktree', 'add', '-qb', 'plan', self.root, cwd=original)
        self.factory = self.root / self.factory.relative_to(original)
        self.factory.parent.mkdir(parents=True)
        self.factory.touch()
        self.prepared = self.root / 'prepared.json'
        prepared = self.start()
        initial = self.factory.read_bytes()
        pin = self.cli('journal', 'pin', self.prepared)
        record = Path(pin['record'])
        self.cli('assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '1', '--launch')
        self.assertFalse(Path(pin['dispatch'] + '.launch.json').exists())
        with patch.object(self, 'root', self.worktree):
            opened = self.cli('run', 'init', layout.RUN, self.ticket, '--factory-run', self.factory,
                              '--owner', self.orchestrator)
            self.cli('hold', 'record', record, 'replay1', '--effect', 'external')
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='ticket_orchestrator',
                        SOFTWARE_FACTORY_DELIVERY_RECORD=str(record), SOFTWARE_FACTORY_TICKET_ID=self.ticket,
                        SOFTWARE_FACTORY_WORKER_NAME=self.orchestrator, SOFTWARE_FACTORY_ASSIGNMENT_ID=pin['assignment']):
            question = self.cli('question', 'create', self.factory, layout.RUN, self.ticket, '--assignment',
                                pin['assignment'], '--writer', self.orchestrator, '--body', self.body)
            transition = self.cli('ticket', 'transition', 'demo', self.ticket, '--authorize', '--preflight',
                                  '--reason', 'Approved this scope', '--to', 'In Progress')
            self.cli(*self.history, status=1, violation='dispatch_identity')
        answer = self.cli('question', 'answer', self.factory, layout.RUN, self.ticket, '1', '--assignment',
                          pin['assignment'], '--writer', prepared['writer'], '--body', self.body)
        self.cli('schedule', 'release')
        originals = [self.factory, self.manifest, Path(pin['dispatch']), record, Path(opened['ticket_run']),
                     Path(opened['delivery_root']) / 'holds/event-000001.md', Path(question['question']),
                     Path(answer['answer']), Path(transition['path'])]
        expected = {str(path): path.read_bytes() for path in originals}
        self.root.rename(self.base / 'disconnected')
        self.root = original
        data = self.cli(*self.history)
        self.assertTrue(data['historical_only'])
        self.assertEqual(Path(data['archive']), self.common / 'v1/archive' / layout.RUN)
        self.assertNotIn('Approved this scope', json.dumps(data))
        refuses(self, 'archive_conflict', _durable._append, self.root, layout.RUN, 'layout pin', {record: None})
        retained = {}
        for event in data['records']:
            self.assertEqual(event['planning_root'], str(self.planning))
            for item in event['files']:
                path = Path(item['saved'])
                raw = path.read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), item['sha256'])
                self.assertEqual(path.stat().st_mode & 0o077, 0)
                retained.setdefault(item['path'], []).append(raw)
        ticket_bytes = expected[transition['path']]
        saved = Path(data['archive']) / 'objects' / hashlib.sha256(ticket_bytes).hexdigest()
        saved.chmod(0o600)
        saved.write_bytes(ticket_bytes + b'\n')
        with self.assertRaises(Failure) as refused:
            _durable.transitioned_ticket(self.root, layout.RUN, self.ticket, transition['path'])
        self.assertEqual(refused.exception.code, 'invalid_archive')
        self.assertIn(initial, retained[str(self.factory)])
        for path, raw in expected.items():
            self.assertIn(raw, retained[path])
        self.assertNotIn(str(self.prepared), retained)
        self.assertFalse(self.planning.exists())
        with patch.object(self, 'root', self.worktree):
            self.cli('run', 'inspect', record, status=1, violation='invalid_layout')

    @process_policy.real_processes('crash-injection')
    def test_interrupted_capture_reuses_original_and_detects_corruption(self):
        self.factory.unlink()
        self.cli('schedule', 'acquire')
        script = '''
import os, runpy, sys
sys.argv.pop(0)
sys.path.insert(0, os.path.dirname(sys.argv[0]))
link = os.link
def interrupt(src, dst, **kwargs):
    link(src, dst, **kwargs)
    if len(str(dst)) == 64:
        os._exit(77)
os.link = interrupt
runpy.run_path(sys.argv[0], run_name='__main__')
'''
        proc = subprocess.run([sys.executable, '-c', script, FACTORY, '--root', self.root, *self.init],
                              capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 77, proc.stdout + proc.stderr)
        original = self.factory.read_bytes()
        self.cli(*self.history, status=1, violation='invalid_archive')
        self.cli(*self.init)
        latest = self.cli(*self.history)['records'][-1]
        saved = Path(latest['files'][0]['saved'])
        self.assertEqual(saved.read_bytes(), original)
        refuses(self, 'archive_conflict', _durable._append, self.root, layout.RUN, 'journal init', {self.factory: '0' * 64})
        manifest = Path(latest['manifest'])
        event = manifest.read_bytes()
        manifest.chmod(0o600)
        manifest.write_bytes(b'{')
        self.cli(*self.history, status=1, violation='invalid_archive')
        bad = manifest.rename(manifest.with_name(f'{manifest.name[:9]}{hashlib.sha256(b"{").hexdigest()}.json'))
        self.cli(*self.history, status=1, violation='invalid_archive')
        bad.unlink()
        manifest.write_bytes(event)
        manifest.chmod(0o400)
        empty = manifest.parent.with_name('empty')
        empty.mkdir(mode=0o700)
        (empty / 'objects').mkdir(mode=0o700)
        self.cli('archive', 'inspect', 'empty', status=1, violation='archive_missing')
        # A restored object may have private permissions but belong to a different user.
        # Supply that OS observation without requiring chown privileges.
        fstat = os.fstat
        obj = saved.stat()

        def foreign_owner(fd):
            info = fstat(fd)
            if os.path.samestat(info, obj):
                return os.stat_result((*info[:4], info.st_uid + 1, *info[5:]))
            return info

        with patch.object(os, 'fstat', foreign_owner), self.assertRaises(Failure) as refused:
            _durable.history(self.root, layout.RUN)
        self.assertEqual(refused.exception.code, 'unsafe_archive')
        saved.chmod(0o644)
        self.cli(*self.history, status=1, violation='unsafe_archive')
        saved.chmod(0o600)
        saved.write_bytes(b'corrupt')
        self.cli(*self.history, status=1, violation='invalid_archive')
        self.cli(*self.init, status=1, violation='archive_failed')
        self.assertEqual(saved.read_bytes(), b'corrupt')
        self.assertEqual(self.factory.read_bytes(), original)
        saved.unlink()
        saved.symlink_to(self.factory)
        self.cli(*self.history, status=1, violation='unsafe_archive')

    def test_standalone_and_inspection_do_not_create_shared_history(self):
        self.cli('run', 'init', 'standalone', self.ticket)
        pin = self.root / layout.RUNS / 'standalone/layout.json'
        self.cli('hold', 'record', pin, 'external', '--effect', 'test')
        self.cli('archive', 'inspect', 'standalone', status=1, violation='archive_missing')
        self.cli('archive', 'inspect', 'r' * 97, status=1, violation='invalid_component')
        self.assertIsNone(_durable.store(self.base, create=False))
        with self.assertRaises(Failure) as missing:
            _durable.history(self.base, layout.RUN)
        self.assertEqual(missing.exception.code, 'archive_missing')
        with self.assertRaises(Failure) as refused:
            _durable.store(self.base)
        self.assertEqual(refused.exception.code, 'unsafe_store')
        self.assertFalse(self.common.exists())
        self.common.symlink_to(self.base, target_is_directory=True)
        self.cli('schedule', 'acquire', status=1, violation='unsafe_store')
        self.assertFalse((self.factory.parent / 'owner.lock').exists())
        self.cli(*self.history, status=1, violation='unsafe_store')
        refuses(self, 'unsafe_store', _durable.transitioned_ticket, self.root, layout.RUN, self.ticket, pin)
        self.assertFalse((self.base / 'v1').exists())
