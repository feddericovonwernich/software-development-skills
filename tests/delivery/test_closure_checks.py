"""Closure preparation and checks: approved rounds, proof, reports, documentation and gate order."""
import json
from pathlib import Path

import yaml

from support.closure import ClosureFixture
from support.handoff import digest, metadata


class ClosureCheckTest(ClosureFixture):
    def test_prepare_uses_approved_rounds_and_requires_explicit_evidence(self):
        final = self.review('final', mode='light')
        self.factory('review', 'check', final['path'], '--binding', 'not-a-digest', status=1, violation='invalid_binding')
        flags = ('--baseline', 'red')
        self.prepare_closure(self.checks[:-1], *flags, status=1)
        self.prepare_closure(self.checks, status=1)
        self.assertFalse((self.delivery / 'final-verification-report.md').exists())
        prepared = self.prepare_closure(self.checks, *flags)
        self.assertEqual(prepared, self.prepare_closure(self.checks, *flags))
        narrative = self.root / 'verification-narrative.md'
        narrative.write_text('A different account of the same checks.')
        self.factory('closure', 'prepare', self.record, '--body', narrative, *flags,
                     *(arg for check in self.checks for arg in ('--passed', check['name'], check['evidence'])),
                     status=1, violation='original_mismatch')
        checked = self.factory('closure', 'check', prepared['manifest'])
        self.assertEqual(checked['ticket'], 'DEM-T-001')
        self.assertEqual(checked['rounds'][0]['binding'], final['binding'])
        self.assertEqual(checked['checks'], self.checks)
        self.assertEqual(checked['report_sha256'], digest(Path(prepared['report'])))
        self.commit_summary('Changed after approval\n')
        self.prepare_closure(self.checks, *flags, status=1)

    def test_documentation_requires_current_implementation_before_work_and_done(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present',
                     '--docs-required', '--reason', 'Operator policy')
        body = self.root / 'docs-task.md'
        body.write_text('Document zero-count behavior for operators.')
        def prepare(number, role, status):
            path = self.factory('round', 'create', self.record, 'documentation', str(number),
                                '--decision', 'Operator policy', '--binding', 'a' * 64)['round']
            return self.factory('dispatch', 'prepare', path, role, '--assignment', f'docs-{number}',
                                '--attempt', '1', '--body', body, status=status)
        prepare(1, 'author', 1)
        rounds = [self.review(g) for g in ('architecture', 'tests')]
        prepare(2, 'fixer', 1)
        code = self.review('code')
        rounds.append(code)
        pending = prepare(3, 'fixer', 0)
        self.factory('dispatch', 'inspect', pending['dispatch'])
        self.publish(Path(code['path']), 'fresh-b', self.final[1], attempt=2)
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'], status=1)
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--never-launched', '--reason', 'Stale')
        docs = self.review('documentation', number=3, reserve=True)
        original = self.originals['documentation', 'ticket'][0]
        self.assertEqual(metadata(original)['approved_inputs'][code['path']]['binding'], code['binding'])
        self.publish(Path(code['path']), 'contextual-a', self.final[1], attempt=2)
        self.gate(docs, 1)
        self.bound_review('documentation', 'ticket', 7, 'full', self.final[0], [original], violation='invalid_gate')
        self.check('full', [*rounds, docs], replay_required=False, docs_required=True, status=1)
        self.done(ticket, 1)
        fixed = self.review('documentation', number=5, role='fixer', reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.check('full', [*rounds, fixed], replay_required=False, docs_required=True)
        self.done(ticket, 0)

    def test_whole_ticket_proof_and_implementation_must_agree(self):
        architecture = self.review('architecture')
        proof = self.baseline_proof(self.final[1])
        unproved = [{**self.final[0], 'proof': {**proof, **change}} for change in (
            {'baseline_setup_status': 'failed', 'baseline_status': 'not_run'}, {'baseline': 'not_applicable'},
            {'baseline_evidence': self.requirements['path']}, {'baseline_status': 'failed'})]
        self.review('tests', inputs=(unproved[0], self.final[1]), violation='review_preflight')
        for inputs in unproved[1:]:
            self.bound_review('tests', 'ticket', 4, 'full', inputs, self.originals['tests', 'ticket'],
                              violation='review_preflight')
        self.code_dispatch(2, status=1)
        inputs = {**self.final[0], 'proof': {**proof, 'baseline': 'existing'}, 'baseline_revision': self.first}
        tests = self.review('tests', number=6, inputs=(inputs, self.final[1]))
        self.gate(tests)
        wrong = self.review('code', number=4, reserve=True)
        self.gate(wrong, 1)
        self.check('full', [architecture, tests, wrong], status=1)
        bound = {**self.final[0], 'baseline_revision': self.first}
        stale = self.review('code', number=5, inputs=(bound, self.final[1]))
        checks = [{**c, 'revision': self.first} if c['name'] == 'baseline' else c for c in self.checks]
        self.check('full', [architecture, tests, stale], baseline_revision=self.first, baseline='existing',
                   checks=checks, status=1)
        evidence = self.retain('existing.log', f'{self.first} baseline: nonempty counts passed\n'
                                               f'{self.head} setup, behavior and replay passed\n')
        bound = {**bound, 'evidence': [evidence]}
        existing = {**self.baseline_proof(evidence), 'baseline': 'existing'}
        tests = self.review('tests', number=7, inputs=({**bound, 'proof': existing}, evidence))
        self.gate(tests)
        correct = self.review('code', number=6, inputs=(bound, evidence))
        checks = [{**c, 'evidence': evidence['path']} for c in checks]
        self.check('full', [architecture, tests, correct], baseline_revision=self.first, checks=checks, status=1)
        self.check('full', [architecture, tests, correct], baseline_revision=self.first, baseline='existing', checks=checks)

    def test_gates_and_renewals_require_current_approvals(self):
        self.bound_review('code', 'ticket', 2, 'full', self.final[0], [], violation='unaccepted_handoff')
        architecture = self.review('architecture', approve=False)
        route = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Contract contradiction')
        self.factory(*route, '--architecture-drift', status=1)
        self.approve_round(architecture['path'], self.final[1])
        self.gate(architecture)
        rejected = self.review('architecture', number=3, verdict='REQUEST_CHANGES')
        self.gate(architecture, 1)
        self.gate(rejected, 1)
        self.gate(self.review('architecture', number=4, role='fixer'))
        self.review('tests', verdict='REQUEST_CHANGES')
        self.factory(*route, '--test-correction', status=1)
        self.assertEqual(metadata(self.delivery / 'ticket-run.md')['renewals'], [])
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Isolate preserved work')
        self.gate(self.review('tests', 'plan'))
        self.matrix_dispatch(1, scope='slice-02', status=1)

    def test_reports_their_attachments_and_producer_originals_remain_required(self):
        attachment = self.retain('blocked.log', 'Missing prerequisite')
        # A standalone run links its blocked worker outcome and still renews: it has no managed handoff (#179).
        self.report(status='BLOCKED', evidence=[attachment], outcome='final/round-01/author/attempt-01/outcome.md')
        self.assertEqual(self.factory('run', 'resume-check', self.record)['report']['status'], 'BLOCKED')
        final = self.review('final', mode='light')
        self.check('light', [final], publish=False, status=1)
        self.check('light', [final])
        self.assertEqual(self.factory('run', 'resume-check', self.record)['report']['status'], 'COMPLETE')
        original = self.originals['final', 'ticket'][0]
        attached = self.delivery / attachment['path']
        for path, code in ((self.delivery / 'final-verification-report.md', None),
                           (self.delivery / 'final-verification-report-02.md', None), (original, None),
                           (original.with_name('dispatch.md'), None), (attached, 'invalid_evidence')):
            raw = path.read_bytes()
            for state in ('changed', 'missing'):
                with self.subTest(path=path.name, state=state):
                    if state == 'missing':
                        path.unlink()
                    else:
                        path.write_bytes(raw + b'changed')
                    self.factory('closure', 'check', self.root / 'closure.json', status=1, violation=code)
                    self.factory('run', 'resume-check', self.record, status=1, violation=code)
            path.write_bytes(raw)
        self.factory('closure', 'check', self.root / 'closure.json')

    def test_head_change_cannot_relabel_old_approval_or_binding_revision(self):
        final = self.review('final', mode='light')
        previous_binding = final['binding']
        self.check('light', [final, final], status=1)
        self.head = self.commit_summary('Changed after final review\\n')
        relabelled = {**final, 'revision': self.head}
        checks = [{**check, 'revision': self.base if check['name'] == 'baseline' else self.head}
                  for check in self.checks]

        self.check('light', [relabelled], checks=checks, status=1)

        manifest = Path(final['manifest'])
        inputs = json.loads(manifest.read_text())
        inputs['revision'] = self.head
        manifest.write_text(json.dumps(inputs))
        new_binding = self.factory('binding', 'inspect', self.record, manifest)['binding']
        self.assertNotEqual(new_binding, previous_binding)
        relabelled['binding'] = new_binding
        self.check('light', [relabelled], checks=checks, status=1)

    def test_required_documentation_is_approved_and_matches_the_checkout(self):
        rounds = [self.review(g) for g in ('architecture', 'tests', 'code')]
        self.check('full', rounds, replay_required=False, status=1)
        self.factory('run', 'route', self.record, '--mode', 'full', '--docs-required', '--reason', 'Operator policy')
        self.check('full', rounds, status=1)
        rejected = self.review('documentation', verdict='REQUEST_CHANGES')
        self.gate(rejected, 1)
        self.check('full', rounds, status=1)
        self.check('full', [*rounds, rejected], docs_required=True, status=1)
        # Documentation outside the reviewed commit is bound as a snapshot of the checkout.
        doc = self.root / 'manual.md'
        doc.write_text('approved')
        art = self.retain('manual-copy', 'approved')
        inputs = {**self.final[0], 'artifact': [art], 'technical_artifact': art['path'],
                  'snapshot': {'manual.md': {'mode': '100644', 'artifact': art['path']}}}
        del inputs['revision']
        rounds.append(self.review('documentation', number=3, role='fixer', inputs=(inputs, self.final[1])))
        self.check('full', rounds, docs_required=True)
        doc.write_text('different')
        self.check('full', rounds, docs_required=True, publish=False, status=1)
        doc.write_text('approved')
        doc.chmod(0o755)
        self.check('full', rounds, docs_required=True, publish=False, status=1)
        doc.unlink()
        self.check('full', rounds, docs_required=True, publish=False, status=1)

    def test_round_order_rejected_before_publication_and_on_resume(self):
        # Agreement between review, checks and manifest is not enough: the baseline must be a real commit.
        unknown = 'b' * 40
        inputs, log = self.final
        first = self.review('final', mode='light', inputs=(dict(inputs, baseline_revision=unknown), log))
        checks = [dict(c, revision=unknown) if c['name'] == 'baseline' else c for c in self.checks]
        self.check('light', [first], baseline_revision=unknown, checks=checks, status=1)
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        self.factory('round', 'create', self.record, 'final', '2', '--mode', 'light',
                     '--decision', 'Late insertion', '--binding', 'a' * 64, status=1, violation='invalid_round')
        self.assertFalse((self.delivery / 'final/round-02/round.md').exists())
        self.assertEqual(brief.read_bytes(), before)
        self.factory('run', 'resume-check', self.record)
        self.gate(self.review('final', mode='light', number=3))
        fields = metadata(brief)
        links = fields['rounds']
        index = links.index(first['path'])
        links[index - 1], links[index] = links[index], links[index - 1]
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_round')

    def test_invalid_prerequisites_are_classified_throughout_delivery(self):
        a, t, c = rounds = [self.review(g) for g in ('architecture', 'tests', 'code')]
        self.check('full', rounds)
        path = Path(t['path'])
        fields = metadata(path)
        ref = fields['prerequisites'][a['path']]
        for invalid in (None, [], {}, {c['path']: ref}, {a['path']: None},
                        {a['path']: {**ref, 'binding': None}}, {a['path']: {**ref, 'binding': '0' * 64}},
                        {a['path']: {**ref, 'verdicts': None}}, {a['path']: {**ref, 'verdicts': [False]}},
                        {a['path']: {**ref, 'verdicts': ['0' * 64]}},
                        {a['path']: {**ref, 'verdicts': ref['verdicts'][::-1]}}):
            with self.subTest(prerequisites=invalid):
                fields['prerequisites'] = invalid
                path.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
                for command in [('run', 'resume-check', self.record),
                                ('gate', 'check', c['path'], '--binding', c['binding']),
                                ('closure', 'check', self.root / 'closure.json')]:
                    self.factory(*command, status=1, violation='invalid_round')
