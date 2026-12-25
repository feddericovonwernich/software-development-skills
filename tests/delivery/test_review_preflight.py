"""The review preflight: staged proof is checked before a review is spent on it (ADR-018).

Built through the CLI as the closure fixtures are. Each refusal names the bound field, its finding
and the remedy; a refused round is never registered.
"""
import json
from pathlib import Path
import sys

from support import factory_process
from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import digest, metadata
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib._layout import layout
from factorylib.cli.gate import delivery_route
from factorylib.cli.review import producers


class PreflightCase(ClosureFixture):
    """Round creation observed through the CLI's full report."""

    def run_factory(self, *args):
        result = factory_process.run([FACTORY, '--root', self.root, *args], cwd=self.root,
                                     capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)

    def produce(self, gate, scope, number, role, evidence, *, baseline=None):
        """An accepted production on its own producer round; return its original outcome."""
        producer = Path(self.factory('round', 'create', self.record, gate, str(number), '--scope', scope,
                                     '--decision', 'Produce', '--binding', 'a' * 64)['round'])
        if baseline:
            body = self.root / 'body.md'
            prepared = self.factory('dispatch', 'prepare', producer, role, '--assignment', 'baseline',
                                    '--attempt', '1', '--body', body)
            original = Path(prepared['outcome'])
            fields = self.root / 'baseline.json'
            fields.write_text(json.dumps(dict(writer=prepared['writer'], status='COMPLETE', evidence=[evidence],
                                              checks=[dict(name='baseline', revision=baseline, evidence=evidence['path'])])))
            self.factory('artifact', 'publish', self.record, original.relative_to(self.delivery),
                         '--fields', fields, '--body', body)
            self.factory('handoff', 'accept', producer, 'baseline', '1', '--writer', prepared['writer'],
                         '--digest', digest(original))
        else:
            original = self.publish(producer, role, evidence)
        self.originals.setdefault((gate, scope), []).append(original)
        return original

    def create(self, gate, scope, number, inputs, originals):
        """round create for a review of inputs: the round on success, else the refusal's violation."""
        manifest = self.delivery / f'{gate}-{scope}-{number}.json'
        manifest.write_text(json.dumps({**inputs, 'producers': [
            {'path': p.relative_to(self.delivery).as_posix(), 'sha256': digest(p)} for p in originals]}))
        binding = self.factory('binding', 'inspect', self.record, manifest)['binding']
        brief = (self.delivery / 'ticket-run.md').read_bytes()
        report = self.run_factory('round', 'create', self.record, gate, str(number), '--scope', scope,
                                  '--mode', 'full', '--decision', f'Approve {gate} for {scope}?',
                                  '--binding', binding, '--manifest', manifest)
        if report['ok']:
            return Path(report['data']['round'])
        violation, = report['violations']
        self.assertEqual(brief, (self.delivery / 'ticket-run.md').read_bytes())
        return violation

    def refused(self, violation, *expected):
        self.assertIsInstance(violation, dict, 'Expected a refusal')
        self.assertEqual(violation['code'], 'review_preflight', violation)
        found = [(f['code'], f['field'], f['remedy']) for f in violation['findings']]
        for finding in expected:
            self.assertIn(finding, found)
        return violation['findings']

    def slice_tests(self, scope, revision, text):
        inputs, evidence = self.bind(scope + '-red', revision, f'{revision} setup passed; {scope} assertion failed\n')
        assertion = self.retain(scope + '-test.py', text)
        inputs.update(artifact=[assertion], technical_artifact=assertion['path'], proof=self.baseline_proof(evidence))
        return inputs, evidence



class StagedFieldPreflightTest(PreflightCase):
    """VF-114: a missing or wrong staged field is refused at round create, with its remedy."""

    def test_staged_slice_fields(self):
        """Each missing or wrong staged field is refused at round create; valid staged controls pass."""
        self.review('architecture')
        self.review('tests', 'plan')
        inputs, evidence = self.slice_tests('slice-01', self.base, 'assert count([1]) == 1\n')
        original = [self.produce('tests', 'slice-01', 3, 'author', evidence, baseline=self.base)]
        proof = inputs['proof']
        without = lambda key: {k: v for k, v in inputs.items() if k != key}
        for change, finding in (
                (without('revision'), ('baseline_commit', 'revision', 'rebind')),
                (without('proof'), ('proof_missing', 'proof', 'rebind')),
                ({**inputs, 'proof': {**proof, 'baseline_setup_status': 'failed'}},
                 ('proof_status', 'proof.baseline_setup_status', 'new_proof')),
                ({**inputs, 'proof': {**proof, 'baseline': 'green'}}, ('baseline_classification', 'proof.baseline', 'rebind')),
                ({**inputs, 'proof': {k: v for k, v in proof.items() if k != 'baseline_evidence'}},
                 ('proof_missing', 'proof.baseline_evidence', 'rebind')),
                ({**inputs, 'proof': {**proof, 'baseline_evidence': self.requirements['path']}},
                 ('proof_evidence', 'proof.baseline_evidence', 'rebind'))):
            with self.subTest(finding=finding):
                self.refused(self.create('tests', 'slice-01', 4, change, original), finding)
        # Controls: a staged slice may classify its baseline not applicable or existing.
        for number, classification in ((4, 'not_applicable'), (6, 'existing')):
            path = self.create('tests', 'slice-01', number, {**inputs, 'proof': {**proof, 'baseline': classification}},
                               original)
            self.assertIsInstance(path, Path)
        brief = metadata(self.delivery / 'ticket-run.md')
        opened = layout('open', str(self.record))
        # A review cannot adopt a producer numbered as late as the review itself.
        refuses(self, 'invalid_round', producers, dict(metadata(path), round=3), brief, brief['rounds'][:-1],
                opened, json.loads((self.delivery / metadata(path)['manifest']).read_text()))
        self.approve_round(path, evidence)
        checked_tests = self.gate({'path': str(path), 'binding': metadata(path)['binding']})
        # The next slice starts from the approved GREEN candidate, not the ticket's baseline.
        green = self.review('code', 'slice-01', inputs=self.bind('slice-01-green', self.first, 'Setup and behavior passed'),
                            revision=self.first)
        # The producer's explicit baseline follows the log into both its own and downstream reviews.
        for checked in (checked_tests, self.gate(green)):
            self.assertEqual(checked['baselines'][evidence['sha256']], [self.base])
        inputs, evidence = self.slice_tests('slice-02', self.first, 'assert count([]) == 0\n')
        original = [self.produce('tests', 'slice-02', 3, 'fixer', evidence)]
        findings = self.refused(self.create('tests', 'slice-02', 4, without('revision'), original),
                                ('predecessor_revision', 'revision', 'rebind'))
        self.assertIn({'revision': self.first}, next(f for f in findings if f['field'] == 'revision')['candidates'])
        self.refused(self.create('tests', 'slice-02', 4, {**inputs, 'revision': self.base}, original),
                     ('predecessor_revision', 'revision', 'new_proof'))
        self.assertIsInstance(self.create('tests', 'slice-02', 4, inputs, original), Path)

    def test_whole_ticket_and_renewal(self):
        """Whole-ticket control passes; a correction needs a fixer's fresh, attributable observations."""
        self.review('architecture')
        inputs = {**self.final[0], 'proof': self.baseline_proof(self.final[1])}
        original = [self.produce('tests', 'ticket', 3, 'author', self.final[1])]
        self.refused(self.create('tests', 'ticket', 4, {k: v for k, v in inputs.items() if k != 'baseline_revision'},
                                 original), ('baseline_commit', 'baseline_revision', 'rebind'))
        old = self.create('tests', 'ticket', 4, inputs, original)
        self.approve_round(old, self.final[1])
        self.gate({'path': str(old), 'binding': metadata(old)['binding']})
        obsolete = self.retain('before-correction.log', 'Old assertion failed against the predecessor')
        self.report(status='BLOCKED', evidence=[obsolete])
        orphan = self.retain('prior-attempt.log', 'Observed by an attempt whose evidence no review cites')
        intervening = self.produce('tests', 'ticket', 5, 'author', orphan)
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction')
        fixed, fresh = self.corrected('fixed')
        fixed.update(technical_artifact=fixed['artifact'][0]['path'], proof=self.baseline_proof(fresh))
        # A renamed copy of an observation made before the correction, reported or never reviewed, is not fresh.
        fixers = [*original, intervening]
        for number, earlier in ((6, obsolete), (7, orphan)):
            renamed = self.retain(f'renamed-{number}.log', (self.delivery / earlier['path']).read_text())
            fixers.append(self.produce('tests', 'ticket', number, 'fixer', renamed))
            stale = {**fixed, 'evidence': [renamed], 'proof': self.baseline_proof(renamed)}
            self.refused(self.create('tests', 'ticket', 8, stale, fixers),
                         ('renewal_stale_evidence', 'proof.baseline_setup_evidence', 'new_proof'))
        # Unchanged test bytes are not a correction.
        self.refused(self.create('tests', 'ticket', 8, {**inputs, 'evidence': [renamed],
                                                        'proof': self.baseline_proof(renamed)}, fixers),
                     ('renewal_unchanged', 'artifact', 'fix'))
        fixers.append(self.produce('tests', 'ticket', 8, 'fixer', fresh))
        path = self.create('tests', 'ticket', 9, fixed, fixers)
        self.assertIsInstance(path, Path)
        self.approve_round(path, fresh)
        self.gate({'path': str(path), 'binding': metadata(path)['binding']})



class MetadataRebindTest(PreflightCase):
    """VF-115: a metadata-only rebind after a refusal."""

    def test_vf115(self):
        """A metadata-only rebind keeps the originals and needs two current verdicts on a clean B."""
        rounds, _ = self.staged_rounds(self.review('architecture'))
        # An implementation dispatch for slice-02, prepared against the original slice-02 tests.
        producer = self.factory('round', 'create', self.record, 'code', '5', '--scope', 'slice-02',
                                '--decision', 'Implement slice', '--binding', 'a' * 64)['round']
        downstream = self.factory('dispatch', 'prepare', producer, 'author', '--assignment', 'implement-2',
                                  '--attempt', '1', '--body', self.root / 'body.md',
                                  '--prerequisite', 'implement-slice-02')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Second assertion', '--test-correction',
                     '--correction-scope', 'slice-02')
        fixed, fresh = self.corrected('second-red', self.first)
        fixed['technical_artifact'] = fixed['artifact'][0]['path']
        fixer = self.produce('tests', 'slice-02', 5, 'fixer', fresh)
        originals = self.originals['tests', 'slice-02']
        before = {p: p.read_bytes() for p in (*originals, *map(Path, (r['path'] for r in rounds)))}
        # The incident's binding: corrected bytes, no exact predecessor revision and no proof.
        incident = {k: v for k, v in fixed.items() if k != 'revision'}
        findings = self.refused(self.create('tests', 'slice-02', 6, incident, originals),
                                ('renewal_baseline', 'revision', 'rebind'))
        self.assertEqual(findings[0]['candidates'], [{'revision': self.first}])
        # Rebind the same retained originals with the missing metadata: no new production, nothing copied.
        rebound = self.create('tests', 'slice-02', 6, {**fixed, 'proof': self.baseline_proof(fresh)}, originals)
        self.assertIsInstance(rebound, Path)
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(metadata(rebound)['accepted_producers'][-1]['sha256'], digest(fixer))
        opened = layout('open', self.record, '--worktree', self.root)
        pending = [dict(gate='tests', scope='slice-02')]
        route = delivery_route(opened, metadata(Path(opened['ticket_run'])), pending)
        self.assertEqual(route['code', 'slice-02'], (('tests', 'slice-02'), True))
        self.assertIsNone(route['code', 'slice-01'])
        entry = {'path': str(rebound), 'binding': metadata(rebound)['binding']}
        # Fresh B reviews the binding alone: no earlier verdict is among its sources.
        verdicts = {digest(Path(item['outcome'])) for r in rounds for item in metadata(Path(r['path']))['assignments']
                    if item['role'] in ('contextual-a', 'fresh-b') and Path(item['outcome']).exists()}
        self.publish(rebound, 'contextual-a', fresh)
        self.gate(entry, 1)
        b = self.factory('dispatch', 'prepare', rebound, 'fresh-b', '--assignment', 'fresh-b-1', '--attempt', '1',
                         '--body', self.root / 'body.md')
        packet = json.loads(Path(b['dispatch'] + '.audit.json').read_text())
        self.assertFalse({s['source_ref'] for s in packet['sources']} & verdicts)
        self.assertEqual({s['source_kind'] for s in packet['sources']} - {'dispatch', 'lifecycle_policy'},
                         {'requirements', 'current_artifact', 'current_evidence'})
        self.publish(rebound, 'fresh-b', fresh, attempt=2)
        self.gate(entry)
        # The prepared implementation dispatch predates the current test approval: it cannot launch.
        report = self.run_factory('dispatch', 'reserve', downstream['dispatch'], '--digest', downstream['sha256'])
        self.assertEqual(report['violations'], [{'code': 'invalid_gate',
                                                 'message': 'Open a production round after its approved tests'}])
        self.assertFalse(Path(downstream['dispatch'] + '.launch.json').exists())
        self.factory('dispatch', 'settle', downstream['dispatch'], '--authorized', '--never-launched',
                     '--reason', 'Prepared against superseded tests')
        # A GREEN observed before the correction is not current GREEN for the corrected tests.
        self.gate(rounds[5], 1)
        stale = json.loads(Path(rounds[5]['manifest']).read_text())
        rerun = self.retain('slice-02-rerun.log', f'{self.head} setup and behavior passed after the correction')
        author = self.produce('code', 'slice-02', 7, 'author', rerun)
        producers = [self.delivery / p['path'] for p in stale.pop('producers')]
        self.refused(self.create('code', 'slice-02', 8, stale, [*producers, author]),
                     ('green_stale', 'proof.setup_evidence', 'new_proof'))
