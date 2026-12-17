"""Test correction and protection: approved tests stay protected until a correction replaces them."""
import json
from pathlib import Path

import yaml

from support.closure import ClosureFixture
from support.handoff import digest, metadata


class ClosureCorrectionTest(ClosureFixture):
    def test_first_review_requires_a_correction_target(self):
        for gate, scope, mode in [('final', 'ticket', 'light'), ('architecture', 'ticket', 'full'),
                                  ('tests', 'ticket', 'full'), ('tests', 'plan', 'full'),
                                  ('tests', 'slice-01', 'full')]:
            with self.subTest(gate=gate, scope=scope):
                if scope == 'plan':
                    self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Isolate', '--staged')
                valid = self.review(gate, scope, mode=mode)
                inputs = json.loads(Path(valid['manifest']).read_text())
                del inputs['technical_artifact']
                brief = self.delivery / 'ticket-run.md'
                before = brief.read_bytes()
                self.bound_review(gate, scope, 5, mode, inputs, self.originals[gate, scope], violation='invalid_gate')
                self.assertEqual(brief.read_bytes(), before)
                self.gate(self.review(gate, scope, mode=mode, number=4))

    def test_appending_logs_or_requirements_is_not_a_technical_correction(self):
        self.review('architecture')
        self.review('tests')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad test', '--test-correction')
        rerun = self.retain('again.log', 'Re-executed baseline; expected failure')
        inputs = {**self.final[0], 'artifact': [*self.final[0]['artifact'], rerun], 'evidence': [rerun]}
        self.gate(self.review('tests', number=3, role='fixer', inputs=(inputs, rerun)), 1)
        self.code_dispatch(1, status=1)
        for item in (rerun, self.requirements):
            manifest = self.delivery / 'invalid.json'
            manifest.write_text(json.dumps({**inputs, 'artifact': [item], 'technical_artifact': item['path']}))
            self.factory('binding', 'inspect', self.record, manifest, status=1, violation='invalid_manifest')

    def test_light_approved_tests_cannot_be_replaced_by_ordinary_fixer(self):
        self.light_test_change('APPROVED')

    def test_light_rejected_tests_need_independent_fix_and_baseline_before_done(self):
        self.light_test_change('REQUEST_CHANGES')

    def test_legacy_undesignated_rejection_cannot_hide_test_replacement(self):
        self.light_test_change('REQUEST_CHANGES', legacy=True)

    def test_corrected_rejected_light_tests_keep_baseline_but_need_current_green(self):
        self.correct_then_implement(False)

    def test_approved_light_tests_remain_protected_after_implementation_rejection(self):
        self.correct_then_implement(True)

    def test_full_and_staged_test_replacements_require_correction(self):
        self.review('architecture')
        self.review('tests')
        self.review('tests', number=3, role='fixer', inputs=self.corrected('undeclared'), violation='invalid_gate')
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Isolate work')
        self.review('tests', 'plan')
        scope = 'slice-01'
        self.review('tests', scope, inputs=self.bind('initial', self.base, 'Expected failure'), verdict='REQUEST_CHANGES')
        fixed = self.review('tests', scope, number=3, role='fixer', inputs=self.corrected('first', self.base))
        self.gate(fixed)
        self.review('tests', scope, number=4, role='fixer', inputs=self.corrected('second', self.base),
                    violation='invalid_gate')

    def test_reports_straddling_correction_at_same_round_boundary(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-001')
        architecture = self.review('architecture')
        tests = self.review('tests')
        brief = self.delivery / 'ticket-run.md'
        prior = brief.read_bytes()
        old = self.retain('before.log', 'Original assertion failed against predecessor')
        self.report(status='BLOCKED', evidence=[old])
        linked = brief.read_bytes()
        route = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction')
        # An interrupted publication must not move to the far side of the renewal.
        brief.write_bytes(prior)
        self.factory(*route, status=1, violation='invalid_report')
        self.factory('artifact', 'publish', self.record, 'final-verification-report.md',
                     '--fields', self.root / 'report.json', '--body', self.root / 'verification.md')
        self.assertEqual(brief.read_bytes(), linked)
        event, = self.factory(*route)['renewals']
        fixed, fresh = self.corrected('new-assertion')
        self.report(status='BLOCKED', evidence=[fresh], checks=[
            dict(name='baseline', revision=self.base, status='passed', evidence=fresh['path'])])
        self.assertEqual([r['after_rounds'] for r in metadata(brief)['reports']], [event['after_rounds']] * 2)
        self.assertEqual(event['after_reports'], 1)
        self.factory('run', 'resume-check', self.record)
        stale = self.review('tests', number=3, role='fixer', inputs=({**fixed, 'evidence': [old]}, old))
        self.gate(stale, 1)
        self.code_dispatch(1, status=1)
        repaired = self.review('tests', number=4, role='fixer', inputs=(fixed, fresh))
        self.gate(repaired)
        saved = brief.read_bytes()
        for value in (None, True, 3):
            fields = metadata(brief)
            if value is None:
                del fields['renewals'][0]['after_reports']
            else:
                fields['renewals'][0]['after_reports'] = value
            brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
            self.gate(repaired, 1)
            if value is not None:
                self.factory('run', 'resume-check', self.record, status=1, violation='invalid_route')
            brief.write_bytes(saved)
        self.rerun('after-test-fix')
        self.final[0]['evidence'].append(fresh)
        code = self.review('code')
        self.checks[0]['evidence'] = fresh['path']
        replay = dict(name='replay', revision=self.head, status='passed', evidence=self.final[1]['path'])
        self.check('full', [architecture, repaired, code], test_correction=True, checks=[*self.checks, replay],
                   superseded_rounds=[dict(path=tests['path'], binding=tests['binding'])])
        self.done(ticket, 0)

    def test_full_correction_rejects_evidence_from_intervening_attempt(self):
        self.review('architecture')
        self.review('tests')
        orphan = self.retain('prior-attempt.log', 'Pre-correction observation omitted from the review')
        producer = Path(self.factory('round', 'create', self.record, 'tests', '5', '--decision', 'Recheck',
                                     '--binding', 'a' * 64)['round'])
        originals = self.originals['tests', 'ticket']
        originals.append(self.publish(producer, 'author', orphan, writer='tests-author'))
        originals.append(self.publish(producer, 'author', self.final[1], writer='tests-author', attempt=2))
        inputs = {**self.final[0], 'proof': self.baseline_proof(self.final[1])}
        rejected = self.bound_review('tests', 'ticket', 6, 'full', inputs, originals)
        self.approve_round(rejected, self.final[1], verdict='REQUEST_CHANGES')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction')
        fixed, log = self.corrected('after-rejection')
        stale = self.retain('reused.log', (self.delivery / orphan['path']).read_text())
        bad = self.review('tests', number=4, role='fixer', inputs=({**fixed, 'evidence': [stale]}, stale))
        self.gate(bad, 1)
        self.code_dispatch(1, status=1)
        self.gate(self.review('tests', number=5, role='fixer', inputs=(fixed, log)))

    def test_light_repackaging_with_fresh_log_cannot_close(self):
        old = self.review('final', mode='light')
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Bad test', '--test-correction')
        rerun = self.retain('again.log', 'Baseline and GREEN repeated')
        inputs = {**self.final[0], 'artifact': [*self.final[0]['artifact'], self.requirements], 'evidence': [rerun]}
        final = self.review('final', mode='light', number=3, role='fixer', inputs=(inputs, rerun))
        self.gate(final, 1)
        self.check('light', [final], status=1, test_correction=True,
                   checks=[{**c, 'evidence': rerun['path']} for c in self.checks],
                   superseded_rounds=[{'path': old['path'], 'binding': old['binding']}])

    def test_unchanged_correction_blocks_gate_production_and_staged_switch(self):
        self.review('architecture')
        old = self.review('tests')
        route = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion')
        self.factory(*route, '--test-correction')
        path = self.bound_review('tests', 'ticket', 5, 'full', json.loads(Path(old['manifest']).read_text()),
                                 self.originals['tests', 'ticket'])
        self.approve_round(path, self.final[1])
        self.assertEqual(metadata(path)['binding'], old['binding'])
        self.factory('review', 'check', path, '--binding', old['binding'])
        self.factory('gate', 'check', path, '--binding', old['binding'], status=1, violation='invalid_gate')
        self.code_dispatch(1, status=1)

        # Reconstruct a dispatch prepared by the previous CLI on the identical replacement.
        brief = self.delivery / 'ticket-run.md'
        fields = metadata(brief)
        renewals = fields.pop('renewals')
        fields['renewals'] = []
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        d = self.code_dispatch(2)
        fields = metadata(brief)
        fields['renewals'] = renewals
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        before = brief.read_bytes()
        self.factory('dispatch', 'inspect', d['dispatch'], status=1, violation='invalid_gate')
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1, violation='invalid_gate')
        self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())
        self.factory(*route, '--staged', status=1, violation='invalid_gate')
        self.assertEqual(brief.read_bytes(), before)
        self.gate(self.review('tests', number=4, role='fixer', inputs=self.corrected('matrix')))

    def test_repackaging_is_not_a_test_correction_or_a_new_baseline(self):
        architecture, old = self.review('architecture'), self.review('tests')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction')
        copy = self.retain('copy.txt', (self.delivery / self.requirements['path']).read_text())
        inputs = json.loads(Path(old['manifest']).read_text())
        inputs['requirements'] = [copy]
        path = self.bound_review('tests', 'ticket', 5, 'full', inputs, self.originals['tests', 'ticket'])
        self.approve_round(path, self.final[1])
        self.assertNotEqual(metadata(path)['binding'], old['binding'])
        self.factory('gate', 'check', path, '--binding', metadata(path)['binding'], status=1, violation='invalid_gate')
        self.code_dispatch(1, status=1)
        stale = self.bind('renamed', self.head, (self.delivery / self.final[1]['path']).read_text())
        stale[0]['artifact'] = [self.artifacts[self.first]]
        self.gate(self.review('tests', number=4, role='fixer', inputs=stale), 1)
        unchanged = self.bind('rerun', self.head, 'Fresh log but no changed test')
        self.gate(self.review('tests', number=5, role='fixer', inputs=unchanged), 1)
        wrong_base = self.corrected('wrong-base')
        wrong_base[0]['baseline_revision'] = self.first
        self.gate(self.review('tests', number=6, role='fixer', inputs=wrong_base), 1)
        tests = self.review('tests', number=7, role='fixer', inputs=self.corrected('corrected'))
        self.rerun('after-matrix')
        code = self.review('code', reserve=True)
        flags = dict(test_correction=True, superseded_rounds=[{'path': old['path'], 'binding': old['binding']}])
        self.check('full', [architecture, tests, code], baseline='existing', status=1, **flags)
        self.check('full', [architecture, tests, code], **flags)

    def test_implementer_cannot_fix_tests_after_approval(self):
        architecture, tests = self.review('architecture'), self.review('tests')
        code = self.review('code', writer='impl', inputs=self.bind('old-green', self.head, 'Previous GREEN'))
        self.check('full', [architecture, tests, code], checks=[
            {**c, 'evidence': json.loads(Path(code['manifest']).read_text())['evidence'][0]['path']} for c in self.checks])
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Wrong test', '--test-correction')
        producer = self.factory('round', 'create', self.record, 'tests', '5', '--decision', 'Fix',
                                '--binding', tests['binding'])['round']
        for role in ('author', 'fixer'):
            self.factory('dispatch', 'prepare', producer, role, '--assignment', 'prohibited', '--writer', 'impl',
                         '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='review_independence')
        fixed = self.review('tests', number=4, role='fixer', inputs=self.corrected('independent'), reserve=True)
        self.rerun('after-independent')
        green = self.review('code', number=3, writer='impl')
        self.check('full', [architecture, fixed, green], test_correction=True,
                   superseded_rounds=[{'path': r['path'], 'binding': r['binding']} for r in (tests, code)])
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        prepared = self.prepare_closure(self.checks)
        brief.write_bytes(before)
        self.assertEqual(self.prepare_closure(self.checks), prepared)
        checked = self.factory('closure', 'check', prepared['manifest'])
        self.assertEqual(checked['rounds'][-1]['binding'], green['binding'])

    def test_rejecting_reviewer_cannot_fix_even_with_a_new_review_seat(self):
        rejected = self.review('final', mode='light', verdict='REQUEST_CHANGES')
        producer = Path(self.factory('round', 'create', self.record, 'final', '5', '--mode', 'light',
                                     '--decision', 'Fix', '--binding', rejected['binding'])['round'])
        self.factory('dispatch', 'prepare', producer, 'fixer', '--assignment', 'self', '--writer', 'worker-independent',
                     '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='review_independence')
        # Reconstruct a legacy dispatch while its round is current, without the rejection in view.
        empty = producer.read_bytes()
        prior = Path(rejected['path'])
        raw = prior.read_bytes()
        ledger = metadata(prior)
        ledger['assignments'] = []
        hidden = '---\n' + yaml.safe_dump(ledger) + '---\n'
        prior.write_text(hidden)
        late = self.publish(producer, 'fixer', self.final[1], writer='worker-independent', accept=False)
        prior.write_bytes(raw)
        dispatch = late.with_name('dispatch.md')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='review_independence')

        # Restore the hidden assignment only after a different fixer and reviewer have passed.
        legacy = producer.read_bytes()
        producer.write_bytes(empty)
        fixed = self.review('final', mode='light', number=4, role='fixer', writer='other', approve=False)
        self.publish(Path(fixed['path']), 'independent', self.final[1], writer='new-reviewer')
        self.check('light', [fixed])
        producer.write_bytes(legacy)
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='dispatch_stale')
        accept = ('handoff', 'accept', producer, 'fixer-1', '1', '--writer', 'worker-independent', '--digest', digest(late))
        self.factory(*accept, status=1, violation='review_independence')
        prior.write_text(hidden)
        self.factory(*accept)
        prior.write_bytes(raw)
        originals = self.originals['final', 'ticket']
        self.bound_review('final', 'ticket', 9, 'light', self.final[0], [originals[0], late, originals[1]],
                          violation='review_independence')
        self.gate(fixed, 1)

    def test_unchanged_architecture_drift_cannot_advance(self):
        old = self.review('architecture')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Drift', '--architecture-drift')
        path = self.bound_review('architecture', 'ticket', 5, 'full', json.loads(Path(old['manifest']).read_text()),
                                 self.originals['architecture', 'ticket'])
        self.approve_round(path, self.final[1])
        self.factory('gate', 'check', path, '--binding', old['binding'], status=1, violation='invalid_gate')

    def test_corrected_light_escalation_and_malformed_history(self):
        light = self.review('final', mode='light')
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Bad assertion', '--test-correction')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'More risk', status=1)
        flags = dict(test_correction=True, superseded_rounds=[{'path': light['path'], 'binding': light['binding']}])
        same = self.bound_review('final', 'ticket', 5, 'light', self.final[0], self.originals['final', 'ticket'])
        self.approve_round(same, self.final[1])
        self.assertEqual(metadata(same)['binding'], light['binding'])
        self.check('light', [{**light, 'path': str(same), 'manifest': metadata(same)['manifest']}], status=1, **flags)
        fresh = self.corrected('light')
        fresh[0]['evidence'].append(self.final[1])
        fixed = self.review('final', mode='light', number=4, role='fixer', inputs=fresh)
        self.check('light', [fixed], status=1, **flags)
        self.check('light', [fixed], checks=[{**c, 'evidence': fresh[1]['path']} for c in self.checks], **flags)
        rounds = [self.review(g) for g in ('architecture', 'tests', 'code')]
        self.gate(rounds[-1])
        self.check('full', rounds, **flags)
        self.check('full', rounds, test_correction=True, status=1)
        brief = self.delivery / 'ticket-run.md'
        raw = brief.read_bytes()
        for section, key, value in [('routes', 'staged', None), ('routes', 'checklist', 0),
                                    ('routes', 'replacements', []), ('renewals', 'after_rounds', True),
                                    ('renewals', 'decisions', [{}])]:
            with self.subTest(key=key):
                brief.write_bytes(raw)
                fields = metadata(brief)
                if value is None:
                    del fields[section][-1][key]
                else:
                    fields[section][-1][key] = value
                brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
                self.factory('run', 'resume-check', self.record, status=1)
                self.gate(rounds[-1], 1)
                self.check('full', rounds, publish=False, status=1)
        brief.write_bytes(raw)
        fields = metadata(brief)
        fields['routes'][-1]['replacements'][light['path']]['verdicts'] = ['0' * 64]
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.check('full', rounds, status=1, **flags)

    def test_full_drift_and_test_correction_need_current_affected_gates(self):
        old_architecture = self.review('architecture', number=1)
        old_tests = self.review('tests', number=1)
        old_code = self.review('code', number=1, inputs=self.bind('prior', self.head, 'Prior GREEN'))
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Invalid baseline and contract',
                     '--architecture-drift', '--test-correction')
        self.gate(old_architecture, 1)
        architecture = self.review('architecture', role='fixer', inputs=self.corrected('design'))
        tests = self.review('tests', role='fixer', inputs=self.corrected('matrix'))
        self.rerun('after-drift')
        code = self.review('code')
        self.check('full', [tests, code], architecture_drift=True, status=1)
        self.check('full', [architecture, code], test_correction=True, status=1)
        self.check('full', [architecture, tests, code],
                   architecture_drift=True, test_correction=True, status=1)
        superseded = [{'path': item['path'], 'binding': item['binding']}
                      for item in (old_architecture, old_tests, old_code)]
        result = self.check('full', [architecture, tests, code], architecture_drift=True,
                            test_correction=True, superseded_rounds=superseded)
        self.assertEqual({r['gate'] for r in result['rounds']}, {'architecture', 'tests', 'code'})
        self.check('full', [architecture, tests, code], docs_required=True, status=1)
        documentation = self.review('documentation')
        self.check('full', [architecture, tests, code, documentation], docs_required=True, architecture_drift=True,
                   test_correction=True, superseded_rounds=superseded)
        self.review('code', number=3, approve=False)
        self.check('full', [architecture, tests, code], status=1)
