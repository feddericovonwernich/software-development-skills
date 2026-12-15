"""Historical writer decisions on an accepted, exhausted BLOCKED handoff."""

import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from test_factory_continuity import StructuredHerdr, agent, bind
from test_factory_handoff import digest, metadata
import test_factory_reset


class LegacyTest(unittest.TestCase):
    def blocked(self, *, retired=False):
        f = self.f = test_factory_reset.ResetTest()
        self.addCleanup(f.doCleanups)
        if retired:
            stall = f.stall

            def with_retirement(number):
                if number != 1:
                    return stall(number)
                extra = f.delivery('dispatch', 'prepare', f.round_file, 'author', '--prerequisite', 'counts',
                                   '--assignment', 'count-1', '--writer', 'writer-1', '--attempt', '1', '--body', f.body)
                dispatch = extra['dispatch']
                f.delivery('dispatch', 'reserve', dispatch, '--digest', extra['sha256'])
                _, self.host = bind(dispatch, 'w2:p2', 'worker-1')
                result = f.delivery('dispatch', 'settle', dispatch, '--authorized', '--writer-inactive',
                                    '--reason', 'Auditor stopped without publication; confirmed inactive')
                self.settlement = Path(result['settlement'])
                f.record_retry(1, 'stalled')

            with patch.object(f, 'stall', with_retirement):
                f.setUp()
        else:
            f.setUp()
            self.host, = (p for p in f.directory.rglob('dispatch.md.launch.host.json')
                          if json.loads(p.read_text())['id'] == 'worker-1')
        self.host.unlink()
        self.workers = [agent(f'w2:p{n + 1}', f'worker-{n}', f'writer-{n}', 'done', f.worktree)
                        for n in range(2, 5)]
        self.observe(*self.workers)
        self.legacy = ('execution', 'legacy-request', f.record)
        self.action('request_legacy')
        return f

    def observe(self, *workers):
        f = self.f
        StructuredHerdr.observe(f, f.owner, f.ticket_owner, *workers)

    def action(self, expected):
        result = self.f.delivery('execution', 'reconcile', self.f.record)
        self.assertEqual(result['action'], expected, result)

    def request(self):
        f = self.f
        data = f.cli(*self.legacy)
        self.form = data['form']
        self.apply = ('execution', 'legacy-apply', f.record, '--request', data['request'])
        self.assertEqual(f.cli('execution', 'legacy-form', f.ticket, '--request', data['request'])['form'], self.form)
        self.assertIn('name="legacy_inactive" value="deny" checked>Keep blocked', self.form)

    def answer(self, approve=True):
        call_id = f'legacy-{self.f.session.stat().st_size}'
        call = dict(type='toolCall', name='ask', id=call_id, arguments=dict(html=self.form))
        label = 'Confirm these historical writers are inactive' if approve else 'Keep blocked'
        self.assertIn(label, self.form)
        answers = dict(legacy_inactive='approve' if approve else 'deny')
        result = dict(role='toolResult', toolName='ask', toolCallId=call_id, isError=False,
                      details=dict(answers=[dict(name='legacy_inactive', answer=label)]),
                      content=[dict(type='text', text='User answers:\n' + json.dumps(answers))])
        with self.f.session.open('a') as stream:
            for message in [dict(role='assistant', content=[call]), result]:
                print(json.dumps(dict(type='message', message=message)), file=stream)

    def approve(self):
        self.request()
        self.answer()
        self.f.cli(*self.apply)
        self.action('proceed')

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
