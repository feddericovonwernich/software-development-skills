import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import yaml

from support import factory_process
from support.cli import FACTORY
from support.handoff import HandoffFixture, digest, metadata


class FactoryDispatchTest(HandoffFixture):

    def test_snapshot_draft_uses_checkout_mode_and_rejects_stale_inputs(self):
        artifact = self.capture_evidence(self.round)['path']
        target = self.root / 'launcher'
        target.write_bytes((self.delivery / artifact).read_bytes())
        target.chmod(0o711)
        draft = self.root / 'selection.json'
        args = ('round', 'create', self.record, 'architecture', '1', '--decision', 'Inspect launcher', '--inputs', draft)

        def select(entry):
            draft.write_text(json.dumps(dict(requirements=[], artifact=[artifact], evidence=[],
                                             snapshot={'launcher': entry, 'removed': None})))

        for entry in (None, {'artifact': artifact, 'mode': '100644'}):
            select(entry)
            self.factory(*args, status=1, violation='invalid_snapshot')
        select(artifact)
        target.write_text('drift')
        self.factory(*args, status=1, violation='invalid_snapshot')
        target.write_bytes((self.delivery / artifact).read_bytes())
        created = self.factory(*args)
        target.chmod(0o600)
        manifest = Path(created['round']).with_name('binding.json')
        inspected = self.factory('binding', 'inspect', self.record, manifest, '--expected', created['binding'])
        self.assertEqual(inspected['inputs']['snapshot']['launcher'], {'artifact': artifact, 'mode': '100755'})

    def test_producer_inputs_rechecked_before_prepare_and_reserve(self):
        evidence = self.capture_evidence(self.round)
        original = self.delivery / evidence['path']
        content = original.read_bytes()
        draft = self.root / 'selection.json'
        draft.write_text(json.dumps(dict(requirements=[evidence['path']], artifact=[], evidence=[])))
        producer = self.factory('round', 'create', self.record, 'architecture', '1',
                                '--decision', 'Design AC1', '--inputs', draft)
        body = self.root / 'instructions.md'
        body.write_text('Inspect the selected requirement.')
        args = ('dispatch', 'prepare', producer['round'], 'author', '--assignment', 'design',
                '--attempt', '1', '--body', body)
        original.write_text('Changed requirement')
        self.factory(*args, status=1, violation='digest_mismatch')
        original.write_bytes(content)
        alias = body.with_suffix('.link')
        alias.symlink_to(body)
        self.factory(*args[:-1], alias, status=1, violation='unsafe_path')
        dispatch = self.factory(*args)
        original.write_text('Changed again')
        self.factory('dispatch', 'reserve', dispatch['dispatch'], '--digest', dispatch['sha256'],
                     status=1, violation='digest_mismatch')
        self.assertFalse(Path(dispatch['dispatch'] + '.launch.json').exists())

    def test_review_draft_binds_accepted_producers_and_current_bytes(self):
        evidence = self.capture_evidence(self.round)
        draft = self.root / 'selection.json'
        draft.write_text(json.dumps(dict(requirements=[evidence['path']], artifact=[], evidence=[])))
        create = ('round', 'create', self.record, 'architecture')
        producer = self.factory(*create, '1', '--decision', 'Design AC1', '--inputs', draft)
        path = Path(producer['round'])
        raw = path.read_bytes()
        path.write_text('---\n' + yaml.safe_dump(dict(metadata(path), manifest=str(draft), prerequisites={})) + '---\n')
        self.factory('handoff', 'validate', path, 'design', '1', status=1, violation='invalid_manifest')
        path.write_bytes(raw)
        self.factory('binding', 'inspect', self.record, path.with_name('binding.json'), '--expected', producer['binding'])
        originals = [self.publish(path, role, evidence) for role in ('author', 'fixer')]
        inputs = self.design_inputs(path, evidence)
        selection = {key: [item['path'] for item in inputs[key]] for key in ('requirements', 'artifact', 'evidence')}
        selection['technical_artifact'] = inputs['technical_artifact']
        args = (*create, '2', '--decision', 'Approve design?', '--review-inputs', draft)
        draft.write_text(json.dumps(dict(selection, producers=[])))
        self.factory(*args, status=1, violation='invalid_manifest')
        draft.write_text(json.dumps(selection))
        review = self.factory(*args)
        checked = self.factory('binding', 'inspect', self.record, review['manifest'], '--expected', review['binding'])
        self.assertEqual(checked['inputs']['producers'], [
            {'path': str(p.relative_to(self.delivery)), 'sha256': digest(p)} for p in originals])
        self.approve_round(review['round'], evidence)
        self.factory('gate', 'check', review['round'], '--binding', review['binding'])
        (self.delivery / evidence['path']).write_text('Different observation')
        self.factory('binding', 'inspect', self.record, review['manifest'], status=1, violation='digest_mismatch')
        self.factory('gate', 'check', review['round'], '--binding', review['binding'], status=1)

    def test_inspect_returns_registered_reviewer_launch_identity(self):
        self.round = self.review_round('architecture', 'full')
        body = self.root / 'instructions.md'
        body.write_text('Review AC1 against the supplied diff.\n')
        prepared = self.factory('dispatch', 'prepare', self.round, 'contextual-a',
                                '--assignment', 'code-review-a', '--attempt', '2',
                                '--body', body)
        # ADR-044: the factory names Reviewer A from the ticket, the decision and the seat.
        self.assertEqual(prepared['writer'], 'dem-t-001-arch-a-1')
        data = self.factory('dispatch', 'inspect', prepared['dispatch'])
        expected = {
            'name': prepared['writer'], 'assignment_id': 'code-review-a', 'gate': 'architecture',
            'round': '3', 'attempt': '2', 'dispatch': prepared['dispatch'],
            'assignment_role': 'reviewer', 'role': 'review', 'workflow_mode': 'full',
            'review_mode': 'contextual', 'review_scope': 'ticket', 'seat': 'architectureReviewerA', 'harness': 'claude',
            'workflow_version': 'sdlc-v1', 'layout': 'round-first-v1',
            'review_binding_id': metadata(self.round)['binding'],
            'verdict': prepared['outcome'],
        }
        self.assertEqual({key: data[key] for key in expected}, expected)
        packet = Path(data['audit_manifest'])
        self.assertEqual(hashlib.sha256(packet.read_bytes()).hexdigest(), data['audit_sha256'])
        sources = json.loads(packet.read_bytes())['sources']
        context = self.factory('assignment', 'context', prepared['dispatch'])
        self.assertNotIn(str(self.delivery), packet.read_text())
        for item in context['review_sources']:
            path = Path(item['path'])
            grant = next(s for s in sources if s['path_ref'] == hashlib.sha256(str(path).encode()).hexdigest())
            self.assertEqual(grant['source_ref'], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertTrue(grant['allowed'])
        packet.write_text('{"version":"sdlc-v1","sources":[]}')
        # A contextual reviewer is reserved through the reviewer recovery decision, which holds it.
        result = factory_process.run([FACTORY, '--root', self.root, 'dispatch', 'reserve', prepared['dispatch'],
                                      '--digest', prepared['sha256']], capture_output=True, text=True, timeout=10)
        violation, = json.loads(result.stdout)['violations']
        self.assertEqual((result.returncode, violation['code']), (1, 'review_held'))
        self.assertIn('Missing or changed review access manifest', violation['message'])
        packet.unlink()
        self.factory('dispatch', 'inspect', prepared['dispatch'], status=1, violation='invalid_manifest')
        self.assertFalse(Path(prepared['dispatch'] + '.launch.json').exists())

    def test_producer_outcome_cannot_double_as_fresh_evidence(self):
        with patch.object(sys, 'path', [str(FACTORY.parent), *sys.path]):
            from factorylib.cli.dispatch import review_sources
            from factorylib.core import Failure
        original = {'path': 'fixer/attempt-01/outcome.md', 'sha256': 'a' * 64}
        inputs = dict(requirements=[], artifact=[], producers=[original], evidence=[original])
        with self.assertRaisesRegex(Failure, 'workflow history'):
            list(review_sources({'dispatch': str(self.record)}, self.delivery, inputs))

    def test_planning_tab_is_not_an_assignment_lane(self):
        body = self.root / 'instructions.md'
        body.write_text('Plan AC1.')
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Plan slices')
        for gate, scope in [('architecture', 'ticket'), ('tests', 'plan')]:
            record = self.factory('round', 'create', self.record, gate, '1', '--scope', scope,
                                  '--decision', 'Plan?', '--binding', 'a' * 64)
            if gate == 'architecture':
                evidence = self.capture_evidence(Path(record['round']))
                originals = []
            for lane, role in [('author', 'planner'), ('fixer', 'fixer')]:
                prepared = self.factory('dispatch', 'prepare', record['round'], lane, '--assignment', lane,
                                        '--attempt', '1', '--body', body)
                data = self.factory('dispatch', 'inspect', prepared['dispatch'])
                self.assertEqual((data['assignment_role'], data['role']), (role, 'planning'))
                if gate == 'architecture':
                    originals.append(self.publish(Path(record['round']), lane, evidence, attempt=2))
            if gate == 'architecture':
                review = self.bound_review(gate, scope, 2, 'full',
                                           self.design_inputs(Path(record['round']), evidence), originals)
                self.approve_round(review, evidence)

    def test_never_launched_requires_clear_state_and_permanently_blocks_launch(self):
        self.round = self.review_round('architecture', 'full')
        body = self.root / 'body.md'
        body.write_text('Review AC1')
        prepared = self.factory('dispatch', 'prepare', self.round, 'fresh-b', '--assignment', 'review', '--attempt', '1',
                                '--body', body)
        dispatch = prepared['dispatch']
        settle = ('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Withdrawn')
        self.factory('dispatch', 'reserve', dispatch, '--digest', '0' * 64, status=1, violation='dispatch_digest')
        body.write_text(' \n')
        self.factory('artifact', 'verdict', dispatch, '--verdict', 'BLOCKED', '--body', body,
                     status=1, violation='invalid_verdict')
        settlement = Path(dispatch + '.settled.md')
        settlement.symlink_to(self.root / 'missing')
        reconcile = ('assignment', 'reconcile', self.round)
        self.factory(*reconcile, status=1, violation='launch_invalid')
        self.factory('dispatch', 'inspect', dispatch, status=1, violation='dispatch_held')
        settlement.unlink()
        raw = self.round.read_bytes()
        fields = yaml.safe_load(raw.decode().split('---\n', 2)[1])
        for state in ('unknown', 'submitted'):
            fields['assignments'][0]['launch_state'] = state
            self.round.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
            self.factory(*settle, status=1)
        self.round.write_bytes(raw)
        outcome = Path(prepared['outcome'])
        outcome.mkdir()
        self.factory(*settle[:4], '--reason', 'Unsafe outcome', status=1, violation='launch_conflict')
        outcome.rmdir()
        outcome.write_text('Unclaimed original')
        self.factory(*settle, status=1)
        outcome.unlink()
        self.factory(*settle)
        outcome.mkdir()
        self.factory(*reconcile, status=1, violation='launch_conflict')
        outcome.rmdir()
        original = Path(dispatch).read_bytes()
        Path(dispatch).write_bytes(original + b'changed')
        self.factory(*reconcile, status=1, violation='dispatch_digest')
        Path(dispatch).write_bytes(original)
        self.factory('dispatch', 'inspect', dispatch, status=1)
        self.factory('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'], status=1)
        self.assertFalse(Path(dispatch + '.launch.json').exists())
        self.assertEqual(self.factory('assignment', 'reconcile', self.round)['assignments'][0]['status'], 'settled')

    def test_inspect_rejects_unregistered_copied_and_modified_dispatches(self):
        body = self.root / 'instructions.md'
        body.write_text('Implement AC1.\n')
        self.round = Path(self.factory('round', 'create', self.record, 'architecture', '1',
                                       '--decision', 'Design AC1', '--binding', 'a' * 64)['round'])
        unassigned = self.round.read_bytes()
        prepared = self.factory('dispatch', 'prepare', self.round, 'author',
                                '--assignment', 'code-author', '--attempt', '1',
                                '--body', body)
        dispatch = Path(prepared['dispatch'])
        self.assertNotIn('artifact verdict', dispatch.read_text())
        self.factory('artifact', 'verdict', dispatch, '--verdict', 'BLOCKED', '--body', body,
                     status=1, violation='invalid_dispatch')
        self.assertFalse(Path(prepared['outcome']).exists())
        unlinked = self.root / 'round.md'
        unlinked.write_bytes(self.round.read_bytes())
        result = self.factory('assignment', 'reconcile', unlinked, status=1, violation='round_not_linked')
        self.assertEqual(result['assignments'], [])
        copy = self.root / 'dispatch.md'
        copy.write_bytes(dispatch.read_bytes())
        self.factory('dispatch', 'inspect', copy, status=1)

        registered = self.round.read_bytes()
        fields = yaml.safe_load(registered.decode().split('---\n', 2)[1])
        item = fields['assignments'][0]
        item['outcome_sha256'] = 'bad'
        self.round.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_round')
        del item['outcome_sha256']
        item['dispatch'] = str(copy)
        self.round.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'new', '--attempt', '2',
                     '--body', body, status=1, violation='invalid_round')
        self.factory('dispatch', 'inspect', dispatch, status=1, violation='invalid_assignment')
        self.round.write_bytes(unassigned)
        self.factory('dispatch', 'inspect', dispatch, status=1)
        self.round.write_bytes(registered)
        self.assertEqual(self.factory('dispatch', 'inspect', dispatch)['name'], prepared['writer'])
        with dispatch.open('a') as output:
            output.write('Changed instructions.\n')
        self.factory('dispatch', 'inspect', dispatch, status=1)
