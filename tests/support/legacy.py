"""Records written by former factory releases."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from support import reset
from support.continuity import StructuredHerdr, agent, bind


class LegacyFixture(unittest.TestCase):
    def blocked(self, *, retired=False):
        f = self.f = reset.ResetFixture()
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
