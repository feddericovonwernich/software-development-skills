"""Late and superseded attempts: history stays bound, but only current work counts."""
import json
from pathlib import Path

import yaml

from support.closure import ClosureFixture
from support.handoff import digest, metadata


class ClosureAttemptTest(ClosureFixture):
    def test_late_earlier_attempt_preserves_history_but_requires_fresh_production(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present',
                     '--docs-required', '--reason', 'Operator policy')
        rounds = []
        current = self.review('architecture', approve=False)
        for gate in ('tests', 'code', 'documentation'):
            path = Path(current['path'])
            early = self.publish(path, 'contextual-a', self.final[1], accept=False)
            self.publish(path, 'fresh-b', self.final[1], reserve=True)
            self.publish(path, 'contextual-a', self.final[1], attempt=2)
            self.gate(current)
            rounds.append(current)
            stale = self.review(gate)
            self.gate(stale)
            self.factory('handoff', 'accept', path, 'contextual-a-1', '1',
                         '--writer', metadata(early)['writer'], '--digest', digest(early))
            self.factory('run', 'resume-check', self.record)
            self.gate(stale, 1)
            self.bound_review(gate, 'ticket', 5, 'full', json.loads(Path(stale['manifest']).read_text()),
                              self.originals[gate, 'ticket'], violation='invalid_gate')
            current = self.review(gate, number=3, approve=False, reserve=True)
        self.approve_round(current['path'], self.final[1], reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.check('full', [*rounds, current], replay_required=False, docs_required=True)
        self.done(ticket, 0)

    def test_late_acceptance_cannot_recover_an_unpinned_light_approval(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        final = self.review('final', mode='light', reserve=True)
        path = Path(final['path'])
        producer = self.originals['final', 'ticket'][0].parents[2] / 'round.md'
        fields = metadata(producer)
        item = fields['assignments'][0]
        sha = item.pop('outcome_sha256')
        producer.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        # Recreate an older approval without proof of acceptance at review creation.
        legacy = metadata(path)
        del legacy['accepted_producers']
        path.write_text('---\n' + yaml.safe_dump(legacy) + '---\n')
        self.gate(final, 1)
        self.factory('handoff', 'accept', producer, item['assignment'], '1', '--writer', item['writer'], '--digest', sha)
        self.gate(final, 1)
        self.check('light', [final], replay_required=False, status=1)
        self.done(ticket, 1)

    def test_late_prerequisite_verdict_requires_new_dependent_reviews(self):
        self.matrix_dispatch(1, status=1)
        a = self.review('architecture', approve=False)
        self.matrix_dispatch(2, role='fixer', status=1)
        self.approve_round(a['path'], self.final[1])
        d = self.matrix_dispatch(3)
        self.factory('dispatch', 'inspect', d['dispatch'])
        self.review('tests', number=3, reserve=True, violation='unaccepted_handoff')
        self.publish(Path(a['path']), 'fresh-b', self.final[1], attempt=2)
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1)
        self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())
        self.factory('dispatch', 'settle', d['dispatch'], '--authorized', '--never-launched', '--reason', 'Stale')
        self.bound_review('tests', 'ticket', 6, 'full', self.final[0], self.originals['tests', 'ticket'],
                          violation='invalid_gate')
        t = self.review('tests', number=4)
        c = self.review('code', number=3)
        self.gate(c)
        self.publish(Path(t['path']), 'fresh-b', self.final[1], attempt=2)
        self.gate(c, 1)

    def test_claimed_attempt_requires_explicit_retirement_even_after_replacement(self):
        light = self.review('final', mode='light')
        p = Path(light['path'])
        d = self.factory('dispatch', 'prepare', p, 'independent', '--attempt', '2',
                         '--assignment', 'r2', '--body', self.root / 'body.md')
        claim = Path(d['dispatch'] + '.launch.json')
        claim.write_text(json.dumps({'dispatch': d['dispatch'], 'outcome': d['outcome'],
                                     'name': d['writer'], 'assignment': 'r2'}))
        self.publish(p, 'independent', self.final[1], attempt=3)
        self.gate(light, 1)
        self.factory('run', 'resume-check', self.record, status=1)
        self.check('light', [light], status=1)
        self.factory('dispatch', 'settle', d['dispatch'], '--authorized', '--reason', 'Prior writer confirmed gone')
        self.factory('run', 'resume-check', self.record)
        self.gate(light)
        self.check('light', [light], publish=False)
        claim.write_text('{}')
        self.gate(light, 1)

    def test_superseded_producers_cannot_claim_or_reopen_approved_work(self):
        def production(n, binding):
            return Path(self.factory('round', 'create', self.record, 'final', str(n), '--mode', 'light',
                                     '--decision', 'Implement', '--binding', binding * 64)['round'])

        def prepare(path, role, attempt='1'):
            return ('dispatch', 'prepare', path, role, '--assignment', role + attempt, '--attempt', attempt,
                    '--body', self.root / 'summary', '--prerequisite', 'ac1')

        first = production(1, 'a')
        pending = [self.factory(*prepare(first, role)) for role in ('author', 'fixer', 'verifier')]
        second = production(2, 'b')
        current = self.factory(*prepare(second, 'author'))
        for old in pending:
            self.factory('dispatch', 'inspect', old['dispatch'], status=1, violation='dispatch_stale')
            self.factory('dispatch', 'reserve', old['dispatch'], '--digest', old['sha256'],
                         status=1, violation='dispatch_stale')
            self.assertFalse(Path(old['dispatch'] + '.launch.json').exists())
        self.factory('dispatch', 'reserve', current['dispatch'], '--digest', current['sha256'])
        for old in pending:
            self.factory('dispatch', 'settle', old['dispatch'], '--authorized', '--never-launched', '--reason', 'Replaced')
        self.factory('dispatch', 'settle', current['dispatch'], '--authorized', '--reason', 'Confirmed worker exited')
        final = self.review('final', mode='light', reserve=True)
        self.gate(final)
        producer = self.originals['final', 'ticket'][0].parents[2] / 'round.md'
        before = producer.read_bytes()
        for role in ('author', 'fixer', 'verifier'):
            self.factory(*prepare(producer, role, '2'), status=1, violation='dispatch_stale')
        self.assertEqual(producer.read_bytes(), before)
        self.gate(final)
        self.check('light', [final], replay_required=False)

    def test_received_producer_can_be_accepted_after_supersession(self):
        first = Path(self.factory('round', 'create', self.record, 'architecture', '1',
                                  '--decision', 'Design', '--binding', 'a' * 64)['round'])
        original = self.publish(first, 'author', self.final[1], accept=False, reserve=True)
        self.factory('round', 'create', self.record, 'architecture', '2',
                     '--decision', 'Refine design', '--binding', 'b' * 64)
        self.factory('handoff', 'accept', first, 'author-1', '1', '--writer', metadata(original)['writer'],
                     '--digest', digest(original))
        self.originals['architecture', 'ticket'] = [original]
        self.gate(self.review('architecture', reserve=True))
        self.factory('run', 'resume-check', self.record)

    def test_superseded_review_cannot_launch_or_disrupt_current_claim_and_approval(self):
        old = self.review('final', mode='light', approve=False)
        def prepare(path, writer):
            return ('dispatch', 'prepare', path, 'independent', '--assignment', writer, '--attempt', '1',
                    '--body', self.root / 'body.md')
        stale = self.factory(*prepare(old['path'], 'early'))
        current = self.review('final', mode='light', number=3, approve=False)
        self.factory(*prepare(old['path'], 'obsolete'), status=1, violation='dispatch_stale')
        self.factory('dispatch', 'inspect', stale['dispatch'], status=1, violation='dispatch_stale')
        live = self.factory(*prepare(current['path'], 'current'))
        self.factory('dispatch', 'reserve', live['dispatch'], '--digest', live['sha256'])
        reserve = ('dispatch', 'reserve', stale['dispatch'], '--digest', stale['sha256'])
        self.factory(*reserve, status=1, violation='dispatch_stale')
        self.factory('dispatch', 'settle', live['dispatch'], '--authorized', '--reason', 'Confirmed reviewer exited')
        self.approve_round(current['path'], self.final[1], attempt=2, reserve=True)
        self.gate(current)
        self.factory(*reserve, status=1, violation='dispatch_stale')
        self.assertFalse(Path(stale['dispatch'] + '.launch.json').exists())
        self.factory('dispatch', 'settle', stale['dispatch'], '--authorized', '--never-launched', '--reason', 'Obsolete')
        self.gate(current)
        self.check('light', [current])

    def test_historical_reviewer_original_can_still_be_reconciled(self):
        old = self.review('architecture', approve=False)
        original = self.publish(Path(old['path']), 'fresh-b', self.final[1], reserve=True, accept=False)
        current = self.review('architecture', number=3, approve=False)
        self.factory('dispatch', 'prepare', current['path'], 'fresh-b', '--assignment', 'new', '--attempt', '1',
                     '--body', self.root / 'body.md', status=1, violation='outcome_missing')
        self.factory('handoff', 'accept', old['path'], 'fresh-b-1', '1', '--writer', metadata(original)['writer'],
                     '--digest', digest(original))
        self.approve_round(current['path'], self.final[1], reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.gate(current)

    def test_frozen_review_rejects_assignment_reservation_and_late_acceptance(self):
        architecture = self.review('architecture')
        producer = Path(self.factory('round', 'create', self.record, 'tests', '3', '--decision', 'Tests',
                                     '--binding', 'a' * 64)['round'])
        late = self.publish(producer, 'author', self.final[1], accept=False)
        original = self.publish(producer, 'author', self.final[1], attempt=2)
        self.originals['tests', 'ticket'] = [original]
        inputs = {**self.final[0], 'proof': self.baseline_proof(self.final[1])}
        path = self.bound_review('tests', 'ticket', 4, 'full', inputs, [original])
        old = {'path': str(path), 'binding': metadata(path)['binding']}
        pending = self.publish(path, 'fresh-b', self.final[1], accept=False)
        prepare = ('dispatch', 'prepare', path, 'fresh-b', '--body', self.root / 'body.md')
        prepared = self.factory(*prepare, '--assignment', 'pending', '--attempt', '2')
        self.approve_round(path, self.final[1], attempt=3)
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction')
        tests = self.review('tests', number=3, role='fixer', inputs=self.corrected('matrix'))
        self.rerun('after-frozen')
        rounds = [architecture, tests, self.review('code')]
        flags = dict(test_correction=True, superseded_rounds=[{'path': old['path'], 'binding': old['binding']}])
        self.check('full', rounds, **flags)
        producer_before = producer.read_bytes()
        self.factory('dispatch', 'prepare', producer, 'fixer', '--assignment', 'late-fix', '--attempt', '1',
                     '--body', self.root / 'body.md', status=1, violation='invalid_route')
        dispatch = late.with_name('dispatch.md')
        self.factory('dispatch', 'inspect', dispatch, status=1, violation='invalid_route')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='invalid_route')
        self.factory('handoff', 'accept', producer, 'author-1', '1', '--writer', metadata(late)['writer'],
                     '--digest', digest(late), status=1, violation='invalid_route')
        self.assertEqual(producer.read_bytes(), producer_before)
        self.factory('review', 'check', path, '--binding', old['binding'])
        before = path.read_bytes()
        self.factory(*prepare, '--assignment', 'late', '--attempt', '4', status=1, violation='invalid_route')
        self.factory('dispatch', 'inspect', prepared['dispatch'], status=1, violation='invalid_route')
        self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'],
                     status=1, violation='invalid_route')
        self.assertFalse(Path(prepared['dispatch'] + '.launch.json').exists())
        self.factory('handoff', 'accept', path, 'fresh-b-1', '1', '--writer', metadata(pending)['writer'],
                     '--digest', digest(pending), status=1, violation='invalid_route')
        self.assertEqual(path.read_bytes(), before)
        self.factory('run', 'resume-check', self.record)
        self.gate(rounds[-1])
        self.check('full', rounds, publish=False, **flags)
        fields = metadata(path)
        fields['assignments'][0]['outcome_sha256'] = digest(pending)
        path.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_round')
        self.gate(rounds[-1], 1)
        self.check('full', rounds, publish=False, status=1, **flags)

    def test_early_accepted_implementation_cannot_be_reviewed_retroactively(self):
        a, t = self.review('architecture'), self.review('tests')
        c = self.review('code', reserve=True)
        self.check('full', [a, t, c])
        brief = self.delivery / 'ticket-run.md'
        fields = metadata(brief)
        producer = str(self.originals['tests', 'ticket'][0].parents[2] / 'round.md')
        links = fields['rounds']
        links.remove(producer)
        links.insert(links.index(a['path']), producer)
        original = brief.read_bytes()
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('run', 'resume-check', self.record, status=1)
        self.factory('review', 'check', t['path'], '--binding', t['binding'], status=1)
        self.gate(c, 1)
        self.check('full', [a, t, c], publish=False, status=1)
        brief.write_bytes(original)
        fields = metadata(brief)
        # Reconstruct the reviewed legacy order, keeping all accepted originals and digests.
        links = fields['rounds']
        producer = str(self.originals['code', 'ticket'][0].parents[2] / 'round.md')
        links.remove(producer)
        links.insert(links.index(a['path']) + 1, producer)
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.gate(c, 1)
        self.check('full', [a, t, c], publish=False, status=1)

    def test_only_verified_never_launched_producer_can_review(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        producer = self.factory('round', 'create', self.record, 'final', '1', '--mode', 'light',
                                '--decision', 'Implement', '--binding', 'a' * 64)['round']
        writers = []
        for attempt, assignment in enumerate(('never-launched', 'exited'), 1):
            d = self.factory('dispatch', 'prepare', producer, 'author', '--assignment', assignment,
                             '--attempt', str(attempt), '--body', self.root / 'summary')
            writers.append(d['writer'])
            if assignment == 'exited':
                self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'])
            self.factory('dispatch', 'settle', d['dispatch'], '--authorized', '--reason', 'Verified inactive',
                         *(['--never-launched'] if assignment != 'exited' else []))
        never_launched, exited = writers
        final = self.review('final', mode='light', reserve=True, approve=False)
        implementer = metadata(self.originals['final', 'ticket'][-1])['writer']
        # The factory never names a reviewer after a producer (ADR-044); one an earlier release prepared is refused.
        review = ('dispatch', 'prepare', final['path'], 'independent', '--assignment', 'review',
                  '--attempt', '1', '--body', self.root / 'summary')
        for writer in (exited, implementer):
            self.prepare_named(review, writer, status=1, violation='review_independence')
        # Only the name of a producer that verifiably never launched is free to review.
        self.approve_round(final['path'], self.final[1], reserve=True, legacy_writer=never_launched)
        self.assertEqual(self.gate(final)['producer_writers'], sorted([exited, implementer]))
        self.factory('run', 'resume-check', self.record)
        self.check('light', [final], replay_required=False)
        self.done(ticket, 0)

    def test_rejected_claim_preserved_through_replacement_and_closure(self):
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Local', '--replay-required')
        producer = Path(self.factory('round', 'create', self.record, 'final', '1', '--mode', 'light',
                                     '--decision', 'Implement', '--binding', 'a' * 64)['round'])
        invalid = self.publish(producer, 'author', None, reserve=True, accept=False)
        self.factory('dispatch', 'settle', invalid.with_name('dispatch.md'), '--authorized', '--reason', 'Exited')
        valid = self.publish(producer, 'author', self.final[1], attempt=2, reserve=True, accept=False)
        self.factory('dispatch', 'settle', valid.with_name('dispatch.md'), '--authorized', '--reason', 'Exited', status=1)
        self.factory('handoff', 'accept', producer, 'author-2', '2', '--writer', metadata(valid)['writer'],
                     '--digest', digest(valid))
        review = self.bound_review('final', 'ticket', 2, 'light', self.final[0], [valid])
        self.approve_round(review, self.final[1], reserve=True)
        final = dict(path=str(review), manifest=metadata(review)['manifest'], binding=metadata(review)['binding'],
                     revision=self.head)
        self.gate(final)
        self.check('light', [final])
        invalid.unlink()
        self.gate(final, 1)
        self.check('light', [final], publish=False, status=1)

    def test_historical_manifest_and_superseded_attempt_evidence_remain_bound(self):
        extra = self.retain('reviewer.log', 'Reviewer observation')
        inputs = {**self.final[0], 'evidence': [self.final[1], extra]}
        old = self.review('final', mode='light', inputs=(inputs, extra))
        self.gate(old)
        current = self.review('final', mode='light', number=3)
        path = Path(current['path'])
        attempt = self.retain('attempt.log', 'Rejected earlier candidate')
        self.publish(path, 'independent', attempt, attempt=2, verdict='REQUEST_CHANGES')
        self.publish(path, 'independent', self.final[1], attempt=3)
        self.check('light', [current])
        self.factory('run', 'resume-check', self.record)
        for original in (self.delivery / extra['path'], Path(old['manifest']), self.delivery / attempt['path']):
            with self.subTest(original=original):
                raw = original.read_bytes()
                original.write_bytes(b'{}')
                self.factory('run', 'resume-check', self.record, status=1)
                self.gate(current, 1)
                self.check('light', [current], publish=False, status=1)
                original.write_bytes(raw)
        self.check('light', [current], publish=False)

    def test_superseded_accepted_verdicts_remain_immutable_with_or_without_claim(self):
        light = self.review('final', mode='light')
        path = Path(light['path'])
        first = Path(metadata(path)['assignments'][0]['outcome'])
        second = self.publish(path, 'independent', self.final[1], attempt=2, reserve=True)
        self.publish(path, 'independent', self.final[1], attempt=3)
        self.check('light', [light])
        for old in (first, second):
            original = old.read_bytes()
            old.write_text('lost')
            self.factory('run', 'resume-check', self.record, status=1)
            self.factory('review', 'check', path, '--binding', light['binding'], status=1)
            self.gate(light, 1)
            self.check('light', [light], publish=False, status=1)
            old.write_bytes(original)
        self.check('light', [light], publish=False)
