"""Exercise the installed reservation, owner-decision and publication boundaries."""
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

import test_factory_cli
import test_factory_execution
from test_factory_handoff import digest, metadata
from test_factory_review import ReviewFixture


class ReviewTransitionTest(ReviewFixture):
    def pending(self):
        self.predecessor(managed=False, prior_boot=True, journal=True)
        self.successor()
        self.resolve('request_decision')
        self.request = ('review', 'inactivity-request', self.record, self.current['dispatch'])
        self.apply = ('review', 'inactivity-apply', self.record, self.current['dispatch'], '--request')

    def answer(self, request):
        call = dict(type='toolCall', name='ask', id=request['request'], arguments=dict(html=request['form']))
        answer = dict(name='review_inactive', answer='Confirm this historical reviewer is inactive')
        response = dict(role='toolResult', toolName='ask', toolCallId=call['id'], isError=False,
                        details=dict(answers=[answer]), content=[dict(type='text', text='User answers:\n{"review_inactive":"approve"}')])
        with self.journal.session.open('a') as out:
            for message in [dict(role='assistant', content=[call]), response]:
                print(json.dumps(dict(type='message', message=message)), file=out)

    def test_vf096(self):
        self.pending()
        owner = self.journal.cli
        first = owner(*self.request)
        second = owner(*self.request)
        self.answer(first)
        owner(*self.apply, second['request'], status=1, violation='approval_required')
        self.resolve('request_decision')
        accepted = owner(*self.apply, first['request'])
        self.assertEqual(owner(*self.apply, first['request']), accepted)
        replacement = self.resolve('replace')
        self.assertEqual(replacement['restart_reason'], 'owner_approved')
        self.journal.session.write_text(self.journal.session.read_text().replace('Confirm this historical reviewer', 'Reject this reviewer'))
        self.factory('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'],
                     '--review-token', replacement['token'], status=1)
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())

    def replacement(self):
        self.predecessor(prior_boot=True)
        self.successor()
        self.enterContext(patch.dict(os.environ, SOFTWARE_FACTORY_EXECUTION_PROTOCOL='1'))
        token = self.resolve('replace')['token']
        return ('dispatch', 'reserve', self.current['dispatch'], '--digest', self.current['sha256'], '--review-token', token)

    def test_vf097(self):
        args = self.replacement()
        cmd = [test_factory_cli.FACTORY, '--root', self.root, *args]
        processes = [subprocess.Popen(cmd, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
        results = [p.communicate(timeout=20) for p in processes]
        self.assertEqual(sorted(p.returncode for p in processes), [0, 1], results)
        winner, = (json.loads(out)['data'] for p, (out, _) in zip(processes, results) if p.returncode == 0)
        actual = self.factory('execution', 'inspect', self.current['dispatch'])
        self.assertEqual(actual['execution_id'], winner['execution_id'])
        self.assertEqual(actual['state'], 'reserved')

    def test_vf098(self):
        args = self.replacement()
        claim = Path(self.current['dispatch'] + '.launch.json')
        test_factory_execution.ExecutionTest.interrupt_after_link(self, claim, *args)
        original = claim.read_bytes()
        self.factory(*args, status=1)
        self.assertEqual(claim.read_bytes(), original)
        self.assertEqual(self.factory('execution', 'inspect', self.current['dispatch'])['state'], 'reserved')
        self.assertFalse(Path(self.current['outcome']).exists())

    def test_vf099(self):
        args = self.replacement()
        self.factory(*args)
        previous = self.actor['SOFTWARE_FACTORY_EXECUTION_DISPATCH']
        original = Path(metadata(Path(previous))['outcome'])
        before = digest(original)
        with patch.dict(os.environ, self.actor):
            self.factory('artifact', 'verdict', previous, '--verdict', 'BLOCKED', '--body', self.body,
                         status=1, violation='execution_stale')
            self.factory('artifact', 'verdict', self.current['dispatch'], '--verdict', 'BLOCKED', '--body', self.body,
                         status=1, violation='execution_stale')
        self.assertEqual(digest(original), before)
        self.assertFalse(Path(self.current['outcome']).exists())

    def test_vf102(self):
        self.pending()
        def projection():
            row, = self.factory('objective', 'inspect', self.record)['reviewRecovery']
            return row['action'], row['canBlock']
        self.assertEqual(projection(), ('request_decision', True))
        block = ('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body)
        self.factory(*block, status=1, violation='decision_required')
        request = self.journal.cli(*self.request)
        self.answer(request)
        self.journal.cli(*self.apply, request['request'])
        self.assertEqual(projection(), ('replace', False))
        self.factory(*block, '--decision', 'Wait for the historical reviewer', status=1, violation='review_recovery')

    def test_blocked_ticket_invalidates_pending_reviewer_approval(self):
        self.pending()
        request = self.journal.cli(*self.request)
        self.answer(request)
        blocked = self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body,
                               '--decision', 'Confirm historical reviewer inactivity')
        self.assertEqual(blocked['status'], 'BLOCKED')
        self.resolve('hold')
        self.journal.cli(*self.apply, request['request'], status=1, violation='review_held')
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())

    def test_unknown_effect_blocks_even_with_pending_review(self):
        self.pending()
        self.factory('hold', 'record', self.record, 'send', '--effect', 'ledger')
        self.resolve('hold')
        blocked = self.factory('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.body)
        self.assertEqual(blocked['status'], 'BLOCKED')

    def test_vf103(self):
        args = self.replacement()
        verdict = self.publish(self.new_review, 'fresh-b', self.evidence, writer='independent-b')
        original = verdict.read_bytes()
        self.factory(*args)
        self.assertEqual(verdict.read_bytes(), original)
        item, = (a for a in metadata(self.new_review)['assignments'] if a['role'] == 'fresh-b')
        self.assertEqual(item['outcome_sha256'], digest(verdict))
        self.factory('gate', 'check', self.new_review, '--binding', metadata(self.new_review)['binding'], status=1)

    def test_vf104(self):
        args = self.replacement()
        verdict = self.publish(self.new_review, 'fresh-b', self.evidence, writer='independent-b')
        before = digest(verdict)
        manifest = json.loads(Path(metadata(self.new_review)['manifest']).read_bytes())
        artifact = self.delivery / manifest['artifact'][0]['path']
        artifact.write_text('Changed candidate after independent approval')
        self.factory(*args, status=1)
        self.assertFalse(Path(self.current['dispatch'] + '.launch.json').exists())
        self.assertEqual(digest(verdict), before)
