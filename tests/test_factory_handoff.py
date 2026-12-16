import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import yaml

import factory_process
import test_factory_round
from test_factory_cli import FACTORY


def metadata(path):
    return yaml.safe_load(path.read_text().split('---\n', 2)[1])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class HandoffFixture(unittest.TestCase):
    setUp = test_factory_round.FactoryRoundTest.setUp
    factory = test_factory_round.FactoryRoundTest.factory

    def capture_evidence(self, round_file):
        source = self.root / 'check.log'
        source.write_bytes(b'AC1 passed\n')
        destination = round_file.parent / 'evidence/check.log'
        build, revision = 'sha256:' + '1' * 64, '2' * 40
        with patch.dict(os.environ, {'SOFTWARE_FACTORY_BUILD': build, 'SOFTWARE_FACTORY_SOURCE_REVISION': revision}):
            entry = self.factory('evidence', 'capture', self.record, source, destination.relative_to(self.delivery))
        self.assertEqual(entry['sha256'], digest(source))
        self.assertEqual((entry['factoryBuild'], entry['factorySourceRevision']), (build, revision))
        return entry

    def publish(self, round_file, role, evidence, *, attempt=1, writer=None, verdict='APPROVED', accept=True,
                reason=None, reserve=False, prerequisite='ac1'):
        writer = writer or f'worker-{role}'
        assignment = f'{role}-{attempt}'
        body = self.root / 'body.md'
        body.write_text('AC1 verified.\n' if verdict == 'APPROVED' else 'AC1 needs correction.\n')
        source = self.root / 'fields.json'
        reviewer = role in ('independent', 'contextual-a', 'fresh-b')
        product = None
        if not reviewer:
            fields = {'writer': writer, 'status': 'COMPLETE', 'evidence': [evidence] if evidence else []}
            if reason:
                fields['evidence_not_applicable'] = reason
            source.write_text(json.dumps(fields))
            if role in ('author', 'fixer') and metadata(Path(round_file))['gate'] in ('code', 'final'):
                product = self.root / 'summary'
                if hasattr(self, 'base'):
                    candidate = product.read_bytes()
                    before = subprocess.check_output(['git', 'show', f'{self.base}:summary'], cwd=self.root)
                    product.write_bytes(before if before != candidate else b'No count yet\n')
                else:
                    candidate = f'Definite AC1 count for {Path(round_file).parent.name}/{assignment} from {writer}\n'.encode()
        prepared = self.factory('dispatch', 'prepare', round_file, role, '--assignment', assignment,
                                '--attempt', str(attempt), '--writer', writer, '--body', body,
                                '--prerequisite', prerequisite)
        if reserve:
            self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'])
        outcome = Path(prepared['outcome'])
        if product is not None:
            product.write_bytes(candidate)
        if reviewer:
            options = []
            if evidence:
                source.write_text(json.dumps([evidence]))
                options += ['--evidence', source]
            if reason:
                options += ['--evidence-not-applicable', reason]
            self.factory('artifact', 'verdict', prepared['dispatch'], '--verdict', verdict, '--body', body, *options)
        else:
            self.factory('artifact', 'publish', self.record, outcome.relative_to(self.delivery),
                         '--fields', source, '--body', body)
        if accept:
            self.factory('handoff', 'accept', round_file, assignment, str(attempt),
                         '--digest', digest(outcome), '--writer', writer)
        return outcome

    def approve_round(self, round_file, evidence, **options):
        round_file = Path(round_file)
        reviewers = ('independent',) if metadata(round_file)['mode'] == 'light' else ('contextual-a', 'fresh-b')
        return {role: self.publish(round_file, role, evidence, **options) for role in reviewers}

    def bound_review(self, gate, scope, number, mode, inputs, originals, *, checklist=False, violation=None):
        manifest = self.delivery / f'{gate}-{scope}-{number}.json'
        manifest.write_text(json.dumps({**inputs, 'producers': [
            {'path': p.relative_to(self.delivery).as_posix(), 'sha256': digest(p)} for p in originals]}))
        inspected = self.factory('binding', 'inspect', self.record, manifest)
        created = self.factory('round', 'create', self.record, gate, str(number), '--scope', scope, '--mode', mode,
                               '--decision', f'Approve {gate} for {scope}?', '--binding', inspected['binding'],
                               '--manifest', manifest, *(['--checklist'] if checklist else []),
                               status=int(violation is not None), violation=violation)
        if not violation:
            return Path(created['round'])


    def design_inputs(self, producer, evidence):
        source = self.root / 'design.md'
        source.write_text('AC1: show zero for an empty run list.')
        dest = (producer.parent / 'evidence/design.md').relative_to(self.delivery)
        self.factory('evidence', 'capture', self.record, source, dest)
        item = {k: evidence[k] for k in ('path', 'sha256')}
        return {'requirements': [item], 'artifact': [{'path': str(dest), 'sha256': digest(source)}],
                'technical_artifact': str(dest), 'evidence': [item]}

    def review_round(self, gate='final', mode='light', scope='ticket', *, fixer=False, plan=False):
        producer = Path(self.factory('round', 'create', self.record, gate, '2', '--mode', mode, '--scope', scope,
                                     '--decision', 'Produce AC1', '--binding', 'a' * 64)['round'])
        self.evidence = self.capture_evidence(producer)
        originals = [self.publish(producer, 'author', self.evidence)]
        if fixer:
            originals.append(self.publish(producer, 'fixer', self.evidence))
        inputs = self.design_inputs(producer, self.evidence)
        if plan:
            inputs['evidence'] = []
        if scope == 'plan':
            inputs['slices'] = ['slice-01', 'slice-02']
        if gate == 'final':
            inputs['snapshot'] = {'design.md': {'mode': '100644', 'artifact': inputs['technical_artifact']}}
        return self.bound_review(gate, scope, 3, mode, inputs, originals)


class FactoryHandoffTest(HandoffFixture):
    initial_gate = 'final'

    def check_round(self, round_file, *, binding=None, status=0):
        for command in ('review', 'gate'):
            with self.subTest(command=command):
                self.factory(command, 'check', round_file, '--binding', binding or metadata(round_file)['binding'], status=status)

    def test_light_rejects_full_seats_before_dispatch(self):
        self.check_seats(self.review_round(), 'contextual-a', 'fresh-b')

    def test_full_rejects_independent_seat_before_dispatch(self):
        self.check_seats(self.review_round('architecture', 'full'), 'independent')

    def check_seats(self, review, *incompatible):
        before = review.read_bytes()
        for wrong in incompatible:
            dispatch = review.parent / 'review' / wrong / 'attempt-01/dispatch.md'
            self.factory('dispatch', 'prepare', review, wrong, '--assignment', 'wrong', '--attempt', '1',
                         '--writer', 'other', '--body', self.root / 'body.md', status=1, violation='review_seats')
            self.assertFalse(dispatch.exists())
            self.assertEqual(review.read_bytes(), before)
        self.approve_round(review, self.evidence, reserve=True)
        self.check_round(review)

        # Reconstruct a legacy registration from an actual dispatch in the same bound round.
        fields = metadata(review)
        source = fields['assignments'][0]
        dispatch.parent.mkdir(parents=True)
        dispatch.write_text(Path(source['dispatch']).read_text().replace(source['role'], wrong))
        item = metadata(dispatch)
        fields['assignments'].append({**{k: item[k] for k in ('assignment', 'writer', 'role', 'attempt',
                                                             'prerequisite', 'outcome')},
                                      'dispatch': str(dispatch), 'sha256': digest(dispatch)})
        review.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('dispatch', 'inspect', dispatch, status=1, violation='review_seats')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch),
                     status=1, violation='review_seats')
        self.assertFalse(Path(str(dispatch) + '.launch.json').exists())
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Invalid seat')
        self.factory('review', 'check', review, '--binding', fields['binding'], status=1, violation='review_seats')
        self.factory('gate', 'check', review, '--binding', fields['binding'], status=1)

    def test_dispatch_preserves_both_seats_and_rejects_overwrite(self):
        review = self.review_round('architecture', 'full')
        body = self.root / 'instructions.md'
        body.write_text('Check AC1 against the supplied diff.\n')
        originals = {}
        for role in ('contextual-a', 'fresh-b'):
            args = ('dispatch', 'prepare', review, role, '--assignment', f'design-{role}',
                    '--attempt', '1', '--writer', f'reviewer-{role}', '--body', body)
            self.factory(*args)
            attempt = review.parent / 'review' / role / 'attempt-01'
            dispatch = attempt / 'dispatch.md'
            original = dispatch.read_bytes()
            self.assertIn(body.read_bytes().strip(), original)
            self.assertIn(str(attempt / 'verdict.md'), original.decode())
            originals[role] = (args, dispatch, original)
        text = review.read_text()
        body.write_text('Replacement instructions.\n')
        for role, (args, dispatch, original) in originals.items():
            self.assertIn(f'design-{role}', text)
            self.assertIn(digest(dispatch), text)
            self.factory(*args, status=1)
            self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(review.read_text(), text)

    def test_artifact_publish_requires_registered_review_writer_and_is_immutable(self):
        review = self.review_round('architecture', 'full')
        instructions = self.root / 'review.md'
        instructions.write_text('Review the bound artifact.\n')
        prepared = self.factory('dispatch', 'prepare', review, 'contextual-a',
                                '--assignment', 'design-review', '--attempt', '1',
                                '--writer', 'reviewer-a', '--body', instructions)
        self.assertEqual(digest(Path(prepared['dispatch'])), prepared['sha256'])
        output = review.parent / 'review/contextual-a/attempt-01/verdict.md'
        destination = str(output.relative_to(self.delivery))
        fields = self.root / 'artifact-fields.json'
        body = self.root / 'artifact.md'
        body.write_text('Approved on the bound revision.\n')
        args = ('artifact', 'publish', self.record, destination, '--fields', fields, '--body', body)
        assigned = metadata(review)
        valid = dict(writer='reviewer-a', verdict='APPROVED', status='COMPLETE', evidence=[self.evidence],
                     approved_binding=assigned['binding'], approved_decision=assigned['decision'])
        fields.write_text(json.dumps({'writer': 'reviewer-a'}))
        self.factory(*args, status=1)
        for key, value in [('writer', 'someone-else'), ('status', 'BLOCKED'), ('verdict', 'REQUEST_CHANGES'),
                           ('approved_binding', 'a' * 64), ('approved_decision', 'Approve something else?'),
                           ('evidence', []), ('evidence', [{**self.evidence, 'sha256': '0' * 64}])]:
            with self.subTest(field=key, value=value):
                fields.write_text(json.dumps({**valid, key: value}))
                self.factory(*args, status=1)
                self.assertFalse(output.exists())
        fields.write_text(json.dumps(valid))
        self.assertEqual(self.factory(*args)['path'], destination)
        original = output.read_bytes()
        self.assertIn(b'writer: reviewer-a', original)
        self.assertIn(b'Approved on the bound revision.', original)
        self.factory(*args, status=1)
        self.assertEqual(output.read_bytes(), original)

    def test_verdict_requires_original_dispatch_and_valid_evidence_before_publication(self):
        review = self.review_round()
        body = self.root / 'body.md'
        prepared = self.factory('dispatch', 'prepare', review, 'independent', '--assignment', 'review',
                                '--attempt', '1', '--writer', 'reviewer', '--body', body)
        dispatch, output = Path(prepared['dispatch']), Path(prepared['outcome'])
        args = ('artifact', 'verdict', dispatch, '--body', body)
        self.factory(*args, status=2, violation='usage')
        self.factory(*args, '--verdict', 'APPROVED', '--writer', 'other', status=2, violation='usage')
        self.factory(*args, '--verdict', 'APPROVED', '--evidence-not-applicable', 'Plan only',
                     status=1, violation='invalid_evidence')
        evidence = self.root / 'evidence.json'
        approve = (*args, '--verdict', 'APPROVED', '--evidence', evidence)
        for invalid in (self.evidence, [], [{**self.evidence, 'sha256': '0' * 64}]):
            evidence.write_text(json.dumps(invalid))
            self.factory(*approve, status=1, violation='invalid_evidence')
        evidence.write_text(json.dumps([self.evidence]))
        copy = self.root / 'dispatch.md'
        copy.write_bytes(dispatch.read_bytes())
        self.factory('artifact', 'verdict', copy, *approve[3:], status=1, violation='invalid_dispatch')
        dispatch.write_bytes(copy.read_bytes() + b'Changed instructions')
        self.factory(*approve, status=1, violation='dispatch_digest')
        dispatch.write_bytes(copy.read_bytes())
        self.assertFalse(output.exists())
        published = self.factory(*approve)
        self.assertEqual(published['path'], str(output.relative_to(self.delivery)))
        self.assertEqual(published['outcome'], str(output))
        self.assertEqual((published['status'], published['verdict']), ('COMPLETE', 'APPROVED'))
        self.assertEqual(published['sha256'], digest(output))
        original = output.read_bytes()
        self.factory(*args, '--verdict', 'BLOCKED', status=1, violation='already_exists')
        self.assertEqual(output.read_bytes(), original)
        self.check_round(review, status=1)

    def test_scoped_plan_verdict_uses_registered_decision_and_destination(self):
        architecture = self.review_round('architecture', 'full')
        self.approve_round(architecture, self.evidence)
        plan = self.review_round('tests', 'full', 'plan', plan=True)
        assigned = metadata(plan)
        for role, path in self.approve_round(plan, None, reason='Plan only').items():
            self.assertEqual(path, plan.parent / 'review' / role / 'attempt-01/verdict.md')
            fields = metadata(path)
            self.assertEqual(fields['scope'], 'plan')
            self.assertEqual(fields['approved_binding'], assigned['binding'])
            self.assertEqual(fields['approved_decision'], assigned['decision'])
        self.check_round(plan)

    def test_full_needs_both_reviews_accepted_for_the_current_binding(self):
        self.round = self.review_round('architecture', 'full')
        evidence = self.evidence
        self.publish(self.round, 'contextual-a', evidence)
        self.check_round(self.round, status=1)

        outcome = self.publish(self.round, 'fresh-b', evidence, accept=False)
        args = (self.round, 'fresh-b-1', '1')
        before = self.round.read_bytes()
        validated = self.factory('handoff', 'validate', *args)
        sha = digest(outcome)
        self.assertEqual(validated['sha256'], sha)
        self.assertEqual(validated['outcome']['evidence'], [evidence])
        self.check_round(self.round, status=1)
        for writer, observed in [('worker-contextual-a', sha), ('worker-fresh-b', '0' * 64)]:
            with self.subTest(writer=writer, digest=observed):
                self.factory('handoff', 'accept', *args, '--writer', writer, '--digest', observed, status=1)
                self.assertEqual(self.round.read_bytes(), before)
        self.factory('handoff', 'accept', *args, '--writer', 'worker-fresh-b', '--digest', sha)
        self.assertEqual(metadata(self.round)['assignments'][-1]['outcome_sha256'], sha)
        self.check_round(self.round)
        self.check_round(self.round, binding='b' * 64, status=1)
        self.factory('dispatch', 'prepare', self.round, 'fresh-b', '--writer', 'worker-contextual-a',
                     '--assignment', 'duplicate', '--attempt', '2', '--body', self.root / 'body.md',
                     status=1, violation='review_independence')
        self.check_round(self.round)

    def save_validation(self, round_file, assignment):
        file = self.delivery / 'scratch' / assignment / 'validation.json'
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open('wb') as output:
            factory_process.run([FACTORY, '--root', self.root, 'handoff', 'validate', round_file, assignment, '1'],
                           cwd=self.root, stdout=output, check=True, timeout=10)
        return file

    def test_saved_validation_requires_observed_writer_and_does_not_approve(self):
        review = self.review_round()
        verdict = self.publish(review, 'independent', self.evidence, verdict='REQUEST_CHANGES', accept=False)
        before = review.read_bytes()
        file = self.save_validation(review, 'independent-1')
        accept = ('handoff', 'accept', review, 'independent-1', '1', '--validation', file)
        self.factory(*accept, status=2, violation='usage')
        self.factory(*accept, '--writer', 'other', status=1, violation='attestation_mismatch')
        self.factory(*accept, '--writer', 'worker-independent', '--digest', digest(verdict),
                     status=2, violation='usage')
        self.assertEqual(review.read_bytes(), before)
        accepted = self.factory(*accept, '--writer', 'worker-independent')
        self.assertEqual(accepted['outcome_sha256'], digest(verdict))
        self.assertEqual(metadata(review)['assignments'][0]['outcome_sha256'], digest(verdict))
        self.check_round(review, status=1)

    def test_saved_validation_rejects_stale_bytes_and_inconsistent_attestations(self):
        evidence = self.capture_evidence(self.round)
        outcome = self.publish(self.round, 'author', evidence, accept=False)
        before = self.round.read_bytes()
        file = self.save_validation(self.round, 'author-1')
        accept = ('handoff', 'accept', self.round, 'author-1', '1', '--writer', 'worker-author', '--validation')
        original = file.read_bytes()
        outside = file.parent.parent / 'other.json'
        outside.write_bytes(original)
        link = file.with_name('link.json')
        link.symlink_to(outside)
        for path in (outside, link, file.parent / '..' / outside.name):
            self.factory(*accept, path, status=1, violation='unsafe_path')
        for path in (outcome, self.delivery / evidence['path']):
            raw = path.read_bytes()
            path.write_bytes(raw + b'Changed after validation.\n')
            self.factory(*accept, file, status=1)
            path.write_bytes(raw)
        for key, value in [('assignment', 'other'), ('attempt', True), ('round', 2), ('writer', 'other'),
                           ('status', 'BLOCKED'), ('evidence', [])]:
            with self.subTest(field=key):
                report = json.loads(original)
                report['data']['outcome'][key] = value
                file.write_text(json.dumps(report))
                self.factory(*accept, file, status=1, violation='attestation_mismatch')
        report = json.loads(original)
        for invalid in ({**report, 'ok': False}, report['data'],
                        {**report, 'data': {**report['data'], 'sha256': '0' * 64}}):
            file.write_text(json.dumps(invalid))
            self.factory(*accept, file, status=1, violation='attestation_mismatch')
        for invalid in (original[:-3], b'{"ok":false,' + original[1:]):
            file.write_bytes(invalid)
            self.factory(*accept, file, status=1, violation='invalid_validation')
        self.assertEqual(self.round.read_bytes(), before)
        file.write_bytes(original)
        self.assertEqual(self.factory(*accept, file)['outcome_sha256'], digest(outcome))

    def test_light_latest_completed_rejection_is_a_handoff_not_approval(self):
        light = self.review_round()
        evidence = self.evidence
        self.approve_round(light, evidence)
        self.check_round(light)
        rejected = self.publish(light, 'independent', evidence, attempt=2, verdict='REQUEST_CHANGES')
        fields = metadata(rejected)
        self.assertEqual((fields['verdict'], fields['status']), ('REQUEST_CHANGES', 'COMPLETE'))
        self.assertFalse({'approved_binding', 'approved_decision'} & fields.keys())
        self.check_round(light, status=1)
        self.publish(light, 'independent', evidence, attempt=3)
        self.check_round(light)

    def test_blocked_review_is_not_approval(self):
        review = self.review_round()
        blocked = self.publish(review, 'independent', None, verdict='BLOCKED')
        fields = metadata(blocked)
        self.assertEqual((fields['verdict'], fields['status'], fields['evidence']), ('BLOCKED', 'BLOCKED', []))
        self.assertFalse({'approved_binding', 'approved_decision'} & fields.keys())
        self.check_round(review, status=1)

    def test_author_cannot_supply_independent_approval(self):
        light = self.review_round()
        evidence = self.evidence
        self.factory('dispatch', 'prepare', light, 'independent', '--writer', 'worker-author', '--assignment',
                     'self', '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='review_independence')
        self.check_round(light, status=1)

    def test_post_author_pair_cannot_include_author_or_fixer(self):
        review = self.review_round('architecture', 'full', fixer=True)
        self.publish(review, 'fresh-b', self.evidence)
        for writer in ('worker-author', 'worker-fixer'):
            self.factory('dispatch', 'prepare', review, 'contextual-a', '--writer', writer, '--assignment',
                         'self', '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='review_independence')
        self.publish(review, 'contextual-a', self.evidence, writer='alice')
        self.check_round(review)

    def test_unaccepted_original_is_not_a_producer(self):
        evidence = self.capture_evidence(self.round)
        inputs = self.design_inputs(self.round, evidence)
        original = self.publish(self.round, 'author', evidence, accept=False, reserve=True)
        inputs['snapshot'] = {'design.md': {'mode': '100644', 'artifact': inputs['technical_artifact']}}
        args = ('final', 'ticket', 2, 'light', inputs, [original])
        self.bound_review(*args, violation='outcome_missing')
        self.factory('dispatch', 'prepare', self.round, 'independent', '--writer', 'reviewer',
                     '--assignment', 'early', '--attempt', '1', '--body', self.root / 'body.md',
                     status=1, violation='invalid_round')
        before = self.round.read_bytes()
        accept = ('handoff', 'accept', self.round, 'author-1', '1', '--writer', 'worker-author', '--digest', digest(original))
        self.factory(*accept)
        review = self.bound_review(*args)
        verdict = self.publish(review, 'independent', evidence, accept=False)
        pending = self.factory('dispatch', 'prepare', review, 'independent', '--writer', 'reviewer',
                               '--assignment', 'retry', '--attempt', '2', '--body', self.root / 'body.md')
        self.round.write_bytes(before)
        self.factory('handoff', 'accept', review, 'independent-1', '1', '--writer', 'worker-independent',
                     '--digest', digest(verdict), status=1, violation='outcome_missing')
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'],
                     status=1, violation='outcome_missing')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.factory('run', 'resume-check', self.record, status=1)
        self.factory(*accept)
        self.publish(review, 'independent', evidence, attempt=3, reserve=True)
        self.check_round(review)
        fields = metadata(review)
        del fields['accepted_producers']
        review.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.check_round(review, status=1)
        self.factory('run', 'resume-check', self.record, status=1)

    def test_incomplete_producer_is_retained_without_acceptance(self):
        evidence = self.capture_evidence(self.round)
        original = self.publish(self.round, 'author', evidence, accept=False, reserve=True)
        settle = ('dispatch', 'settle', original.with_name('dispatch.md'), '--authorized',
                  '--reject-incomplete', '--reason', 'Evidence omits the requested replay')
        sha = digest(original)
        for extra in (('--digest', sha), ('--writer-inactive', '--digest', '0' * 64)):
            self.factory(*settle, *extra, status=1, violation='launch_conflict')
        retired = self.factory(*settle, '--writer-inactive', '--digest', sha)
        self.assertEqual(metadata(Path(retired['settlement']))['rejected_sha256'], sha)
        self.factory('handoff', 'validate', self.round, 'author-1', '1', status=1, violation='launch_conflict')
        self.publish(self.round, 'author', evidence, attempt=2, reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.assertEqual(digest(original), sha)
        review = self.review_round('architecture', 'full')
        verdict = self.publish(review, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES', accept=False, reserve=True)
        self.factory('dispatch', 'settle', verdict.with_name('dispatch.md'), '--authorized', '--reject-incomplete',
                     '--writer-inactive', '--digest', digest(verdict), '--reason', 'Not acceptable',
                     status=1, violation='launch_conflict')

    def test_plan_author_must_retain_plan_even_without_execution(self):
        architecture = self.review_round('architecture', 'full')
        self.approve_round(architecture, self.evidence)
        p = Path(self.factory('round', 'create', self.record, 'tests', '1', '--scope', 'plan',
                              '--mode', 'full', '--decision', 'Produce staged plan', '--binding', 'a' * 64)['round'])
        invalid = self.publish(p, 'author', None, accept=False, reserve=True, reason='Plan only; execution not applicable')
        raw = invalid.read_bytes()
        self.factory('handoff', 'accept', p, 'author-1', '1', '--writer', 'worker-author',
                     '--digest', digest(invalid), status=1)
        dispatch = invalid.with_name('dispatch.md')
        retired = self.factory('dispatch', 'settle', dispatch, '--authorized', '--reason', 'Exited; invalid evidence')
        self.assertEqual(metadata(Path(retired['settlement']))['rejected_sha256'], digest(invalid))
        self.factory('handoff', 'validate', p, 'author-1', '1', status=1)
        plan = self.root / 'plan.md'
        plan.write_text('AC1: verify the empty result through the CLI in slice-01.')
        evidence = self.factory('evidence', 'capture', self.record, plan, 'tests/plan/round-01/evidence/plan.md')
        self.publish(p, 'author', evidence, attempt=2, reserve=True)
        self.factory('run', 'resume-check', self.record)
        attempts = self.factory('assignment', 'reconcile', p)['assignments']
        self.assertEqual([item['status'] for item in attempts], ['settled', 'validated_outcome'])
        self.assertEqual(invalid.read_bytes(), raw)
        invalid.write_bytes(raw + b'changed')
        self.factory('run', 'resume-check', self.record, status=1)
        self.assertEqual(self.factory('handoff', 'validate', p, 'author-2', '2')['outcome']['evidence'], [evidence])

    def test_plan_exception_is_explicit_and_not_executable_proof(self):
        self.publish(self.round, 'author', None, reason='No evidence', accept=False)
        self.factory('handoff', 'validate', self.round, 'author-1', '1', status=1)
        review = self.review_round('architecture', 'full', plan=True)
        self.approve_round(review, None, reason='Contract only; no executable behavior')
        self.check_round(review)
        body = self.root / 'body.md'
        prepared = self.factory('dispatch', 'prepare', review, 'fresh-b', '--attempt', '2',
                                '--assignment', 'fresh-b-2', '--writer', 'worker-fresh-b', '--body', body)
        self.factory('artifact', 'verdict', prepared['dispatch'], '--verdict', 'APPROVED', '--body', body,
                     status=1, violation='invalid_evidence')
        self.assertFalse(Path(prepared['outcome']).exists())

    def test_retire_unsafe_evidence_not_unsafe_originals(self):
        evidence = self.capture_evidence(self.round)
        link = self.delivery / 'linked'
        link.symlink_to(self.round.parent / 'evidence', target_is_directory=True)
        for attempt, path in enumerate(('linked/check.log', 'missing.log'), 1):
            invalid = self.publish(self.round, 'author', {**evidence, 'path': path},
                                   attempt=attempt, accept=False, reserve=True)
            dispatch = invalid.with_name('dispatch.md')
            settle = ('dispatch', 'settle', dispatch, '--authorized', '--reason', 'Writer exited')
            self.factory('handoff', 'accept', self.round, f'author-{attempt}', str(attempt),
                         '--writer', 'worker-author', '--digest', digest(invalid), status=1)
            self.factory(*settle, '--never-launched', status=1)
            for original in (invalid, dispatch, Path(str(dispatch) + '.launch.json')):
                saved = original.rename(original.with_suffix('.saved'))
                original.symlink_to(saved)
                self.factory(*settle, status=1)
                original.unlink()
                saved.rename(original)
            raw = invalid.read_bytes()
            result = self.factory(*settle)
            self.assertEqual(metadata(Path(result['settlement']))['rejected_sha256'], digest(invalid))
            self.assertEqual(invalid.read_bytes(), raw)
        self.publish(self.round, 'author', evidence, attempt=3, reserve=True)
        self.factory('run', 'resume-check', self.record)

    def test_malformed_round_returns_classified_json_before_assignment_lookup(self):
        review = self.review_round()
        self.approve_round(review, self.evidence)
        fields = metadata(review)
        for key in ('decision', 'binding', 'mode', 'scope', 'round', 'assignments'):
            with self.subTest(key=key):
                damaged = fields.copy()
                del damaged[key]
                review.write_text('---\n' + yaml.safe_dump(damaged) + '---\n')
                for args in [('run', 'resume-check', self.record),
                             ('gate', 'check', review, '--binding', fields['binding'])]:
                    self.factory(*args, status=1, violation='invalid_round')

    def test_validation_checks_unaccepted_verdict_against_dispatch_and_evidence(self):
        self.round = self.review_round('architecture', 'full')
        evidence = self.evidence
        outcome = self.publish(self.round, 'contextual-a', evidence, accept=False)
        args = (self.round, 'contextual-a-1', '1')
        self.factory('handoff', 'validate', *args)
        fields = metadata(outcome)
        body = outcome.read_text().split('---\n', 2)[2]
        for key, value in [('writer', 'other'), ('assignment', 'other'), ('attempt', 2),
                           ('decision', 'Different question'), ('binding', 'b' * 64),
                           ('approved_binding', 'b' * 64), ('approved_decision', 'Different question'),
                           ('status', 'BLOCKED'), ('verdict', 'REQUEST_CHANGES'), ('evidence', []),
                           ('evidence', [{**evidence, 'sha256': '0' * 64}])]:
            with self.subTest(field=key):
                outcome.write_text('---\n' + yaml.safe_dump({**fields, key: value}) + '---\n' + body)
                self.factory('handoff', 'validate', *args, status=1)
                if key == 'evidence':
                    self.factory('handoff', 'accept', *args, '--writer', 'worker-contextual-a',
                                 '--digest', digest(outcome), status=1)

    def test_retained_changes_invalidate_approval_and_cannot_be_reaccepted(self):
        light = self.review_round()
        evidence = self.evidence
        verdict = self.approve_round(light, evidence)['independent']
        args = (light, 'independent-1', '1')
        before = light.read_bytes()
        for original in (self.delivery / evidence['path'], verdict.with_name('dispatch.md'), verdict):
            with self.subTest(original=original):
                raw = original.read_bytes()
                original.write_bytes(raw + b'Changed after acceptance.\n')
                self.factory('handoff', 'validate', *args, status=1)
                self.factory('gate', 'check', light, '--binding', metadata(light)['binding'], status=1)
                if original == verdict:
                    self.factory('handoff', 'accept', *args, '--writer', 'worker-independent',
                                 '--digest', digest(verdict), status=1)
                    self.assertEqual(light.read_bytes(), before)
                original.write_bytes(raw)
        self.check_round(light)
