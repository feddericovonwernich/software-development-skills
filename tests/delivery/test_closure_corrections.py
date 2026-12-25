"""Test correction and protection: approved tests stay protected until a correction replaces them."""
import json
from pathlib import Path
import sys

import yaml

from support.closure import ClosureFixture, FACTORY
from support.handoff import digest, metadata

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli.closure import inspect_manifest
from factorylib.core import Failure


class ClosureCorrectionTest(ClosureFixture):
    def undesignated(self, gate, scope, number, mode='full'):
        """A review names the artifact that a later correction must change, or it is not registered."""
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        inputs = json.loads((self.delivery / f'{gate}-{scope}-{number - 1}.json').read_text())
        del inputs['technical_artifact']
        self.bound_review(gate, scope, number, mode, inputs, self.originals[gate, scope], violation='invalid_gate')
        self.assertEqual(brief.read_bytes(), before)

    def test_full_and_staged_test_replacements_require_correction(self):
        self.review('architecture')
        self.undesignated('architecture', 'ticket', 5)
        self.review('tests')
        self.undesignated('tests', 'ticket', 5)
        self.review('tests', number=3, role='fixer', inputs=self.corrected('undeclared'), violation='invalid_gate')
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Isolate work')
        self.review('tests', 'plan')
        self.undesignated('tests', 'plan', 5)
        scope = 'slice-01'
        self.review('tests', scope, inputs=self.bind('initial', self.base, 'Expected failure'), verdict='REQUEST_CHANGES')
        fixed = self.review('tests', scope, number=3, role='fixer', inputs=self.corrected('first', self.base))
        self.gate(fixed)
        self.undesignated('tests', scope, 7)
        self.review('tests', scope, number=4, role='fixer', inputs=self.corrected('second', self.base),
                    violation='invalid_gate')

    def test_light_approved_tests_cannot_be_replaced_by_ordinary_fixer(self):
        self.light_test_change('APPROVED')

    def test_legacy_undesignated_rejected_tests_need_an_independent_fix_and_baseline_before_done(self):
        self.light_test_change('REQUEST_CHANGES', legacy=True)

    def test_corrected_rejected_light_tests_keep_baseline_but_need_current_green(self):
        self.correct_then_implement(False)

    def test_approved_light_tests_remain_protected_after_implementation_rejection(self):
        self.correct_then_implement(True)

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
        self.review('tests', number=3, role='fixer', inputs=({**fixed, 'evidence': [old]}, old),
                    violation='review_preflight')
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

    def test_only_changed_tests_with_a_new_baseline_are_a_correction(self):
        architecture, old = self.review('architecture'), self.review('tests')
        route = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion')
        self.factory(*route, '--test-correction')
        copy = self.retain('copy.txt', (self.delivery / self.requirements['path']).read_text())
        same = json.loads(Path(old['manifest']).read_text())
        for inputs in (same, {**same, 'requirements': [copy]}):
            self.bound_review('tests', 'ticket', 5, 'full', inputs, self.originals['tests', 'ticket'],
                              violation='review_preflight')
        self.code_dispatch(1, status=1)
        self.refuse_former_dispatch(2)
        brief = (self.delivery / 'ticket-run.md').read_bytes()
        self.factory(*route, '--staged', status=1, violation='invalid_gate')
        self.assertEqual((self.delivery / 'ticket-run.md').read_bytes(), brief)

        rerun = self.retain('again.log', 'Re-executed baseline; expected failure')
        appended = {**self.final[0], 'artifact': [*self.final[0]['artifact'], rerun], 'evidence': [rerun]}
        for item in (rerun, self.requirements):
            manifest = self.delivery / 'invalid.json'
            manifest.write_text(json.dumps({**appended, 'artifact': [item], 'technical_artifact': item['path']}))
            self.factory('binding', 'inspect', self.record, manifest, status=1, violation='invalid_manifest')
        stale = self.bind('renamed', self.head, (self.delivery / self.final[1]['path']).read_text())
        stale[0]['artifact'] = [self.artifacts[self.first]]
        unchanged = self.bind('rerun', self.head, 'Fresh log but no changed test')
        wrong_base = self.corrected('wrong-base')
        wrong_base[0]['baseline_revision'] = self.first
        for number, inputs in enumerate(((appended, rerun), stale, unchanged, wrong_base), 3):
            self.review('tests', number=number, role='fixer', inputs=inputs, violation='review_preflight')
        tests = self.review('tests', number=7, role='fixer', inputs=self.corrected('corrected'))
        self.rerun('after-matrix')
        code = self.review('code', reserve=True)
        flags = dict(test_correction=True, superseded_rounds=[{'path': old['path'], 'binding': old['binding']}])
        self.check('full', [architecture, tests, code], baseline='existing', status=1, **flags)
        self.check('full', [architecture, tests, code], **flags)

    def refuse_former_dispatch(self, number):
        """A code dispatch the previous CLI prepared before the correction was declared cannot be launched after it."""
        brief = self.delivery / 'ticket-run.md'
        declared = brief.read_bytes()
        brief.write_text('---\n' + yaml.safe_dump({**metadata(brief), 'renewals': []}) + '---\n')
        former = self.code_dispatch(number)
        brief.write_text('---\n' + yaml.safe_dump({**metadata(brief), 'renewals': yaml.safe_load(
            declared.decode().split('---\n', 2)[1])['renewals']}) + '---\n')
        self.factory('dispatch', 'inspect', former['dispatch'], status=1, violation='invalid_gate')
        self.factory('dispatch', 'reserve', former['dispatch'], '--digest', former['sha256'], status=1,
                     violation='invalid_gate')
        self.assertFalse(Path(former['dispatch'] + '.launch.json').exists())
        self.factory('dispatch', 'settle', former['dispatch'], '--authorized', '--never-launched', '--reason', 'Superseded')

    def test_implementer_cannot_fix_tests_after_approval(self):
        architecture, tests = self.review('architecture'), self.review('tests')
        code = self.review('code', inputs=self.bind('old-green', self.head, 'Previous GREEN'))
        implementer = metadata(self.originals['code', 'ticket'][-1])['writer']
        self.check('full', [architecture, tests, code], checks=[
            {**c, 'evidence': json.loads(Path(code['manifest']).read_text())['evidence'][0]['path']} for c in self.checks])
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Wrong test', '--test-correction')
        producer = self.factory('round', 'create', self.record, 'tests', '5', '--decision', 'Fix',
                                '--binding', tests['binding'])['round']
        # The factory never names the implementer to fix tests (ADR-044); a fix an earlier release prepared is refused.
        for role in ('author', 'fixer'):
            prepare = ('dispatch', 'prepare', producer, role, '--assignment', 'prohibited', '--attempt', '1',
                       '--body', self.root / 'body.md')
            self.prepare_named(prepare, implementer, status=1, violation='review_independence')
        fixed = self.review('tests', number=4, role='fixer', inputs=self.corrected('independent'), reserve=True)
        self.rerun('after-independent')
        green = self.review('code', number=3, legacy_writer=implementer)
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
        reviewer = metadata(Path(rejected['path']))['assignments'][-1]['writer']
        # The factory never names the rejecting reviewer to fix (ADR-044); a fix an earlier release prepared is refused.
        self.prepare_named(('dispatch', 'prepare', producer, 'fixer', '--assignment', 'self', '--attempt', '1',
                            '--body', self.root / 'body.md'), reviewer, status=1, violation='review_independence')
        # Reconstruct a legacy dispatch while its round is current, without the rejection in view.
        empty = producer.read_bytes()
        prior = Path(rejected['path'])
        raw = prior.read_bytes()
        ledger = metadata(prior)
        ledger['assignments'] = []
        hidden = '---\n' + yaml.safe_dump(ledger) + '---\n'
        prior.write_text(hidden)
        late = self.publish(producer, 'fixer', self.final[1], accept=False, legacy_writer=reviewer)
        prior.write_bytes(raw)
        dispatch = late.with_name('dispatch.md')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='review_independence')

        # Restore the hidden assignment only after a different fixer and reviewer have passed.
        legacy = producer.read_bytes()
        producer.write_bytes(empty)
        fixed = self.review('final', mode='light', number=4, role='fixer', approve=False)
        self.publish(Path(fixed['path']), 'independent', self.final[1])
        self.check('light', [fixed])
        producer.write_bytes(legacy)
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='dispatch_stale')
        accept = ('handoff', 'accept', producer, 'fixer-1', '1', '--writer', reviewer, '--digest', digest(late))
        self.factory(*accept, status=1, violation='review_independence')
        prior.write_text(hidden)
        self.factory(*accept)
        prior.write_bytes(raw)
        originals = self.originals['final', 'ticket']
        self.bound_review('final', 'ticket', 9, 'light', self.final[0], [originals[0], late, originals[1]],
                          violation='review_independence')
        self.gate(fixed, 1)

    def test_corrected_light_escalation_and_malformed_history(self):
        light = self.review('final', mode='light')
        self.undesignated('final', 'ticket', 5, 'light')
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Bad assertion', '--test-correction')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'More risk', status=1)
        flags = dict(test_correction=True, superseded_rounds=[{'path': light['path'], 'binding': light['binding']}])
        self.bound_review('final', 'ticket', 5, 'light', self.final[0], self.originals['final', 'ticket'],
                          violation='review_preflight')
        rerun = self.retain('again.log', 'Baseline and GREEN repeated')
        repackaged = {**self.final[0], 'artifact': [*self.final[0]['artifact'], self.requirements], 'evidence': [rerun]}
        self.review('final', mode='light', number=3, role='fixer', inputs=(repackaged, rerun), violation='review_preflight')
        fresh = self.corrected('light')
        fresh[0]['evidence'].append(self.final[1])
        fixed = self.review('final', mode='light', number=4, role='fixer', inputs=fresh)
        self.check('light', [fixed], status=1, **flags)
        self.check('light', [fixed], checks=[{**c, 'evidence': fresh[1]['path']} for c in self.checks], **flags)
        rounds = [self.review(g) for g in ('architecture', 'tests', 'code')]
        self.gate(rounds[-1])
        self.check('full', rounds, **flags)
        brief = self.delivery / 'ticket-run.md'
        raw = brief.read_bytes()
        # Both references carry real verdicts, but neither is the corrected light approval.
        fields = metadata(brief)
        route = fields['routes'][-1]
        route['replacements'][light['path']] = metadata(brief)['renewals'][-1]['decisions'][0]
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        with self.assertRaisesRegex(Failure, 'before escalation'):
            inspect_manifest(self.root / 'closure.json', self.root)
        architecture = rounds[0]['path']
        route['after_rounds'] = len(fields['rounds'])
        approved = metadata(Path(rounds[1]['path']))['prerequisites'][architecture]
        route['replacements'][light['path']] = dict(path=architecture, **approved)
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        with self.assertRaisesRegex(Failure, 'Historical replacement'):
            inspect_manifest(self.root / 'closure.json', self.root)
        brief.write_bytes(raw)
        self.check('full', rounds, test_correction=True, status=1)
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
        self.bound_review('architecture', 'ticket', 3, 'full', json.loads(Path(old_architecture['manifest']).read_text()),
                          self.originals['architecture', 'ticket'], violation='review_preflight')
        architecture = self.review('architecture', role='fixer', inputs=self.corrected('design'))
        tests = self.review('tests', role='fixer', inputs=self.corrected('matrix'))
        self.rerun('after-drift')
        code = self.review('code')
        self.check('full', [tests, code], architecture_drift=True, status=1)
        self.check('full', [architecture, code], test_correction=True, status=1)
        self.check('full', [architecture, tests, code],
                   architecture_drift=True, test_correction=True, status=1)
        # A producer round was never approved: it is not one a correction supersedes.
        producers = [{'path': str(self.originals[g, 'ticket'][0].parents[2] / 'round.md'), 'binding': 'a' * 64}
                     for g in ('architecture', 'tests', 'code')]
        self.check('full', [architecture, tests, code], architecture_drift=True, test_correction=True,
                   superseded_rounds=producers, status=1)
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
