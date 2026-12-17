"""Historical writer decisions on an accepted, exhausted BLOCKED handoff."""

import os
from unittest.mock import patch

from support.handoff import digest, metadata
from support.legacy import LegacyFixture


class LegacyTest(LegacyFixture):
    def test_vf074(self):
        f = self.blocked()
        originals = {p: digest(p) for root in (f.directory, f.record.parent) for p in root.rglob('*') if p.is_file()}
        self.request()
        f.cli(*self.apply, status=1)
        self.answer(False)
        f.cli(*self.apply, status=1)
        self.action('request_legacy')
        self.request()
        self.answer()
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='worker'):
            f.cli(*self.apply, status=1)
        f.cli(*self.apply)
        self.action('proceed')
        self.assertTrue(f.objective()['retry']['exhausted'])
        self.assertFalse(self.host.exists())
        self.assertEqual({p: digest(p) for p in originals}, originals)
        (f.worktree / 'changed.py').write_text('value = 9\n')
        self.action('request_legacy')
        f.cli(*f.request_args, status=1, violation='reset_held')
        self.approve()
        self.observe(*self.workers[1:])
        self.action('request_legacy')
        self.approve()

    def test_vf075(self):
        self.blocked(retired=True)
        before = digest(self.settlement)
        self.approve()
        self.assertEqual(digest(self.settlement), before)
        self.assertFalse(self.host.exists())

    def test_vf076(self):
        f = self.blocked()
        self.request()
        self.answer()
        worker, *others = self.workers
        for writers in ([dict(worker, agent_status='unknown')],
                        [dict(worker, agent_status='working', cwd=None)],
                        [worker, dict(worker, pane_id='w2:p9')],
                        [dict(worker, agent_status='working')],
                        [dict(worker, cwd=str(f.planning), agent_status='working')]):
            with self.subTest(writers=writers):
                self.observe(*writers, *others)
                self.action('hold')
                f.cli(*self.legacy, status=1)
                f.cli(*self.apply, status=1)
        self.observe(*self.workers)
        self.action('request_legacy')
        self.host.with_name('dispatch.md.launch.json').unlink()
        f.cli(*self.legacy, status=1)
        f.cli(*self.apply, status=1)

    def test_vf077(self):
        f = self.blocked()
        self.request()
        self.answer()
        (f.worktree / 'changed.py').write_text('value = 42\n')
        f.cli(*self.apply, status=1)
        self.action('request_legacy')
        self.request()
        f.cli(*self.apply, status=1)
        self.answer()
        claim = self.host.with_name('dispatch.md.launch.json')
        other = next(p for p in f.directory.rglob(claim.name) if p != claim)
        claim.write_bytes(other.read_bytes())
        f.cli(*self.apply, status=1)
        f.cli(*self.legacy, status=1)

    def test_vf078(self):
        f = self.blocked()
        self.request()
        self.answer()
        f.delivery('hold', 'record', f.record, 'unknown-submit', '--effect', 'demo')
        self.action('hold')
        f.cli(*self.apply, status=1)
        f.cli(*self.legacy, status=1)
        evidence = f.objective()['attempts'][0]['evidence'][0]
        f.delivery('hold', 'resolve', f.record, 'unknown-submit', '--authorized',
                   '--evidence', evidence['path'], '--sha256', evidence['sha256'])
        self.action('request_legacy')
        f.cli(*self.apply, status=1)
        self.approve()

    def test_vf079(self):
        f = self.blocked()
        pin = digest(f.record)
        f.cli(*f.request_args, status=1, violation='reset_held')
        self.approve()
        self.assertTrue(f.objective()['retry']['exhausted'])
        f.request()
        f.cli(*f.apply, status=1)
        f.answer()
        f.cli(*f.apply)
        self.assertEqual(f.objective()['resetAction'], 'resume_authorized')
        original_delivery = f.delivery

        def after_pin(*args, **kwargs):
            if args[:2] == ('run', 'handover'):
                self.observe(*self.workers[1:])
                original_delivery(*args, status=1, violation='execution_held')
                self.action('request_legacy')
                self.approve()
            return original_delivery(*args, **kwargs)

        with patch.object(f, 'delivery', after_pin):
            f.resume()
        self.assertEqual(digest(f.record), pin)
        self.assertEqual(metadata(f.factory)['attempts'][-1]['attempt'], 2)
        retry = f.objective()['retry']
        self.assertEqual((retry['round'], retry['totalStalls']), (2, 4))
