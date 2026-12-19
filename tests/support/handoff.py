"""Rounds whose producers and reviewers publish and accept handoffs."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import yaml

from support import rounds


def metadata(path):
    return yaml.safe_load(path.read_text().split('---\n', 2)[1])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class HandoffFixture(unittest.TestCase):
    setUp = rounds.RoundFixture.setUp
    factory = rounds.RoundFixture.factory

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
                reason=None, reserve=False, prerequisite=None):
        writer = writer or f'worker-{role}'
        assignment = f'{role}-{attempt}'
        body = self.root / 'body.md'
        body.write_text('AC1 verified.\n' if verdict == 'APPROVED' else 'AC1 needs correction.\n')
        source = self.root / 'fields.json'
        reviewer = role in ('independent', 'contextual-a', 'fresh-b')
        product = None
        if not reviewer:
            refs = evidence if isinstance(evidence, list) else [evidence] if evidence else []
            fields = {'writer': writer, 'status': 'COMPLETE', 'evidence': refs}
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
        # Each review seat has its own retry budget (ADR-035): Reviewer B's default is its own.
        prerequisite = prerequisite or ('ac1-b' if role == 'fresh-b' else 'ac1')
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
        def own(role):
            # Each review seat has its own retry budget (ADR-035): B's named prerequisite gets a -b suffix.
            given = options.get('prerequisite')
            return dict(options, prerequisite=f'{given}-b') if given and role == 'fresh-b' else options
        return {role: self.publish(round_file, role, evidence, **own(role)) for role in reviewers}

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
