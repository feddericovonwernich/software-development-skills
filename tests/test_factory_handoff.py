import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import yaml

import test_factory_round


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

    def publish(self, round_file, role, evidence, *, attempt=1, writer=None, verdict='APPROVED', accept=True, reason=None):
        writer = writer or f'worker-{role}'
        assignment = f'{role}-{attempt}'
        body = self.root / 'body.md'
        body.write_text('Check AC1 against the bound change.\n')
        prepared = self.factory('dispatch', 'prepare', round_file, role, '--assignment', assignment,
                                '--attempt', str(attempt), '--writer', writer, '--body', body)
        outcome = Path(prepared['outcome'])
        fields = {'writer': writer, 'status': 'COMPLETE', 'evidence': [evidence] if evidence else []}
        if reason:
            fields['evidence_not_applicable'] = reason
        if role in ('independent', 'contextual-a', 'fresh-b'):
            fields['verdict'] = verdict
            if verdict == 'APPROVED':
                scope = metadata(round_file)
                fields.update(approved_binding=scope['binding'], approved_decision=scope['decision'])
        source = self.root / 'fields.json'
        source.write_text(json.dumps(fields))
        body.write_text('AC1 needs correction.\n' if verdict == 'REQUEST_CHANGES' else 'AC1 verified.\n')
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

    def bound_review(self, gate, scope, number, mode, inputs, originals, *, checklist=False):
        manifest = self.delivery / f'{gate}-{scope}-{number}.json'
        manifest.write_text(json.dumps({**inputs, 'producers': [
            {'path': p.relative_to(self.delivery).as_posix(), 'sha256': digest(p)} for p in originals]}))
        inspected = self.factory('binding', 'inspect', self.record, manifest)
        created = self.factory('round', 'create', self.record, gate, str(number), '--scope', scope, '--mode', mode,
                               '--decision', f'Approve {gate} for {scope}?', '--binding', inspected['binding'],
                               '--manifest', manifest, *(['--checklist'] if checklist else []))
        return Path(created['round'])


class FactoryHandoffTest(HandoffFixture):
    initial_gate = 'final'

    def review_round(self, gate='final', mode='light', scope='ticket', *, accept=True, fixer=False, plan=False):
        producer = Path(self.factory('round', 'create', self.record, gate, '2', '--mode', mode, '--scope', scope,
                                     '--decision', 'Produce AC1', '--binding', 'a' * 64)['round'])
        self.evidence = self.capture_evidence(producer)
        originals = [self.publish(producer, 'author', self.evidence, accept=accept)]
        if fixer:
            originals.append(self.publish(producer, 'fixer', self.evidence))
        item = {k: self.evidence[k] for k in ('path', 'sha256')}
        inputs = {'requirements': [item], 'artifact': [item], 'evidence': [] if plan else [item], 'revision': 'a' * 40}
        return self.bound_review(gate, scope, 3, mode, inputs, originals)

    def check_round(self, round_file, *, binding=None, status=0):
        for command in ('review', 'gate'):
            with self.subTest(command=command):
                self.factory(command, 'check', round_file, '--binding', binding or metadata(round_file)['binding'], status=status)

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
        self.publish(self.round, 'fresh-b', evidence, attempt=2, writer='worker-contextual-a')
        self.check_round(self.round, status=1)

    def test_light_latest_completed_rejection_is_a_handoff_not_approval(self):
        light = self.review_round()
        evidence = self.evidence
        self.approve_round(light, evidence)
        self.check_round(light)
        self.publish(light, 'independent', evidence, attempt=2, verdict='REQUEST_CHANGES')
        self.factory('handoff', 'validate', light, 'independent-2', '2')
        self.check_round(light, status=1)
        self.publish(light, 'independent', evidence, attempt=3)
        self.check_round(light)

    def test_author_cannot_supply_independent_approval(self):
        light = self.review_round()
        evidence = self.evidence
        self.publish(light, 'independent', evidence, writer='worker-author')
        self.check_round(light, status=1)

    def test_post_author_pair_cannot_include_author_or_fixer(self):
        review = self.review_round('architecture', 'full', fixer=True)
        self.publish(review, 'fresh-b', self.evidence)
        for attempt, writer in enumerate(('worker-author', 'worker-fixer', 'alice'), 1):
            self.publish(review, 'contextual-a', self.evidence, writer=writer, attempt=attempt)
            self.check_round(review, status=0 if writer == 'alice' else 1)

    def test_unaccepted_original_is_not_a_producer(self):
        review = self.review_round(accept=False)
        self.approve_round(review, self.evidence)
        self.check_round(review, status=1)

    def test_plan_author_must_retain_plan_even_without_execution(self):
        p = Path(self.factory('round', 'create', self.record, 'tests', '1', '--scope', 'plan',
                              '--mode', 'full', '--decision', 'Produce staged plan', '--binding', 'a' * 64)['round'])
        self.publish(p, 'author', None, accept=False, reason='Plan only; execution not applicable')
        self.factory('handoff', 'validate', p, 'author-1', '1', status=1)
        plan = self.root / 'plan.md'
        plan.write_text('AC1: verify the empty result through the CLI in slice-01.')
        evidence = self.factory('evidence', 'capture', self.record, plan, 'tests/plan/round-01/evidence/plan.md')
        self.publish(p, 'author', evidence, attempt=2)
        self.assertEqual(self.factory('handoff', 'validate', p, 'author-2', '2')['outcome']['evidence'], [evidence])

    def test_plan_exception_is_explicit_and_not_executable_proof(self):
        review = self.review_round('architecture', 'full', plan=True)
        self.approve_round(review, None, reason='Contract only; no executable behavior')
        self.check_round(review)
        self.publish(review, 'fresh-b', None, attempt=2, accept=False)
        self.factory('handoff', 'validate', review, 'fresh-b-2', '2', status=1)
        for role in ('author', 'independent'):
            self.publish(self.round, role, None, reason='No evidence', accept=False)
            self.factory('handoff', 'validate', self.round, role + '-1', '1', status=1)

    def test_validation_checks_unaccepted_verdict_against_dispatch_and_evidence(self):
        evidence = self.capture_evidence(self.round)
        outcome = self.publish(self.round, 'contextual-a', evidence, accept=False)
        args = (self.round, 'contextual-a-1', '1')
        self.factory('handoff', 'validate', *args)
        fields = metadata(outcome)
        body = outcome.read_text().split('---\n', 2)[2]
        for key, value in [('writer', 'other'), ('assignment', 'other'), ('attempt', 2),
                           ('decision', 'Different question'), ('binding', 'b' * 64),
                           ('approved_binding', 'b' * 64), ('approved_decision', 'Different question'),
                           ('status', 'BLOCKED'), ('evidence', [{**evidence, 'sha256': '0' * 64}])]:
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
