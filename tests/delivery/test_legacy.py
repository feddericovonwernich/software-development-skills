"""Historical writer decisions on an accepted, exhausted BLOCKED handoff."""

import os
from unittest.mock import patch

from support.handoff import digest, metadata
from support.legacy import LegacyFixture


class LegacyTest(LegacyFixture):
    def test_vf074_vf079_the_owner_confirms_the_exact_inventory_before_a_reset_resumes(self):
        f = self.blocked()
        pin = digest(f.record)
        originals = {p: digest(p) for root in (f.directory, f.record.parent) for p in root.rglob('*') if p.is_file()}
        f.cli(*f.request_args, status=1, violation='reset_held')
        self.request()
        f.cli(*self.apply[:-1], 'bad', status=1, violation='legacy_invalid')
        request = f.directory / 'execution-requests' / f'{self.apply[-1]}.json'
        saved = request.read_bytes()
        request.chmod(0o600)
        request.write_bytes(saved + b' ')
        f.cli(*self.apply, status=1, violation='legacy_invalid')
        request.write_bytes(saved)
        f.cli(*self.apply, status=1)
        self.answer(False)
        f.cli(*self.apply, status=1)
        self.action('request_legacy')
        self.request()
        self.answer()
        with patch.dict(os.environ, SOFTWARE_FACTORY_COMPONENT='worker'):
            f.cli(*self.apply, status=1)
        f.cli(*self.apply)
        receipt, = (f.directory / 'execution-reconciliation').glob(f'*/{self.apply[-1]}.json')
        saved = receipt.read_bytes()
        receipt.chmod(0o600)
        for damaged in (b'{', b'{}'):
            receipt.write_bytes(damaged)
            f.cli(*self.apply, status=1, violation='legacy_invalid')
        receipt.write_bytes(saved)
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

        f.request()
        f.cli(*f.apply, status=1)
        f.answer()
        f.cli(*f.apply)
        self.assertEqual(f.objective()['resetAction'], 'resume_authorized')
        original_delivery = f.delivery

        def after_pin(*args, **kwargs):
            if args[:2] == ('run', 'handover'):
                self.observe(*self.workers[2:])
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

    def test_vf075_vf076_vf077_vf078_activity_effects_and_drift_refuse_an_approved_inventory(self):
        f = self.blocked(retired=True)
        settlement = digest(self.settlement)

        def refused():
            f.cli(*self.legacy, status=1)
            f.cli(*self.apply, status=1)

        def approved():
            self.action('request_legacy')
            f.cli(*self.apply, status=1)
            self.request()
            self.answer()

        self.request()
        approved()
        f.delivery('hold', 'record', f.record, 'unknown-submit', '--effect', 'demo')
        self.action('hold')
        refused()
        evidence = f.objective()['attempts'][-1]['evidence'][0]
        f.delivery('hold', 'resolve', f.record, 'unknown-submit', '--authorized',
                   '--evidence', evidence['path'], '--sha256', evidence['sha256'])
        approved()
        worker, *others = self.workers
        for writers in ([dict(worker, agent_status='unknown')],
                        [dict(worker, agent_status='working', cwd=None)],
                        [worker, dict(worker, pane_id='w2:p9')],
                        [dict(worker, agent_status='working')],
                        [dict(worker, cwd=str(f.planning), agent_status='working')]):
            with self.subTest(writers=writers):
                self.observe(*writers, *others)
                self.action('hold')
                refused()
        self.observe(*self.workers)
        (f.worktree / 'changed.py').write_text('value = 42\n')
        approved()
        claim = self.host.with_name('dispatch.md.launch.json')
        original = claim.read_bytes()
        claim.write_bytes(next(p for p in f.directory.rglob(claim.name) if p != claim).read_bytes())
        refused()
        claim.unlink()
        refused()
        claim.write_bytes(original)
        f.cli(*self.apply)
        self.action('proceed')
        # VF-075: what was settled before the approval is left as it was, and no host is written for it.
        self.assertEqual(digest(self.settlement), settlement)
        self.assertFalse(self.host.exists())
