import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from guards.rules.tests import process_policy
from support import run_layout as layout
from support.cli import FACTORY
from support.handoff import digest, metadata
from support.journal import JournalFixture


class CoordinatorJournalTest(JournalFixture):
    def test_owner_scope_and_prior_index(self):
        legacy = self.factory.read_bytes()
        self.cli(*self.init, status=1, violation='schedule_owner')
        self.cli('schedule', 'acquire')
        self.cli(*self.init, status=1)
        self.assertEqual(self.factory.read_bytes(), legacy)
        self.factory.unlink()
        with patch.dict(os.environ, HERDR_PANE_ID='w1:p2'):
            self.cli(*self.init, status=1, violation='schedule_owner')
        narrative = self.body.read_text()
        for invalid in ('  ', '---\nrun: other\n---\nInjected'):
            self.body.write_text(invalid)
            self.cli(*self.init, status=1, violation='invalid_body')
        self.body.write_text(narrative)
        self.assertEqual(self.cli(*self.init)['factory_run'], str(self.factory))
        original = self.factory.read_bytes()
        self.cli(*self.init)
        self.body.write_text('Different authority')
        self.cli(*self.init, status=1, violation='journal_conflict')
        self.assertEqual(self.factory.read_bytes(), original)
        self.assertTrue(original.endswith(narrative.encode()))
        alias = '1' * 32
        (self.root / layout.RUNS / alias).symlink_to(self.factory.parents[1])
        self.cli('journal', 'resumable', alias, status=1, violation='invalid_layout')

    def test_init_ignores_what_the_scheduling_lock_keeps_beside_it(self):
        self.factory.unlink()
        self.cli('schedule', 'acquire')
        for name in ('ended-owners', '.owner-0123456789ab'):
            self.factory.with_name(name).mkdir()
        self.cli(*self.init)
        self.assertTrue(self.factory.is_file())

    @process_policy.real_processes('crash-injection')
    def test_interrupted_init_retries_without_adopting_other_files(self):
        self.factory.unlink()
        self.cli('schedule', 'acquire')
        unrelated = self.factory.with_name('tmpabcdefgh')
        unrelated.write_bytes(b'')
        self.cli(*self.init, status=1, violation='journal_conflict')
        self.assertEqual(unrelated.read_bytes(), b'')
        unrelated.unlink()
        interrupt = """
import os, runpy, sys
stage = sys.argv.pop(1)
sys.argv.pop(0)
sys.path.insert(0, os.path.dirname(sys.argv[0]))
original_open, original_link = os.open, os.link
def create(path, flags, *args, **kwargs):
    fd = original_open(path, flags, *args, **kwargs)
    if stage == 'create' and (flags & os.O_TMPFILE == os.O_TMPFILE or flags & os.O_CREAT):
        os._exit(77)
    return fd
def link(*args, **kwargs):
    original_link(*args, **kwargs)
    os._exit(78)
os.open, os.link = create, link
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        for stage, code in [('create', 77), ('link', 78)]:
            proc = subprocess.run([sys.executable, '-c', interrupt, stage, FACTORY, '--root', self.root, *self.init],
                                  capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
            self.assertEqual(self.factory.exists(), stage == 'link')
            self.cli(*self.init)
            self.assertEqual(self.factory.stat().st_nlink, 1)
            self.assertEqual(metadata(self.factory)['attempts'], [])
            if stage == 'create':
                self.factory.unlink()
        os.link(self.factory, unrelated)
        self.cli(*self.init, status=1, violation='invalid_journal')
        self.assertTrue(unrelated.samefile(self.factory))

    def test_pin_is_prelaunch_only_and_cannot_be_rebased(self):
        prepared = self.start()
        dispatch = Path(prepared['dispatch'])
        self.launch(1, status=1, violation='journal_conflict')
        with patch.object(self, 'root', self.worktree):
            self.cli('run', 'init', layout.RUN, self.ticket, '--factory-run', self.factory, '--owner', 'original',
                     status=1, violation='journal_conflict')
        self.assertFalse(Path(prepared['record']).exists())
        saved = self.prepared.read_bytes()
        skipped = json.loads(saved)
        skipped['data']['attempt'] = 3
        self.prepared.write_text(json.dumps(skipped))
        self.cli(*self.pin, status=1, violation='journal_conflict')
        self.prepared.write_bytes(saved)
        claim = Path(str(dispatch) + '.launch.json')
        claim.write_text('{}')
        self.cli(*self.pin, status=1, violation='launch_conflict')
        claim.unlink()
        original = dispatch.read_bytes()
        dispatch.write_bytes(original + b'drift')
        self.cli(*self.pin, status=1, violation='dispatch_digest')
        dispatch.write_bytes(original)
        pin = self.cli(*self.pin)
        self.assertEqual(pin['dispatch_sha256'], digest(dispatch))
        self.assertEqual(self.launch(1), prepared)
        self.assertEqual(self.cli(*self.pin), pin)
        journal = self.factory.read_bytes()
        dispatch.write_bytes(original + b'new instructions')
        self.launch(1, status=1, violation='dispatch_digest')
        self.save(self.prepared, 'assignment', 'inspect-ticket', self.factory, layout.RUN, self.ticket, '--attempt', '1')
        self.cli(*self.pin, status=1, violation='journal_conflict')
        self.assertEqual(self.factory.read_bytes(), journal)

    def test_replace_preflight_block_without_relabeling_ready(self):
        self.replace_blocked(preflight=True)

    def test_inspect_accept_reconcile_and_replace(self):
        self.replace_blocked(preflight=False)
        # Replay the pin before the replacement launches, with a changed accepted brief.
        first, second = metadata(self.factory)['attempts']
        Path(second['dispatch'] + '.launch.json').unlink()
        brief = Path(first['handoff']['ticket_run'])
        fields = metadata(brief)
        fields['ownership'].pop()
        body = brief.read_text().split('---\n', 2)[2]
        brief.write_text('---\n' + json.dumps(fields) + '\n---\n' + body + '\nChanged after acceptance\n')
        self.cli(*self.pin, status=1, violation='journal_conflict')
