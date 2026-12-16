from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

import yaml

import factory_process
from guards.rules.tests import process_policy
from test_factory_handoff import HandoffFixture, digest, metadata
from test_factory_cli import FACTORY
from test_factory_vault import TICKET, INTAKE, ticket_project


class FactoryClosureTest(HandoffFixture):
    initial_gate = 'inputs'

    def commit_summary(self, text):
        (self.root / 'summary').write_text(text)
        subprocess.run(['git', 'add', '.gitignore', 'summary'], cwd=self.root, check=True, timeout=10)
        subprocess.run(['git', '-c', 'user.name=Factory Test', '-c', 'user.email=factory@example.invalid',
                        'commit', '--no-gpg-sign', '-qm', 'Update summary'], cwd=self.root, check=True, timeout=10)
        revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.root, text=True, timeout=10).strip()
        self.artifacts[revision] = self.retain(revision + '.txt', text)
        return revision

    def retain(self, name, text):
        source = self.root / name
        source.write_text(text)
        dest = (self.round.parent / 'evidence' / name).relative_to(self.delivery)
        entry = self.factory('evidence', 'capture', self.record, source, dest)
        return {'path': entry['path'], 'sha256': entry['sha256']}

    def bind(self, name, revision, log):
        evidence = self.retain(name + '.log', log)
        inputs = {'revision': revision, 'baseline_revision': self.base,
                  'requirements': [self.requirements],
                  'artifact': [self.artifacts[revision]], 'evidence': [evidence]}
        return inputs, evidence

    def with_test_file(self, bound):
        """Inputs whose approved tests are test_summary.py, not the product copy the evidence records.

        The factory protects files matching the approved test artifact from the implementation, so a
        tests round that approves a copy of `summary` would forbid the implementation it precedes.
        """
        inputs, evidence = bound
        return {**inputs, 'artifact': [*inputs['artifact'], self.test_file],
                'technical_artifact': self.test_file['path']}, evidence

    def corrected(self, name, revision=None):
        bound, evidence = self.bind(name, revision or self.head, f'{name}: setup, baseline and verification repeated\n')
        bound['artifact'] = [self.retain(name + '.diff', f'{name}: assert the empty result is zero\n')]
        return bound, evidence

    # The fixture's own inputs, written beside the product: Git ignores them, as a real
    # checkout ignores orchestration scratch, so they never count as product progress.
    SCRATCH = ('*.log', '*.json', '*.diff', 'verification*.md')

    def setUp(self):
        super().setUp()
        (self.root / '.git/info/exclude').write_text(''.join(pattern + '\n' for pattern in self.SCRATCH))
        self.artifacts = {}
        self.originals = {}
        self.reports = 0
        self.base = self.commit_summary('No summary\n')
        self.first = self.commit_summary('Show nonempty run counts\n')
        self.head = self.commit_summary('Show all run counts, including zero\n')
        self.requirements = self.retain('requirements.txt', 'Show the local run count even when zero.\n')
        self.final = self.bind('final', self.head, f'{self.base} baseline: count missing\n'
                                                  f'{self.head} setup, behavior and replay passed\n')
        self.test_file = self.retain('test_summary.py', 'assert summary([]) == 0\n')
        self.design = self.retain('design.md', 'Summary returns a count for an empty run list.\n')
        self.final[0]['artifact'].append(self.test_file)
        self.final[0]['technical_artifact'] = self.test_file['path']
        self.checks = [{'name': name, 'status': 'passed', 'evidence': self.final[1]['path'],
                        'revision': self.base if name == 'baseline' else self.head}
                       for name in ('baseline', 'setup', 'behavior', 'replay')]

    def rerun(self, name):
        log = self.retain(name + '.log', f'{name}: baseline {self.base}; setup and behavior passed on {self.head}\n')
        self.final = {**self.final[0], 'evidence': [log]}, log
        self.checks = [{**check, 'evidence': log['path']} for check in self.checks]

    def baseline_proof(self, evidence):
        return dict(baseline='red', baseline_status='passed', baseline_setup_status='passed',
                    baseline_evidence=evidence['path'], baseline_setup_evidence=evidence['path'])

    def review(self, gate, scope='ticket', *, mode='full', number=2, inputs=None, revision=None, approve=True,
               verdict='APPROVED', role='author', checklist=False, writer=None, reserve=False, violation=None,
               prerequisite='ac1'):
        brief = metadata(self.delivery / 'ticket-run.md')
        if not brief['routes']:
            flags = ['--checklist'] if checklist else ['--predecessor', 'present'] if brief['planning'] else []
            self.factory('run', 'route', self.record, '--mode', mode, '--replay-required',
                         '--reason', 'Demo replay owner', *flags)
        bound, evidence = inputs or self.final
        bound = dict(bound)
        if gate == 'architecture' and inputs is None:
            bound.update(artifact=[self.design], technical_artifact=self.design['path'])
        if gate in ('architecture', 'tests', 'final') and not checklist:
            bound.setdefault('technical_artifact', bound['artifact'][0]['path'])
        if scope == 'plan':
            bound.update(slices=['slice-01', 'slice-02'], evidence=[])
        if scope.startswith('slice-') or (gate == 'tests' and scope == 'ticket') or (gate == 'final' and role == 'fixer'):
            proof = (dict(setup_status='passed', behavior_status='passed', setup_evidence=evidence['path'],
                          behavior_evidence=evidence['path']) if gate == 'code' else self.baseline_proof(evidence))
            bound.setdefault('proof', proof)
        originals = self.originals.setdefault((gate, scope), [])
        if not checklist and scope != 'cumulative':
            producer = Path(self.factory('round', 'create', self.record, gate, str(2 * number - 1), '--scope', scope,
                                         '--mode', mode, '--decision', 'Produce inputs', '--binding', 'a' * 64)['round'])
            if gate == 'tests' and not writer:
                writer = 'tests-' + role
            originals.append(self.publish(producer, role, evidence, writer=writer, reserve=reserve,
                                          prerequisite=prerequisite))
        if gate == 'code':
            if scope != 'ticket':
                originals = self.originals.get(('code', 'ticket'), []) + originals
            originals = self.originals.get(('final', 'ticket'), []) + originals
        path = self.bound_review(gate, scope, 2 * number, mode, bound, originals,
                                 checklist=checklist, violation=violation)
        if violation:
            return
        if approve:
            if scope == 'plan':
                self.approve_round(path, None, reason='Whole plan only')
            else:
                self.approve_round(path, evidence, verdict=verdict)
        fields = metadata(path)
        entry = {'manifest': fields['manifest'], 'binding': fields['binding'], 'path': str(path)}
        if gate in ('code', 'final'):
            entry['revision'] = revision or self.factory('binding', 'inspect', self.record, fields['manifest'])['inputs']['revision']
        return entry

    def report(self, **fields):
        self.reports += 1
        name = 'final-verification-report' + (f'-{self.reports:02}' if self.reports > 1 else '') + '.md'
        source = self.root / 'report.json'
        source.write_text(json.dumps(dict(writer=getattr(self, 'owner', 'orchestrator'), **fields)))
        body = self.root / 'verification.md'
        body.write_text('Observed setup and local summary counts. See bound logs and decisions.')
        self.factory('artifact', 'publish', self.record, name, '--fields', source, '--body', body)
        return self.delivery / name

    def gate(self, entry, status=0):
        return self.factory('gate', 'check', entry['path'], '--binding', entry['binding'], status=status)

    def check(self, mode, rounds, *, status=0, publish=True, **changes):
        data = {'record': str(self.record), 'ticket': 'DEM-T-001', 'revision': self.head, 'mode': mode,
                'rounds': rounds, 'replay_required': True, 'staged': False, 'architecture_drift': False,
                'test_correction': False, 'checks': self.checks}
        if mode == 'checklist':
            data.update(review_mode='light', checks=self.checks[1:])
        else:
            data.update(baseline='red', baseline_revision=self.base)
        path = self.root / 'closure.json'
        data.update(changes)
        path.write_text(json.dumps(data))
        if publish:
            self.report(status='COMPLETE', revision=data['revision'], checks=data['checks'], closure_sha256=digest(path))
        return self.factory('closure', 'check', path, status=status)

    def prepare_closure(self, checks, *flags, status=0):
        body = self.root / 'verification-narrative.md'
        body.write_text('Replayed the approved summary command locally and verified the empty count.')
        return self.factory('closure', 'prepare', self.record, '--body', body, *flags,
                            *(arg for check in checks for arg in ('--passed', check['name'], check['evidence'])),
                            status=status)

    def test_prepare_uses_approved_rounds_and_requires_explicit_evidence(self):
        final = self.review('final', mode='light')
        flags = ('--baseline', 'red')
        self.prepare_closure(self.checks[:-1], *flags, status=1)
        self.prepare_closure(self.checks, status=1)
        self.assertFalse((self.delivery / 'final-verification-report.md').exists())
        prepared = self.prepare_closure(self.checks, *flags)
        self.assertEqual(prepared, self.prepare_closure(self.checks, *flags))
        checked = self.factory('closure', 'check', prepared['manifest'])
        self.assertEqual(checked['rounds'][0]['binding'], final['binding'])
        self.assertEqual(checked['checks'], self.checks)
        self.assertEqual(checked['report_sha256'], digest(Path(prepared['report'])))
        self.commit_summary('Changed after approval\n')
        self.prepare_closure(self.checks, *flags, status=1)

    def test_light_and_verification_only_checklist_require_current_final_approval(self):
        final = self.review('final', mode='light', approve=False)
        self.check('light', [final], status=1)
        self.approve_round(final['path'], evidence=self.final[1])
        result = self.check('light', [final])
        self.assertEqual(result['rounds'][0]['inspection']['inputs']['evidence'], [self.final[1]])
        self.check('checklist', [final], status=1)
        self.check('light', [final], architecture_drift=True, status=1)
        self.check('light', [final], replay_required='unknown', status=1)
        self.check('light', [final], checks=self.checks[:-1], status=1)
        for name, change in (('replay', {'status': 'unknown'}), ('setup', {'status': 'failed'}),
                             ('behavior', {'revision': self.base}), ('replay', {'evidence': self.requirements['path']})):
            with self.subTest(name=name, change=change):
                checks = [{**c, **change} if c['name'] == name else c for c in self.checks]
                self.check('light', [final], checks=checks, status=1)
        self.check('light', [{**final, 'revision': self.base}], status=1)
        self.commit_summary('Changed after approval\n')
        self.check('light', [final], status=1)

    def test_checklist_without_invented_worker(self):
        self.final[0]['proof'] = self.baseline_proof(self.final[1])
        final = self.review('final', mode='light', checklist=True)
        dispatch = metadata(Path(final['path']))['assignments'][0]['dispatch']
        sources = self.factory('assignment', 'context', dispatch)['review_sources']
        self.assertNotIn('Predecessor', json.dumps(sources))
        checklist = self.check('checklist', [final])
        prepared = self.prepare_closure(self.checks[1:])
        self.assertEqual(self.factory('closure', 'check', prepared['manifest'])['mode'], 'checklist')
        self.reports += 1
        self.assertEqual([c['name'] for c in checklist['checks']], ['setup', 'behavior', 'replay'])
        self.check('checklist', [final], review_mode='full', status=1)
        self.check('checklist', [final], test_correction=True, status=1)

    def tracked(self, role, owner):
        folder = ticket_project(self.root)
        (folder / 'intakes').mkdir()
        intake = folder / 'intakes/DEM-R-001-run-summary.md'
        intake.write_text(INTAKE.replace('DEM-T-001', owner))
        ticket = folder / 'tickets/DEM-T-001-run-summary.md'
        ticket.write_text(TICKET.replace('Role: Delivery', 'Role: ' + role))
        pin = self.factory('run', 'init', 'tracked', 'DEM-T-001')
        self.record, self.delivery = Path(pin['record']), Path(pin['delivery_root'])
        self.round = Path(self.factory('round', 'create', self.record, 'inputs', '1',
                                       '--binding', 'a' * 64, '--decision', 'Capture inputs')['round'])
        self.requirements = self.retain('ticket.md', ticket.read_text())
        self.design = self.retain('design.md', 'Return zero for empty runs.')
        self.test_file = self.retain('test_summary.py', 'assert summary([]) == 0\n')
        self.artifacts[self.head] = self.retain('summary.txt', (self.root / 'summary').read_text())
        self.final = self.bind('verification', self.head, 'Offline summary check passed; replay not run.')
        if role == 'Delivery':
            self.final[0]['artifact'].append(self.test_file)
            self.final[0]['technical_artifact'] = self.test_file['path']
        self.checks = [{**c, 'evidence': self.final[1]['path']} for c in self.checks[:-1]]
        self.factory('ticket', 'transition', 'demo', 'DEM-T-001', '--to', 'In Progress', '--authorize',
                     '--reason', 'Ready', '--preflight')
        return ticket, intake

    def done(self, ticket, status):
        before = ticket.read_bytes()
        self.factory('ticket', 'transition', 'demo', 'DEM-T-001', '--to', 'Done', '--authorize',
                     '--reason', 'Verified', '--manifest', self.root / 'closure.json', status=status)
        if status:
            self.assertEqual(ticket.read_bytes(), before)
        else:
            self.assertEqual(metadata(ticket)['status'], 'Done')

    def owner_review(self, ticket, rounds, mode, role, **options):
        review = rounds[-1]
        path = Path(review['path'])
        brief = self.delivery / 'ticket-run.md'
        owner = metadata(brief)['owner']
        prepare = ('dispatch', 'prepare', path, role, '--writer', owner, '--assignment', 'owner',
                   '--attempt', '1', '--body', self.root / 'body.md')
        self.factory(*prepare, status=1, violation='review_independence')

        # Reconstruct a pre-fix dispatch and original with authentic identity and digests.
        pinned = brief.read_bytes()
        alternate = pinned.replace(b'owner: orchestrator\n', b'owner: coordinator\n')
        brief.write_bytes(alternate)
        pending = self.factory(*prepare)
        brief.write_bytes(pinned)
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'],
                     status=1, violation='review_independence')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--never-launched', '--reason', 'Conflict')
        brief.write_bytes(alternate)
        original = self.publish(path, role, self.final[1], attempt=2, writer=owner, accept=False, reserve=True)
        brief.write_bytes(pinned)
        accept = ('handoff', 'accept', path, role + '-2', '2', '--writer', owner, '--digest', digest(original))
        self.factory(*accept, status=1, violation='review_independence')
        brief.write_bytes(alternate)
        self.factory(*accept)
        brief.write_bytes(pinned)
        self.factory('review', 'check', path, '--binding', review['binding'], status=1, violation='review_independence')
        self.gate(review, 1)
        self.check(mode, rounds, replay_required=False, status=1, **options)
        self.done(ticket, 1)

    def test_absent_boundary_requires_staged_production_not_light_or_whole_ticket(self):
        self.tracked('Delivery', 'DEM-T-001')
        route = ('run', 'route', self.record, '--mode', 'light', '--reason', 'No executable or broader entrypoint')
        create = ('round', 'create', self.record)
        flags = ('1', '--decision', 'Produce', '--binding', 'a' * 64)
        self.factory(*route, status=1, violation='invalid_route')
        self.factory(*create, 'final', *flags, '--mode', 'light', status=1, violation='invalid_route')
        self.factory(*create, 'architecture', *flags, status=1, violation='invalid_route')
        self.assertEqual(self.factory('run', 'resume-check', self.record)['routes'], [])
        active = self.factory(*route, '--predecessor', 'absent')['route']
        self.assertEqual((active['mode'], active['predecessor']), ('full', 'absent'))
        self.assertTrue(active['staged'] and active['replay_required'])
        self.factory(*route, '--predecessor', 'absent')
        self.factory(*create, 'final', *flags, '--mode', 'light', status=1, violation='invalid_route')
        self.factory(*create, 'tests', *flags, status=1, violation='invalid_route')
        self.factory(*create, 'architecture', *flags)
        self.assertEqual(self.factory('run', 'resume-check', self.record)['routes'], [active])
        update = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Operator docs', '--docs-required')
        self.assertEqual(self.factory(*update)['route']['predecessor'], 'absent')
        self.factory(*update, '--predecessor', 'present', status=1, violation='invalid_route')
        brief = self.delivery / 'ticket-run.md'
        fields = metadata(brief)
        fields['routes'][0]['staged'] = False
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_route')

    def test_legacy_route_requires_assessment_until_production_and_can_escalate(self):
        self.tracked('Delivery', 'DEM-T-002')
        route = ('run', 'route', self.record, '--mode', 'light', '--reason', 'Check summary')
        create = ('round', 'create', self.record, 'final', '1', '--mode', 'light',
                  '--decision', 'Produce', '--binding', 'a' * 64)
        self.factory(*route, '--predecessor', 'present')
        brief = self.delivery / 'ticket-run.md'

        def legacy():
            fields = metadata(brief)
            for event in fields['routes']:
                event.pop('predecessor', None)
            brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')

        legacy()
        self.factory(*create, status=1, violation='invalid_route')
        self.factory(*route, '--predecessor', 'present')
        self.factory(*create)
        legacy()
        history = self.factory('run', 'resume-check', self.record)['routes']
        self.assertNotIn('predecessor', self.factory(*route)['route'])
        self.factory(*route, '--predecessor', 'absent')
        resumed = self.factory('run', 'resume-check', self.record)['routes']
        self.assertEqual(resumed[:-1], history)
        self.assertTrue(resumed[-1]['staged'])

    def test_tracked_light_owner_cannot_accept_own_verdict(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        final = self.review('final', mode='light', approve=False, reserve=True)
        self.owner_review(ticket, [final], 'light', 'independent')

    def test_tracked_staged_owner_cannot_review_cumulative_evidence(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present',
                     '--staged', '--reason', 'Two boundaries')
        for revision in (self.base, self.first):
            text = subprocess.check_output(['git', 'show', revision + ':summary'], cwd=self.root, text=True)
            self.artifacts[revision] = self.retain(revision + '.txt', text)
        self.review('code', 'cumulative', number=1, violation='invalid_gate')
        rounds, staged = self.staged_rounds(self.review('architecture'))
        rounds.append(self.review('code', 'cumulative', number=3, approve=False))
        self.publish(Path(rounds[-1]['path']), 'fresh-b', self.final[1], reserve=True)
        self.owner_review(ticket, rounds, 'full', 'contextual-a', **staged)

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
                         '--writer', 'worker-contextual-a', '--digest', digest(early))
            self.factory('run', 'resume-check', self.record)
            self.gate(stale, 1)
            self.bound_review(gate, 'ticket', 5, 'full', json.loads(Path(stale['manifest']).read_text()),
                              self.originals[gate, 'ticket'], violation='invalid_gate')
            current = self.review(gate, number=3, approve=False, reserve=True)
        self.approve_round(current['path'], self.final[1], reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.check('full', [*rounds, current], replay_required=False, docs_required=True)
        self.done(ticket, 0)

    def test_dependency_retry_holds_creation_and_launch_but_not_unrelated_work(self):
        architecture = self.review('architecture')
        tests = self.review('tests', prerequisite='test-matrix')
        code = self.review('code', approve=False, prerequisite='implement')
        prepare = ('dispatch', 'prepare', code['path'], 'fresh-b', '--writer', 'reader', '--assignment', 'review',
                   '--prerequisite', 'read-code', '--attempt', '1', '--body', self.root / 'body.md')
        pending = self.factory(*prepare)
        def retry(key, state):
            self.factory('retry', 'record', self.record, key, '--assignment', 'author-1',
                         '--attempt', '1', '--disposition', state)
        retry('test-matrix', 'unknown')
        self.gate(tests, 1)
        self.factory('dispatch', 'inspect', pending['dispatch'], status=1, violation='invalid_gate')
        reserve = ('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'])
        self.factory(*reserve, status=1, violation='invalid_gate')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.bound_review('code', 'ticket', 5, 'full', self.final[0], self.originals['code', 'ticket'],
                          violation='invalid_gate')
        retry('test-matrix', 'resolved')
        retry('implement', 'unknown')
        self.factory(*reserve, status=1, violation='invalid_gate')
        retry('implement', 'resolved')
        retry('unrelated', 'unknown')
        self.factory(*reserve)
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--reason', 'Reader exited')
        current = self.bound_review('code', 'ticket', 5, 'full', self.final[0], self.originals['code', 'ticket'])
        self.approve_round(current, self.final[1], reserve=True)
        code.update(path=str(current), binding=metadata(current)['binding'], manifest=metadata(current)['manifest'])
        self.gate(code, 1)
        retry('unrelated', 'resolved')
        self.gate(code)
        self.check('full', [architecture, tests, code])

    def test_code_review_launch_waits_for_test_correction(self):
        self.review('architecture')
        self.review('tests')
        code = self.review('code', approve=False)
        prepare = ('dispatch', 'prepare', code['path'], 'fresh-b', '--writer', 'reader',
                   '--assignment', 'review', '--attempt', '1', '--body', self.root / 'body.md')
        pending = self.factory(*prepare)
        self.factory('dispatch', 'inspect', pending['dispatch'])
        self.factory('run', 'route', self.record, '--mode', 'full', '--test-correction', '--reason', 'Bad assertion')
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'],
                     status=1, violation='invalid_gate')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.bound_review('code', 'ticket', 5, 'full', self.final[0], self.originals['code', 'ticket'],
                          violation='invalid_gate')
        self.review('tests', number=3, role='fixer', inputs=self.corrected('matrix'))
        self.factory('dispatch', 'inspect', pending['dispatch'], status=1, violation='invalid_gate')
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--never-launched', '--reason', 'Stale')
        self.rerun('after-correction')
        fresh = self.review('code', number=3, approve=False)
        self.approve_round(fresh['path'], self.final[1], reserve=True)
        self.gate(fresh)

    def test_delivery_owner_requires_implementation_and_replay_even_without_flag(self):
        self.require_owner_replay('DEM-T-001 (intake DEM-R-001)')

    def test_wiki_owner_with_intake_alias_requires_replay(self):
        self.require_owner_replay('[[tickets-system/demo/tickets/DEM-T-001-run-summary|Replay for DEM-R-001]]')

    def require_owner_replay(self, owner):
        ticket, intake = self.tracked('Delivery', owner)
        self.assertTrue(metadata(self.delivery / 'ticket-run.md')['planning']['replay_required'])
        route = ('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        self.factory(*route, '--checklist', status=1, violation='invalid_route')
        self.assertTrue(self.factory(*route)['route']['replay_required'])
        final = self.review('final', mode='light')
        self.gate(final)
        self.check('light', [final], replay_required=False, status=1)
        self.done(ticket, 1)
        self.check('light', [final], status=1)
        self.done(ticket, 1)
        pinned = intake.read_bytes()
        intake.write_text(INTAKE.replace('DEM-T-001', 'DEM-T-002'))
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_route')
        self.done(ticket, 1)
        intake.write_bytes(pinned)
        replay = self.retain('replay.log', f'{self.head} demo: empty run displayed zero\n')
        self.final[0]['evidence'].append(replay)
        self.checks.append(dict(name='replay', status='passed', revision=self.head, evidence=replay['path']))
        renewed = self.review('final', mode='light', number=3, role='verifier', reserve=True,
                              inputs=(self.final[0], replay), approve=False)
        self.approve_round(renewed['path'], replay, reserve=True)
        self.check('light', [renewed])
        self.done(ticket, 0)

    def test_owner_identity_uses_registered_ticket_targets_not_aliases_or_epics(self):
        _, intake = self.tracked('Delivery', 'DEM-T-002')
        for n, (owner, required) in enumerate((
                ('[[tickets-system/demo/tickets/DEM-T-001-run-summary|Summary]]', True),
                ('[[DEM-T-001-run-summary#DEM-T-002|DEM-T-002]] (epic DEM-E-001)', True),
                ('[[DEM-T-002-other|DEM-T-001]]', False),
                ('[[DEM-R-001-intake|DEM-T-001]]', False),
                ('DEM-T-001 or [[DEM-T-002-other|DEM-R-001]]', False),
                ('DEM-T-0010', False))):
            with self.subTest(owner=owner):
                intake.write_text(INTAKE.replace('DEM-T-001', owner))
                pin = self.factory('run', 'init', f'owner-{n}', 'DEM-T-001')
                route = self.factory('run', 'route', pin['record'], '--mode', 'full', '--predecessor', 'present',
                                     '--staged', '--reason', 'Slices')
                self.assertIs(route['route']['replay_required'], required)

    def test_staged_owner_needs_replay_in_cumulative_review(self):
        ticket, _ = self.tracked('Delivery', '[[DEM-T-001-run-summary|DEM-T-002]] (intake DEM-R-001)')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'absent',
                     '--reason', 'No summary executable or broader entrypoint')
        for revision in (self.base, self.first):
            text = subprocess.check_output(['git', 'show', revision + ':summary'], cwd=self.root, text=True)
            self.artifacts[revision] = self.retain(revision + '.txt', text)
        rounds, staged = self.staged_rounds(self.review('architecture'))
        prior = staged['slice_proofs']['slice-01']['behavior_evidence']
        old_demo = self.retain('slice-demo.log', 'Only nonempty counts replayed')
        self.report(status='BLOCKED', evidence=[old_demo],
                    checks=[dict(name='replay', revision=self.first, status='passed', evidence=old_demo['path'])])
        self.final[0]['evidence'].append(old_demo)
        self.final[0]['evidence'].append(dict(path=prior, sha256=digest(self.delivery / prior)))
        rounds.append(self.review('code', 'cumulative', approve=False))
        cumulative = Path(rounds[-1]['path'])
        self.factory('dispatch', 'prepare', cumulative, 'independent', '--assignment', 'invalid',
                     '--writer', 'reader', '--attempt', '1', '--body', self.root / 'body.md',
                     status=1, violation='review_seats')
        self.approve_round(cumulative, self.final[1], reserve=True)
        self.gate(rounds[-1])
        self.check('full', rounds, status=1, **staged)
        self.done(ticket, 1)
        stale = dict(name='replay', status='passed', revision=self.head, evidence=prior)
        self.check('full', rounds, checks=[*self.checks, stale], status=1, **staged)
        self.done(ticket, 1)
        self.check('full', rounds, checks=[*self.checks, {**stale, 'evidence': old_demo['path']}], status=1, **staged)
        self.done(ticket, 1)
        replay = self.retain('replay.log', f'{self.head} demo: empty run displayed zero\n')
        self.checks.append(dict(name='replay', status='passed', revision=self.head, evidence=replay['path']))
        self.check('full', rounds, status=1, **staged)
        self.done(ticket, 1)
        self.final[0]['evidence'].append(replay)
        rounds[-1] = self.review('code', 'cumulative', number=3)
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        prepared = self.prepare_closure(self.checks)
        brief.write_bytes(before)  # interrupted after publishing, before linking
        self.factory('closure', 'check', prepared['manifest'], status=1)
        self.assertEqual(self.prepare_closure(self.checks), prepared)
        generated = json.loads(Path(prepared['manifest']).read_bytes())
        self.assertEqual(generated['slice_proofs'], staged['slice_proofs'])
        self.factory('ticket', 'transition', 'demo', 'DEM-T-001', '--to', 'Done', '--authorize',
                     '--reason', 'Verified', '--manifest', prepared['manifest'])
        self.assertEqual(metadata(ticket)['status'], 'Done')

    def test_full_checklist_for_nonowner_closes_only_its_own_verification(self):
        ticket, _ = self.tracked('Integration checklist', 'DEM-T-0010')
        route = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Integrated proof')
        self.factory(*route, status=1, violation='invalid_route')
        self.factory(*route, '--checklist', '--predecessor', 'absent', status=1, violation='invalid_route')
        self.factory(*route, '--checklist')
        final = self.review('final', checklist=True, approve=False)
        self.factory('dispatch', 'prepare', final['path'], 'independent', '--assignment', 'invalid',
                     '--writer', 'reader', '--attempt', '1', '--body', self.root / 'summary',
                     status=1, violation='review_seats')
        self.approve_round(final['path'], self.final[1], reserve=True)
        self.check('checklist', [final], review_mode='full', replay_required=False)
        valid = ticket.read_text()
        ticket.write_text(valid.replace('Role: Integration checklist', 'Role: Delivery'))
        self.factory('closure', 'check', self.root / 'closure.json', status=1, violation='invalid_route')
        self.done(ticket, 1)
        ticket.write_text(valid)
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
                                '--attempt', '1', '--writer', 'docs', '--body', body, status=status)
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
        for n, change in enumerate(({'baseline_setup_status': 'failed', 'baseline_status': 'not_run'},
                                    {'baseline': 'not_applicable'}, {'baseline_evidence': self.requirements['path']},
                                    {'baseline_status': 'failed'}), 2):
            inputs = {**self.final[0], 'proof': {**proof, **change}}
            tests = self.review('tests', number=n, inputs=(inputs, self.final[1]))
            self.gate(tests, 1)
            self.code_dispatch(n, status=1)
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

    def snapshot(self, test, evidence, implementation=None):
        files = {'summary': implementation or self.artifacts[self.head], 'test_summary.py': test}
        for name, entry in files.items():
            (self.root / name).write_bytes((self.delivery / entry['path']).read_bytes())
        return dict(requirements=[self.requirements], artifact=list(files.values()), evidence=[evidence],
                    baseline_revision=self.base, technical_artifact=test['path'],
                    snapshot={k: dict(mode='100644', artifact=v['path']) for k, v in files.items()}), evidence

    def light_test_change(self, verdict, legacy=False):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        snapshot = self.snapshot
        old = self.review('final', mode='light', writer='impl', reserve=True, verdict=verdict,
                          inputs=snapshot(self.test_file, self.final[1]))
        if legacy:
            # Reconstruct the former CLI's accepted rejection with its actual undesignated binding.
            path, manifest = Path(old['path']), Path(old['manifest'])
            inputs = json.loads(manifest.read_text())
            del inputs['technical_artifact']
            manifest.write_text(json.dumps(inputs))
            binding = self.factory('binding', 'inspect', self.record, manifest)['binding']
            fields = metadata(path)
            item, = fields['assignments']
            # The former CLI's publication receipt pinned the dispatch and verdict it wrote.
            receipt = Path(item['outcome'] + '.receipt.json')
            pinned = receipt.read_text().replace(old['binding'], binding)
            for key, checksum in [('dispatch', 'sha256'), ('outcome', 'outcome_sha256')]:
                original = Path(item[key])
                original.write_text(original.read_text().replace(old['binding'], binding))
                pinned = pinned.replace(item[checksum], digest(original))
                item[checksum] = digest(original)
            receipt.write_text(pinned)
            fields['binding'] = old['binding'] = binding
            path.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
            retained = path.read_bytes()
            self.factory('handoff', 'validate', path, item['assignment'], '1')
            self.factory('dispatch', 'prepare', path, 'independent', '--writer', 'other', '--attempt', '2',
                         '--assignment', 'retry', '--body', self.root / 'body.md', status=1, violation='invalid_gate')
            self.factory('gate', 'check', path, '--binding', binding, status=1, violation='invalid_gate')
        weak = self.retain('weak.py', 'assert summary([]) >= 0\n')
        rerun = self.retain('weak.log', 'New baseline and GREEN observations')
        self.review('final', mode='light', number=3, role='fixer', writer='impl', reserve=True,
                    inputs=snapshot(weak, rerun), violation='invalid_gate' if verdict == 'APPROVED' else 'review_independence')
        self.check('light', [old], revision=old['revision'], replay_required=False, status=1)
        self.done(ticket, 1)
        flags = dict(replay_required=False)
        if verdict == 'APPROVED':
            # Restore the original test and approve an ordinary implementation fix.
            same = self.review('final', mode='light', number=4, role='fixer', writer='impl',
                               inputs=snapshot(self.test_file, rerun))
            self.gate(same)
            self.factory('run', 'route', self.record, '--mode', 'light', '--test-correction', '--reason', 'Bad assertion')
            flags.update(test_correction=True, superseded_rounds=[dict(path=same['path'], binding=same['binding'])])
        else:
            self.review('final', mode='light', number=4, role='fixer', writer='test-fixer',
                        inputs=snapshot(weak, self.final[1]), violation='invalid_gate')
        fixed = self.retain('fixed.py', 'assert summary([]) == 0 and summary([1]) == 1\n')
        log = self.retain('fixed.log', 'Clean setup; expected baseline RED; candidate GREEN')
        final = self.review('final', mode='light', number=5, role='fixer', writer='independent-fixer',
                            reserve=True, inputs=snapshot(fixed, log))
        self.gate(final)
        self.factory('run', 'resume-check', self.record)
        checks = [{**c, 'revision': self.base if c['name'] == 'baseline' else final['revision'],
                   'evidence': log['path']} for c in self.checks]
        if verdict == 'APPROVED':
            brief = self.delivery / 'ticket-run.md'
            fields = metadata(brief)
            renewals = fields['renewals']
            fields['renewals'] = []
            brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
            self.gate(final, 1)
            self.check('light', [final], revision=final['revision'], checks=checks, replay_required=False, status=1)
            self.done(ticket, 1)
            fields = metadata(brief)
            fields['renewals'] = renewals
            brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.check('light', [final], revision=final['revision'], checks=checks, baseline='existing', status=1, **flags)
        self.done(ticket, 1)
        self.check('light', [final], revision=final['revision'], checks=checks, **flags)
        self.done(ticket, 0)
        if legacy:
            self.assertEqual(path.read_bytes(), retained)

    def test_corrected_rejected_light_tests_keep_baseline_but_need_current_green(self):
        self.correct_then_implement(False)

    def test_approved_light_tests_remain_protected_after_implementation_rejection(self):
        self.correct_then_implement(True)

    def correct_then_implement(self, approved):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        route = ('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Check empty count')
        self.factory(*route)
        first = self.review('final', mode='light', writer='impl', reserve=True,
                            verdict='APPROVED' if approved else 'REQUEST_CHANGES',
                            inputs=self.snapshot(self.test_file, self.final[1]))
        flags = dict(replay_required=False)
        implementation = self.retain('off-by-one', 'Count includes the header\n')
        if approved:
            off = self.retain('off.log', 'Count incorrect')
            rejected = self.review('final', mode='light', writer='impl', role='fixer', number=3,
                                   inputs=self.snapshot(self.test_file, off, implementation), verdict='REQUEST_CHANGES')
            extra = self.retain('rejected.log', 'Reviewer observed incorrect count')
            self.publish(Path(rejected['path']), 'independent', extra, attempt=2, verdict='REQUEST_CHANGES')
            self.publish(Path(rejected['path']), 'independent', off, attempt=3, verdict='REQUEST_CHANGES')
            self.gate(rejected, 1)
            self.report(status='BLOCKED', evidence=[self.retain('pre-fix.log', 'Old assertion setup passed')])
            event, = self.factory(*route, '--test-correction')['renewals']
            self.assertEqual([d['path'] for d in event['decisions']], [first['path']])
            flags.update(test_correction=True, superseded_rounds=[dict(path=first['path'], binding=first['binding'])])
            producer = self.factory('round', 'create', self.record, 'final', '7', '--mode', 'light',
                                    '--decision', 'Repair test', '--binding', first['binding'])['round']
            self.factory('dispatch', 'prepare', producer, 'fixer', '--writer', 'impl', '--assignment', 'wrong',
                         '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='review_independence')
        fixed = self.retain('empty.py', 'assert summary([]) == 0 and summary([1]) == 1\n')
        baseline = self.retain('red.log', f'{self.base}: setup passed, empty count missing\n')
        if approved:
            copied = self.retain('renamed.log', (self.delivery / extra['path']).read_text())
            pre_fix = self.retain('old-assertion.log', 'Old assertion setup passed')
            for number, stale in enumerate((off, pre_fix, copied), 5):
                bad = self.review('final', mode='light', writer=f'fixer-{number}', role='fixer', number=number,
                                  inputs=self.snapshot(fixed, stale, implementation),
                                  verdict='REQUEST_CHANGES' if stale == copied else 'APPROVED')
                self.gate(bad, 1)
                self.check('light', [bad], revision=bad['revision'], checks=[
                    {**c, 'revision': self.base if c['name'] == 'baseline' else bad['revision'],
                     'evidence': stale['path']} for c in self.checks], status=1, **flags)
                self.done(ticket, 1)
            # A later, genuine GREEN cannot make the rejected fixer's old baseline fresh.
            rerun = self.retain('new-green.log', 'Current implementation passed setup and behavior')
            candidate, _ = self.snapshot(fixed, rerun)
            candidate.update(proof=self.baseline_proof(copied), evidence=[copied, rerun])
            bad = self.review('final', mode='light', writer='impl', role='fixer', number=8,
                              inputs=(candidate, rerun))
            self.gate(bad, 1)
            self.check('light', [bad], revision=bad['revision'], checks=[
                {**c, 'revision': self.base if c['name'] == 'baseline' else bad['revision'],
                 'evidence': (copied if c['name'] == 'baseline' else rerun)['path']} for c in self.checks],
                status=1, **flags)
            self.done(ticket, 1)
        corrected = self.review('final', mode='light', writer='test-fixer', role='fixer', number=9, reserve=True,
                                inputs=self.snapshot(fixed, baseline, implementation), verdict='REQUEST_CHANGES')
        self.gate(corrected, 1)
        wrong = self.retain('wrong.py', 'assert summary([]) >= 0\n')
        self.review('final', mode='light', writer='impl', role='fixer', number=10,
                    inputs=self.snapshot(wrong, self.retain('wrong.log', 'New baseline and GREEN')),
                    violation='review_independence')
        green = self.retain('green.log', 'Setup passed, empty and nonempty counts correct\n')
        inputs, _ = self.snapshot(fixed, green)
        inputs.update(proof=self.baseline_proof(baseline), evidence=[baseline, green])
        final = self.review('final', mode='light', writer='impl', role='fixer', number=11, reserve=True,
                            inputs=(inputs, green))
        self.assertNotEqual(corrected['revision'], final['revision'])
        self.gate(final)
        self.factory('run', 'resume-check', self.record)
        checks = [{**c, 'revision': self.base if c['name'] == 'baseline' else final['revision'],
                   'evidence': (baseline if c['name'] == 'baseline' else green)['path']} for c in self.checks]
        for stale in (baseline, green):
            self.check('light', [final], revision=final['revision'], status=1,
                       checks=[{**c, 'evidence': stale['path']} for c in checks], **flags)
            self.done(ticket, 1)
        self.check('light', [final], revision=final['revision'], checks=checks, **flags)
        self.done(ticket, 0)

    def test_reviewer_context_separates_copied_red_from_candidate_by_binding(self):
        self.review('architecture')
        before = self.bind('green', self.base, 'Original fails new assertion')
        setup = self.retain('setup.log', 'Predecessor ready')
        before[0]['evidence'].extend([self.retain('copy.log', 'Original fails new assertion'), setup])
        before[0]['proof'] = {**self.baseline_proof(before[1]), 'baseline_setup_evidence': setup['path']}
        tests = self.review('tests', inputs=self.with_test_file(before))
        copied = self.retain('current.log', 'Original fails new assertion')
        inputs, log = self.bind('red', self.head, 'Candidate checks passed')
        inputs['proof'] = dict(setup_evidence=log['path'], behavior_evidence=copied['path'],
                               setup_status='passed', behavior_status='passed')
        extra = self.retain('baseline.log', 'Candidate checks passed')
        inputs['evidence'].extend([copied, extra])
        code = self.review('code', inputs=(inputs, log))
        for decision in (tests, code):
            for seat in metadata(Path(decision['path']))['assignments']:
                context = self.factory('assignment', 'context', seat['dispatch'])
                roles = {Path(s['path']).name: s['purpose'] for s in context['review_sources']
                         if s['kind'] == 'current_evidence'}
                name = 'green.log' if decision == tests else 'current.log'
                self.assertIn(f'Predecessor {self.base} (red)', roles[name])
                if decision == tests:
                    self.assertEqual(roles[name], roles['copy.log'])
                    self.assertIn('(setup only)', roles['setup.log'])
                    self.assertNotIn('(red)', roles['setup.log'])
                if decision == code:
                    self.assertIn(f'Candidate {self.head}', roles['red.log'])
                    self.assertIn(f'Eligible for replay on {self.head}', roles['baseline.log'])
                    self.assertNotIn('Candidate', roles['baseline.log'])
                    self.assertNotIn('Candidate', roles[name])
                    self.assertNotIn(tests['path'], json.dumps(context))

    def test_light_candidate_without_explicit_proof_has_a_review_role(self):
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Verify summary')
        prior = self.retain('observed.log', 'Missing summary')
        shared = self.retain('shared.log', 'Original missing summary; candidate displays zero')
        self.report(status='BLOCKED', evidence=[prior, shared],
                    checks=[dict(name='baseline', revision=self.base, status='passed', evidence=prior['path']),
                            dict(name='baseline', revision=self.base, status='passed', evidence=shared['path']),
                            dict(name='replay', revision=self.head, status='passed', evidence=shared['path'])])
        self.final[0]['evidence'].extend([prior, shared])
        self.final[0].update(proof=self.baseline_proof(prior), baseline_revision=self.first)
        final = self.review('final', mode='light')
        seat = metadata(Path(final['path']))['assignments'][0]
        context = self.factory('assignment', 'context', seat['dispatch'])
        roles = {Path(s['path']).name: s['purpose'] for s in context['review_sources']
                 if s['kind'] == 'current_evidence'}
        self.assertIn(f'Eligible for setup or behavior on {self.head}', roles['final.log'])
        self.assertEqual(roles['observed.log'], f'Predecessor {self.base} (recorded baseline check)')
        self.assertIn(f'Predecessor {self.base}', roles['shared.log'])
        self.assertIn(f'Eligible for replay on {self.head}', roles['shared.log'])

    def test_full_replay_excludes_preimplementation_baseline(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-001')
        self.base = self.head
        before = self.bind('before', self.base, 'Pre-change count missing')
        rounds = [self.review('architecture', inputs=before), self.review('tests', inputs=self.with_test_file(before))]
        self.head = self.commit_summary('Display zero for empty runs\n')
        inputs, log = self.bind('offline', self.head, 'Setup and count passed')
        replay = self.retain('demo.log', f'{self.head}: displayed zero')
        inputs['evidence'].extend([before[1], replay])
        rounds.append(self.review('code', inputs=(inputs, log)))
        self.gate(rounds[-1])
        self.factory('run', 'resume-check', self.record)
        checks = [dict(name='baseline', revision=self.base, status='passed', evidence=before[1]['path'])]
        checks.extend(dict(name=name, revision=self.head, status='passed', evidence=log['path'])
                      for name in ('setup', 'behavior'))
        for observation, status in ((before[1], 1), (replay, 0)):
            demo = dict(name='replay', revision=self.head, status='passed', evidence=observation['path'])
            self.check('full', rounds, checks=[*checks, demo], status=status)
            self.done(ticket, status)

    def test_light_green_tracks_candidate_not_filename_or_latest_binding(self):
        self.replacement_green('light')

    def test_full_green_tracks_candidate_not_filename_or_latest_binding(self):
        self.replacement_green('full')

    def replacement_green(self, mode):
        ticket, _ = self.tracked('Delivery', 'DEM-T-001')
        self.factory('run', 'route', self.record, '--mode', mode, '--predecessor', 'present', '--reason', 'Verify summary')
        gate = 'final' if mode == 'light' else 'code'
        rounds = [] if mode == 'light' else [self.review('architecture'), self.review('tests')]
        bad = self.retain('bad.log', 'Header counted as a run')
        old = self.snapshot(self.test_file, bad, self.retain('bad.txt', 'Count includes header'))
        rejected = self.review(gate, mode=mode, inputs=old, writer='impl', reserve=True, verdict='REQUEST_CHANGES')
        self.gate(rejected, 1)
        historical = self.retain('demo-old.log', 'Rejected summary displayed one')
        self.report(status='BLOCKED', revision=rejected['revision'], evidence=[historical],
                    checks=[dict(name='replay', revision=rejected['revision'], status='passed',
                                 evidence=historical['path'])])
        check_only = self.retain('check-only.log', 'Rejected target included the header')
        self.report(status='BLOCKED', evidence=[check_only],
                    checks=[dict(name='replay', revision=rejected['revision'], status='passed',
                                 evidence=check_only['path'])])
        verifier = Path(self.factory('round', 'create', self.record, gate, '5', '--mode', mode,
                                     '--decision', 'Observe demo', '--binding', rejected['binding'])['round'])
        verified = self.retain('verified.log', 'Verifier saw one row on the rejected target')
        originals = self.originals[gate, 'ticket']
        originals.append(self.publish(verifier, 'verifier', verified, reserve=True))
        self.report(status='BLOCKED', revision=rejected['revision'], evidence=[verified],
                    checks=[dict(name='replay', revision=rejected['revision'], status='passed',
                                 evidence=verified['path'])])
        recaptured = self.retain('verified-again.log', (self.delivery / verified['path']).read_text())
        copied = self.retain('recaptured.log', (self.delivery / bad['path']).read_text())
        stale = self.review(gate, mode=mode, inputs=self.snapshot(self.test_file, copied),
                            writer='impl', role='fixer', number=4)
        self.gate(stale, 1)
        log = self.retain('new.log', 'Header excluded; setup and empty count passed')
        inputs, _ = self.snapshot(self.test_file, log)
        replay = self.retain('replay.log', 'Corrected summary on demo target: empty run displayed zero')
        inputs['evidence'].extend([bad, copied, historical, check_only, verified, recaptured, replay])
        final = self.review(gate, mode=mode, inputs=(inputs, log), writer='impl', role='fixer', number=5)
        self.assertNotEqual(rejected['revision'], final['revision'])
        self.gate(final)
        self.factory('run', 'resume-check', self.record)
        checks = [{**c, 'revision': self.base if c['name'] == 'baseline' else final['revision'],
                   'evidence': log['path']} for c in self.checks]
        self.check(mode, [*rounds, final], revision=final['revision'], checks=checks, status=1)
        self.done(ticket, 1)
        checks.append(dict(name='replay', status='passed', revision=final['revision'], evidence=replay['path']))
        for name, observation in [('setup', bad), ('behavior', copied), ('replay', bad), ('replay', copied),
                                  ('replay', historical), ('replay', check_only), ('replay', verified),
                                  ('replay', recaptured)]:
            self.check(mode, [*rounds, final], revision=final['revision'], status=1,
                       checks=[{**c, 'evidence': observation['path']} if c['name'] == name else c for c in checks])
            self.done(ticket, 1)
        self.check(mode, [*rounds, final], revision=final['revision'], checks=checks)
        # More evidence, same snapshot: retain the actual verification, not the stale context.
        extra = self.retain('extra.log', 'Additional boundary verified')
        inputs['evidence'].append(extra)
        self.report(status='BLOCKED', revision=final['revision'], checks=checks, evidence=[log, replay])
        same = self.review(gate, mode=mode, inputs=(inputs, extra), writer='impl', role='fixer', number=6)
        self.assertEqual(same['revision'], final['revision'])
        self.check(mode, [*rounds, same], revision=same['revision'], checks=checks)
        self.done(ticket, 0)

    def test_split_verdict_attempts_do_not_approve_tests(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        route = ('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--reason', 'Review count contract')
        self.factory(*route)
        architecture = self.review('architecture')
        rejected = self.review('tests', approve=False)
        path = Path(rejected['path'])
        for attempt, approving in [(1, 'contextual-a'), (2, 'fresh-b')]:
            for role in ('contextual-a', 'fresh-b'):
                self.publish(path, role, self.final[1], attempt=attempt, reserve=True,
                             verdict='APPROVED' if role == approving else 'REQUEST_CHANGES')
            self.factory('gate', 'check', path, '--binding', rejected['binding'],
                         status=1, violation='review_not_approved')
        self.factory(*route, '--test-correction', status=1, violation='invalid_gate')
        fixed = self.review('tests', role='fixer', number=3, inputs=self.corrected('matrix'), reserve=True)
        self.gate(fixed)
        self.rerun('after-split')
        code = self.review('code', reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.check('full', [architecture, fixed, code], replay_required=False)
        self.done(ticket, 0)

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

    def test_staged_green_requires_current_setup_and_behavior_before_next_slice(self):
        self.review('architecture')
        self.review('tests', 'plan')
        self.review('tests', 'slice-01', inputs=self.with_test_file(self.bind('before', self.base, 'Expected RED')))
        rejected = self.bind('rejected', self.first, 'Setup passed; result incorrect')
        self.review('code', 'slice-01', inputs=rejected, verdict='REQUEST_CHANGES')
        current, log = self.bind('replacement', self.head, 'Setup passed; empty result correct')
        current['evidence'].append(rejected[1])
        proof = dict(setup_status='passed', behavior_status='passed',
                     setup_evidence=log['path'], behavior_evidence=log['path'])
        for number, name in enumerate(('setup_evidence', 'behavior_evidence'), 3):
            bad = {**current, 'proof': {**proof, name: rejected[1]['path']}}
            self.gate(self.review('code', 'slice-01', number=number, inputs=(bad, log)), 1)
            self.matrix_dispatch(number, scope='slice-02', status=1)
        self.gate(self.review('code', 'slice-01', number=5, inputs=(current, log)))
        self.matrix_dispatch(5, scope='slice-02')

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

    def test_unapproved_rounds_cannot_be_recorded_as_renewals(self):
        a = self.review('architecture', approve=False)
        command = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Contract contradiction')
        self.factory(*command, '--architecture-drift', status=1)
        self.approve_round(a['path'], self.final[1])
        self.review('tests', verdict='REQUEST_CHANGES')
        self.factory(*command, '--test-correction', status=1)
        self.assertEqual(metadata(self.delivery / 'ticket-run.md')['renewals'], [])

    def test_gate_requires_predecessors_and_current_approval_after_rejection(self):
        self.bound_review('code', 'ticket', 2, 'full', self.final[0], [], violation='unaccepted_handoff')
        architecture = self.review('architecture')
        self.gate(architecture)
        rejected = self.review('architecture', number=3, verdict='REQUEST_CHANGES')
        self.gate(architecture, 1)
        self.gate(rejected, 1)
        self.gate(self.review('architecture', number=4, role='fixer'))
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Isolate preserved work')
        self.gate(self.review('tests', 'plan'))
        self.matrix_dispatch(1, scope='slice-02', status=1)

    def test_report_and_producer_originals_are_required(self):
        final = self.review('final', mode='light')
        self.check('light', [final], publish=False, status=1)
        self.check('light', [final])
        report = self.delivery / 'final-verification-report.md'
        original = self.originals['final', 'ticket'][0]
        for path in (report, original, original.with_name('dispatch.md')):
            raw = path.read_bytes()
            path.write_bytes(raw + b'changed')
            self.check('light', [final], publish=False, status=1)
            self.factory('run', 'resume-check', self.record, status=1)
            path.write_bytes(raw)
        self.check('light', [final], publish=False)

    def test_head_change_cannot_relabel_old_approval_or_binding_revision(self):
        final = self.review('final', mode='light')
        previous_binding = final['binding']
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

    def test_omitted_rejected_docs_and_author_round_supersession_fail(self):
        gates = ('architecture', 'tests', 'code')
        rounds = [self.review(g) for g in gates]
        fake = [{'path': str(self.originals[g, 'ticket'][0].parents[2] / 'round.md'),
                 'binding': 'a' * 64} for g in gates]
        self.check('full', rounds, test_correction=True, architecture_drift=True, superseded_rounds=fake, status=1)
        self.check('full', rounds, replay_required=False, status=1)
        self.factory('run', 'route', self.record, '--mode', 'full', '--docs-required', '--reason', 'Operator policy')
        self.check('full', rounds, status=1)
        doc = self.review('documentation', verdict='REQUEST_CHANGES')
        self.gate(doc, 1)
        self.check('full', rounds, status=1)
        self.check('full', [*rounds, doc], docs_required=True, status=1)

    def test_escalation_is_not_reversible_by_selecting_light(self):
        light = self.review('final', mode='light')
        self.review('architecture', number=3, verdict='REQUEST_CHANGES')
        self.gate(light, 1)
        self.check('light', [light], status=1)
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Downgrade', status=1)

    def test_preserved_light_author_cannot_review_full_code(self):
        self.review('final', mode='light', approve=False)
        a, t = self.review('architecture'), self.review('tests')
        c = self.review('code', role='fixer', approve=False)
        path = Path(c['path'])
        self.factory('dispatch', 'prepare', path, 'contextual-a', '--writer', 'worker-author', '--assignment',
                     'carried', '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='review_independence')
        self.publish(path, 'fresh-b', self.final[1])
        self.factory('review', 'check', path, '--binding', c['binding'], status=1)
        self.check('full', [a, t, c], status=1)
        self.publish(path, 'contextual-a', self.final[1], attempt=2, writer='another-reviewer')
        self.check('full', [a, t, c])

    def test_separate_documentation_snapshot_must_match_checkout(self):
        rounds = [self.review(g) for g in ('architecture', 'tests', 'code')]
        doc = self.root / 'manual.md'
        doc.write_text('approved')
        art = self.retain('manual-copy', 'approved')
        inputs = {**self.final[0], 'artifact': [art], 'technical_artifact': art['path'],
                  'snapshot': {'manual.md': {'mode': '100644', 'artifact': art['path']}}}
        del inputs['revision']
        rounds.append(self.review('documentation', inputs=(inputs, self.final[1])))
        self.check('full', rounds, docs_required=True)
        doc.write_text('different')
        self.check('full', rounds, docs_required=True, publish=False, status=1)
        doc.write_text('approved')
        doc.chmod(0o755)
        self.check('full', rounds, docs_required=True, publish=False, status=1)
        doc.unlink()
        self.check('full', rounds, docs_required=True, publish=False, status=1)

    def matrix_dispatch(self, number, *, scope='ticket', status=0, role='author'):
        path = self.factory('round', 'create', self.record, 'tests', str(number), '--scope', scope,
                            '--decision', 'Produce tests', '--binding', 'a' * 64)['round']
        body = self.root / 'test-task.md'
        body.write_text('Check empty counts against approved design.')
        return self.factory('dispatch', 'prepare', path, role, '--assignment', f'matrix-{number}',
                            '--attempt', '1', '--writer', 'test-worker', '--body', body, status=status)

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
                         '--assignment', 'r2', '--writer', 'second', '--body', self.root / 'body.md')
        claim = Path(d['dispatch'] + '.launch.json')
        claim.write_text(json.dumps({'dispatch': d['dispatch'], 'outcome': d['outcome'],
                                     'name': 'second', 'assignment': 'r2'}))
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
            return ('dispatch', 'prepare', path, role, '--assignment', role + attempt, '--writer', 'worker-' + role,
                    '--attempt', attempt, '--body', self.root / 'summary', '--prerequisite', 'ac1')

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
        self.factory('handoff', 'accept', first, 'author-1', '1', '--writer', 'worker-author',
                     '--digest', digest(original))
        self.originals['architecture', 'ticket'] = [original]
        self.gate(self.review('architecture', reserve=True))
        self.factory('run', 'resume-check', self.record)

    def test_superseded_review_cannot_launch_or_disrupt_current_claim_and_approval(self):
        old = self.review('final', mode='light', approve=False)
        def prepare(path, writer):
            return ('dispatch', 'prepare', path, 'independent', '--assignment', writer, '--writer', writer,
                    '--attempt', '1', '--body', self.root / 'body.md')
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
        self.factory('dispatch', 'prepare', current['path'], 'fresh-b', '--writer', 'reader',
                     '--assignment', 'new', '--attempt', '1', '--body', self.root / 'body.md',
                     status=1, violation='outcome_missing')
        self.factory('handoff', 'accept', old['path'], 'fresh-b-1', '1', '--writer', 'worker-fresh-b',
                     '--digest', digest(original))
        self.approve_round(current['path'], self.final[1], reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.gate(current)

    def test_held_prepared_dispatch_is_not_launchable(self):
        c = self.review('architecture')
        d = self.factory('dispatch', 'prepare', c['path'], 'fresh-b', '--attempt', '2',
                         '--assignment', 'r2', '--writer', 'second', '--body', self.root / 'body.md',
                         '--prerequisite', 'check')
        self.factory('dispatch', 'inspect', d['dispatch'])
        self.factory('retry', 'record', self.record, 'check', '--assignment', 'r2',
                     '--attempt', '2', '--disposition', 'unknown')
        self.assertTrue(self.factory('retry', 'inspect', self.record, 'check')['held'])
        self.factory('dispatch', 'inspect', d['dispatch'], status=1)
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1)
        self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())

    def code_dispatch(self, number, writer='worker', status=0, prerequisite='compile', role='author', violation=None):
        path = self.factory('round', 'create', self.record, 'code', str(number),
                            '--decision', 'Implement', '--binding', 'a' * 64)['round']
        return self.factory('dispatch', 'prepare', path, role, '--assignment', f'writer-{number}',
                            '--attempt', str(number), '--writer', writer, '--body', self.root / 'body.md',
                            '--prerequisite', prerequisite, status=int(bool(status or violation)),
                            violation=violation)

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

    def test_staged_correction_can_reapprove_plan_but_not_unchanged_slice_tests(self):
        self.review('architecture')
        plan = self.review('tests', 'plan')
        before = self.bind('baseline', self.base, 'Setup passed; expected count missing')
        tests = self.review('tests', 'slice-01', inputs=before)
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction',
                     '--correction-scope', 'slice-01')
        for scope, old in [('plan', plan), ('slice-01', tests)]:
            inputs = json.loads(Path(old['manifest']).read_text())
            if scope != 'plan':
                self.bound_review('tests', scope, 5, 'full', inputs, self.originals['tests', scope],
                                  violation='invalid_gate')
                continue
            path = self.bound_review('tests', scope, 5, 'full', inputs, self.originals['tests', scope])
            self.assertEqual(metadata(path)['binding'], old['binding'])
            self.approve_round(path, None, reason='Same plan')
            self.factory('gate', 'check', path, '--binding', old['binding'])
        producer = self.factory('round', 'create', self.record, 'code', '1', '--scope', 'slice-01',
                                '--decision', 'Implement slice', '--binding', 'a' * 64)['round']
        self.factory('dispatch', 'prepare', producer, 'author', '--assignment', 'premature', '--writer', 'worker',
                     '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='invalid_gate')

    def test_unchanged_architecture_drift_cannot_advance(self):
        old = self.review('architecture')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Drift', '--architecture-drift')
        path = self.bound_review('architecture', 'ticket', 5, 'full', json.loads(Path(old['manifest']).read_text()),
                                 self.originals['architecture', 'ticket'])
        self.approve_round(path, self.final[1])
        self.factory('gate', 'check', path, '--binding', old['binding'], status=1, violation='invalid_gate')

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
        prepare = ('dispatch', 'prepare', path, 'fresh-b', '--writer', 'another', '--body', self.root / 'body.md')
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
                     '--writer', 'late', '--body', self.root / 'body.md', status=1, violation='invalid_route')
        dispatch = late.with_name('dispatch.md')
        self.factory('dispatch', 'inspect', dispatch, status=1, violation='invalid_route')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='invalid_route')
        self.factory('handoff', 'accept', producer, 'author-1', '1', '--writer', 'worker-author',
                     '--digest', digest(late), status=1, violation='invalid_route')
        self.assertEqual(producer.read_bytes(), producer_before)
        self.factory('review', 'check', path, '--binding', old['binding'])
        before = path.read_bytes()
        self.factory(*prepare, '--assignment', 'late', '--attempt', '4', status=1, violation='invalid_route')
        self.factory('dispatch', 'inspect', prepared['dispatch'], status=1, violation='invalid_route')
        self.factory('dispatch', 'reserve', prepared['dispatch'], '--digest', prepared['sha256'],
                     status=1, violation='invalid_route')
        self.assertFalse(Path(prepared['dispatch'] + '.launch.json').exists())
        self.factory('handoff', 'accept', path, 'fresh-b-1', '1', '--writer', 'worker-fresh-b',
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

    def test_round_order_rejected_before_publication_and_on_resume(self):
        first = self.review('final', mode='light')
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

    def test_blocked_report_attachments_remain_required_after_completion(self):
        attachment = self.retain('blocked.log', 'Missing prerequisite')
        self.report(status='BLOCKED', evidence=[attachment])
        self.assertEqual(self.factory('run', 'resume-check', self.record)['report']['status'], 'BLOCKED')
        final = self.review('final', mode='light')
        self.check('light', [final])
        self.assertEqual(self.factory('run', 'resume-check', self.record)['report']['status'], 'COMPLETE')
        path = self.delivery / attachment['path']
        path.write_text('changed')
        for state in ('changed', 'missing'):
            with self.subTest(state=state):
                if state == 'missing':
                    path.unlink()
                self.factory('run', 'resume-check', self.record, status=1, violation='invalid_evidence')
                self.factory('closure', 'check', self.root / 'closure.json', status=1, violation='invalid_evidence')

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

    def test_unlaunched_code_retired_across_test_correction(self):
        architecture, old = self.review('architecture'), self.review('tests')
        d = self.code_dispatch(1)
        self.factory('dispatch', 'inspect', d['dispatch'])
        self.factory('run', 'route', self.record, '--mode', 'full', '--test-correction', '--reason', 'Bad assertion')
        tests = self.review('tests', number=3, role='fixer', inputs=self.corrected('matrix'))
        self.gate(tests)
        reserve = ('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'])
        self.factory(*reserve, status=1)
        self.rerun('after-retirement')
        self.review('code', reserve=True, violation='unaccepted_handoff')
        settle = ('dispatch', 'settle', d['dispatch'], '--authorized', '--reason', 'Never sent; tests replaced')
        self.factory(*settle, status=1)
        self.factory(*settle, '--never-launched')
        self.factory(*reserve, status=1)
        self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())
        self.assertFalse(Path(d['outcome']).exists())
        self.assertEqual(digest(Path(d['dispatch'])), d['sha256'])
        path = self.bound_review('code', 'ticket', 4, 'full', self.final[0], self.originals['code', 'ticket'])
        self.approve_round(path, self.final[1])
        code = dict(path=str(path), binding=metadata(path)['binding'], manifest=metadata(path)['manifest'], revision=self.head)
        self.factory('run', 'resume-check', self.record)
        self.gate(code)
        self.check('full', [architecture, tests, code], test_correction=True,
                   superseded_rounds=[{'path': old['path'], 'binding': old['binding']}])
        Path(d['outcome']).write_text('Late writer')
        self.factory('run', 'resume-check', self.record, status=1)
        self.gate(code, 1)

    def test_escalation_rejects_obsolete_dispatches_before_claim(self):
        body = self.root / 'body.md'
        body.write_text('Produce AC1')
        for gate, mode, flags in [('final', 'light', []), ('tests', 'full', ['--staged'])]:
            if gate == 'tests':
                self.review('architecture')
            path = self.factory('round', 'create', self.record, gate, '1', '--mode', mode,
                                '--decision', 'Produce', '--binding', 'a' * 64)['round']
            prepare = ('dispatch', 'prepare', path, 'author', '--writer', 'worker', '--body', body)
            d = self.factory(*prepare, '--assignment', gate, '--attempt', '1')
            self.factory('dispatch', 'inspect', d['dispatch'])
            self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'New risk', *flags)
            self.factory(*prepare, '--assignment', 'later', '--attempt', '2', status=1, violation='invalid_route')
            self.factory('dispatch', 'inspect', d['dispatch'], status=1, violation='invalid_route')
            self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'],
                         status=1, violation='invalid_route')
            self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())
            self.factory('dispatch', 'settle', d['dispatch'], '--authorized', '--never-launched',
                         '--reason', 'Never submitted before escalation')
            self.factory('run', 'resume-check', self.record)

    def test_implementation_needs_approved_tests_before_launch_and_consumption(self):
        a = self.review('architecture')
        self.code_dispatch(1, status=1)
        t = self.review('tests', approve=False)
        self.code_dispatch(2, status=1)
        self.approve_round(t['path'], self.final[1])
        self.code_dispatch(3, writer='orchestrator', status=1)
        d = self.code_dispatch(4)
        ref = metadata(Path(d['dispatch']))['approved_tests']
        self.assertEqual(ref['path'], t['path'])
        self.assertEqual(ref['verdicts'], [i['outcome_sha256'] for i in metadata(Path(t['path']))['assignments']])
        self.publish(Path(t['path']), 'fresh-b', self.final[1], attempt=2)
        self.factory('dispatch', 'inspect', d['dispatch'], status=1)
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1)
        path = Path(d['dispatch']).parents[2] / 'round.md'
        original = self.publish(path, 'author', self.final[1], attempt=5, reserve=True)
        self.originals['code', 'ticket'] = [original]
        review = self.bound_review('code', 'ticket', 5, 'full', self.final[0], [original])
        self.approve_round(review, self.final[1])
        self.publish(Path(t['path']), 'contextual-a', self.final[1], attempt=2)
        self.bound_review('code', 'ticket', 6, 'full', self.final[0], [original], violation='invalid_gate')
        c = dict(path=str(review), binding=metadata(review)['binding'], manifest=metadata(review)['manifest'],
                 revision=self.head)
        self.gate(c, 1)
        self.check('full', [a, t, c], status=1)
        self.check('full', [a, t, self.review('code', number=4, role='fixer')])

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

    @process_policy.real_processes('concurrency')
    def test_cross_round_writer_reservation_is_atomic(self):
        architecture = self.review('architecture')
        self.review('tests')
        author = self.code_dispatch(1)
        producer = Path(author['dispatch']).parents[2] / 'round.md'
        fixer = self.factory('dispatch', 'prepare', producer, 'fixer', '--writer', 'second',
                             '--assignment', 'fix', '--attempt', '1', '--prerequisite', 'compile',
                             '--body', self.root / 'body.md')
        dispatches = [author, fixer]
        def reserve(d):
            return ['dispatch', 'reserve', d['dispatch'], '--digest', d['sha256']]
        children = [subprocess.Popen([FACTORY, '--root', self.root, *reserve(d)], stdout=subprocess.PIPE)
                    for d in dispatches]
        reports = [json.loads(child.communicate(timeout=15)[0]) for child in children]
        self.assertEqual(sorted(child.returncode for child in children), [0, 1], reports)
        win = next(i for i, report in enumerate(reports) if report['ok'])
        self.assertEqual(reports[1-win]['violations'][0]['code'], 'outcome_missing')
        self.assertEqual(len(list(self.delivery.rglob('*.launch.json'))), 1)
        # A gate scope has one implementation objective: no further producer, even for another
        # prerequisite, is prepared while a launched one is pending.
        self.code_dispatch(3, role='fixer', violation='objective_pending')
        self.code_dispatch(4, prerequisite='unrelated', violation='objective_pending')
        self.factory('dispatch', 'settle', dispatches[win]['dispatch'], '--authorized', '--reason', 'Confirmed exited')
        self.factory(*reserve(dispatches[1-win]), status=1, violation='dispatch_stale')
        self.factory(*reserve(self.code_dispatch(5)))
        for seat in ('fresh-b', 'contextual-a'):
            d = self.factory('dispatch', 'prepare', architecture['path'], seat,
                             '--assignment', seat, '--attempt', '2', '--writer', seat,
                             '--body', self.root / 'body.md', '--prerequisite', 'compile')
            self.factory(*reserve(d))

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

    def test_only_verified_never_launched_producer_can_review(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        producer = self.factory('round', 'create', self.record, 'final', '1', '--mode', 'light',
                                '--decision', 'Implement', '--binding', 'a' * 64)['round']
        for attempt, writer in enumerate(('worker-independent', 'exited'), 1):
            d = self.factory('dispatch', 'prepare', producer, 'author', '--assignment', writer,
                             '--attempt', str(attempt), '--writer', writer, '--body', self.root / 'summary')
            if writer == 'exited':
                self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'])
            self.factory('dispatch', 'settle', d['dispatch'], '--authorized', '--reason', 'Verified inactive',
                         *(['--never-launched'] if writer != 'exited' else []))
        final = self.review('final', mode='light', writer='impl', reserve=True, approve=False)
        for writer in ('exited', 'impl'):
            self.factory('dispatch', 'prepare', final['path'], 'independent', '--assignment', 'review',
                         '--attempt', '1', '--writer', writer, '--body', self.root / 'summary',
                         status=1, violation='review_independence')
        self.approve_round(final['path'], self.final[1], reserve=True)
        self.assertEqual(self.gate(final)['producer_writers'], ['exited', 'impl'])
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
        self.factory('handoff', 'accept', producer, 'author-2', '2', '--writer', 'worker-author', '--digest', digest(valid))
        review = self.bound_review('final', 'ticket', 2, 'light', self.final[0], [valid])
        self.approve_round(review, self.final[1], reserve=True)
        final = dict(path=str(review), manifest=metadata(review)['manifest'], binding=metadata(review)['binding'],
                     revision=self.head)
        self.gate(final)
        self.check('light', [final])
        invalid.unlink()
        self.gate(final, 1)
        self.check('light', [final], publish=False, status=1)

    def test_tracked_light_owner_cannot_accept_own_work_or_carry_it_into_full(self):
        ticket, _ = self.tracked('Delivery', 'DEM-T-002')
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present', '--reason', 'Local')
        path = Path(self.factory('round', 'create', self.record, 'final', '3', '--mode', 'light',
                                 '--decision', 'Implement', '--binding', 'a' * 64)['round'])
        for role in ('author', 'fixer', 'verifier'):
            self.factory('dispatch', 'prepare', path, role, '--writer', 'orchestrator', '--assignment', role,
                         '--attempt', '1', '--body', self.root / 'summary', status=1, violation='review_independence')
        brief = self.delivery / 'ticket-run.md'
        pinned = brief.read_bytes()
        alternate = pinned.replace(b'owner: orchestrator\n', b'owner: coordinator\n')
        brief.write_bytes(alternate)
        original = self.publish(path, 'author', self.final[1], writer='orchestrator', accept=False)
        brief.write_bytes(pinned)
        dispatch = original.with_name('dispatch.md')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch), status=1, violation='review_independence')
        accept = ('handoff', 'accept', path, 'author-1', '1', '--writer', 'orchestrator', '--digest', digest(original))
        self.factory(*accept, status=1, violation='review_independence')
        brief.write_bytes(alternate)
        self.factory(*accept)
        self.originals['final', 'ticket'] = [original]
        review = self.bound_review('final', 'ticket', 4, 'light', self.final[0], [original])
        self.approve_round(review, self.final[1], reserve=True)
        final = {key: metadata(review)[key] for key in ('binding', 'manifest')}
        final.update(path=str(review), revision=self.head)
        self.gate(final)
        brief.write_bytes(brief.read_bytes().replace(b'owner: coordinator\n', b'owner: orchestrator\n'))
        self.factory('run', 'resume-check', self.record, status=1)
        self.gate(final, 1)
        self.check('light', [final], replay_required=False, status=1)
        self.done(ticket, 1)
        self.bound_review('code', 'ticket', 4, 'full', self.final[0], [original], violation='review_independence')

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
        second = self.publish(path, 'independent', self.final[1], attempt=2, writer='second', reserve=True)
        self.publish(path, 'independent', self.final[1], attempt=3, writer='third')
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


    def test_corrected_whole_ticket_can_switch_to_staged(self):
        architecture = self.review('architecture')
        old = [self.review(g) for g in ('tests', 'code')]
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Bad assertion', '--test-correction')
        for gate in ('tests', 'code'):
            self.review(gate, number=3, role='fixer', inputs=self.corrected(gate), writer=gate + '-fixer')
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Isolated baseline')
        rounds, staged = self.staged_rounds(architecture)
        rounds.append(self.review('code', 'cumulative', number=5))
        self.check('full', rounds, **staged, test_correction=True,
                   superseded_rounds=[{'path': r['path'], 'binding': r['binding']} for r in old])

    def staged_rounds(self, architecture):
        rounds = [architecture, self.review('tests', 'plan')]
        proofs = {}
        for scope, base, head in (('slice-01', self.base, self.first), ('slice-02', self.first, self.head)):
            before = self.bind(scope + '-baseline', base, f'{base} setup passed; expected count missing\n')
            after = self.bind(scope + '-candidate', head, f'{head} setup and behavior passed\n')
            assertion = self.retain(scope + '-test.py', 'assert count([]) == 0\n' if scope == 'slice-02'
                                    else 'assert count([1]) == 1\n')
            before[0].update(artifact=[assertion], technical_artifact=assertion['path'])
            rounds.append(self.review('tests', scope, inputs=before))
            if scope == 'slice-01':
                producer = self.factory('round', 'create', self.record, 'code', '1', '--scope', scope,
                                        '--decision', 'Implement slice', '--binding', 'a' * 64)['round']
                self.factory('dispatch', 'prepare', producer, 'fixer', '--assignment', 'bad-owner',
                             '--writer', 'orchestrator', '--attempt', '1', '--body', self.root / 'body.md', status=1)
            after[0]['baseline_revision'] = base
            rounds.append(self.review('code', scope, inputs=after, revision=head, prerequisite='implement-' + scope))
            proofs[scope] = {
                'baseline': 'red', 'baseline_revision': base, 'revision': head,
                'baseline_status': 'passed', 'baseline_setup_status': 'passed',
                'setup_status': 'passed', 'behavior_status': 'passed',
                'baseline_evidence': before[1]['path'], 'baseline_setup_evidence': before[1]['path'],
                'setup_evidence': after[1]['path'], 'behavior_evidence': after[1]['path'],
            }
        staged = {'staged': True, 'slices': list(proofs), 'slice_proofs': proofs,
                  'baseline': 'not_applicable', 'baseline_revision': self.base}
        self.rerun('cumulative')
        return rounds, staged

    def test_only_resolvable_green_or_bound_snapshot_unlocks_next_slice(self):
        self.review('architecture')
        self.review('tests', 'plan')
        self.review('tests', 'slice-01', inputs=self.with_test_file(self.bind('red', self.base, 'Expected failure')))
        candidate, log = self.bind('green', self.first, 'Setup and behavior passed')
        blob = subprocess.check_output(['git', 'rev-parse', 'HEAD:summary'], cwd=self.root, text=True).strip()
        for number, revision in enumerate(('f' * 40, blob), 2):
            bad = self.review('code', 'slice-01', number=number, inputs=({**candidate, 'revision': revision}, log))
            self.gate(bad, 1)
            self.matrix_dispatch(number, scope='slice-02', status=1)
        candidate, log = self.bind('snapshot-green', self.first, 'Snapshot setup and behavior passed')
        del candidate['revision']
        candidate['snapshot'] = {'summary': {'mode': '100644', 'artifact': self.artifacts[self.first]['path']}}
        good = self.review('code', 'slice-01', number=4, inputs=(candidate, log))
        self.gate(good)
        before, evidence = self.bind('next', self.first, 'Snapshot loaded; expected failure')
        before['revision'] = good['revision']
        # The next slice starts from the approved snapshot, which the factory protects.
        (self.root / 'summary').write_text('Show nonempty run counts\n')
        self.gate(self.review('tests', 'slice-02', number=4, inputs=self.with_test_file((before, evidence)), reserve=True))

    def test_unplanned_slice_cannot_poison_plan_or_prevent_revision(self):
        self.review('architecture')
        plan = self.review('tests', 'plan')
        self.gate(plan)
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        for gate in ('tests', 'code'):
            self.factory('round', 'create', self.record, gate, '1', '--scope', 'slice-03',
                         '--decision', 'Typo', '--binding', 'a' * 64, status=1, violation='invalid_gate')
            self.assertFalse((self.delivery / gate / 'slice-03/round-01/round.md').exists())
            self.assertEqual(brief.read_bytes(), before)
        self.gate(plan)
        self.factory('run', 'resume-check', self.record)
        revised = json.loads(Path(plan['manifest']).read_text())
        revised['slices'].insert(0, 'slice-03')
        matrix = self.retain('revised-plan.md', 'slice-03: load runs; slice-01: count runs; slice-02: empty runs')
        revised.update(artifact=[matrix], technical_artifact=matrix['path'])
        producer = Path(self.factory('round', 'create', self.record, 'tests', '5', '--scope', 'plan',
                                     '--decision', 'Revise plan', '--binding', plan['binding'])['round'])
        self.originals['tests', 'plan'].append(self.publish(producer, 'fixer', matrix, writer='planner'))
        path = self.bound_review('tests', 'plan', 6, 'full', revised, self.originals['tests', 'plan'])
        self.approve_round(path, None, reason='Reordered independent proof')
        self.matrix_dispatch(1, scope='slice-03')
        self.factory('run', 'resume-check', self.record)

    def test_staged_production_uses_approved_plan_and_preceding_green(self):
        self.matrix_dispatch(1, scope='plan', status=1)
        architecture = self.review('architecture')
        self.factory('round', 'create', self.record, 'tests', '1', '--scope', 'slice-01',
                     '--decision', 'Premature slice', '--binding', 'a' * 64, status=1)
        plan = self.review('tests', 'plan')
        before, evidence = self.bind('absence', self.base, 'Setup passed; summary entrypoint absent')
        before.update(proof={**self.baseline_proof(evidence), 'baseline': 'not_applicable'},
                      artifact=[self.test_file])
        tests = self.review('tests', 'slice-01', inputs=(before, evidence), reserve=True)
        self.gate(tests)
        self.matrix_dispatch(1, scope='slice-02', status=1)
        green = self.review('code', 'slice-01', inputs=self.bind('first-green', self.first, 'Summary passed'))
        d = self.matrix_dispatch(2, scope='slice-02', role='fixer')
        refs = metadata(Path(d['dispatch']))['approved_inputs']
        self.assertEqual(set(refs), {r['path'] for r in (architecture, plan, green)})
        self.factory('dispatch', 'inspect', d['dispatch'])
        newer = self.matrix_dispatch(3, scope='slice-02', role='fixer')
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1, violation='dispatch_stale')
        self.factory('dispatch', 'inspect', newer['dispatch'])
        d = newer
        self.publish(Path(green['path']), 'fresh-b', json.loads(Path(green['manifest']).read_text())['evidence'][0],
                     attempt=2)
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1)
        self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())

    def test_staged_correction_preserves_plan_and_prior_green(self):
        rounds, staged = self.staged_rounds(self.review('architecture'))
        rounds.append(self.review('code', 'cumulative', number=3))
        self.check('full', rounds, **staged)
        route = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Second assertion', '--test-correction')
        for flags in ([], ['--correction-scope', 'slice-03'], ['--correction-scope', 'ticket']):
            self.factory(*route, *flags, status=1, violation='invalid_gate')
        obsolete = self.retain('old-slice.log', 'Earlier second assertion failed')
        self.report(status='BLOCKED', evidence=[obsolete])
        event = self.factory(*route, '--correction-scope', 'slice-02')['renewals'][0]
        self.assertEqual(event['correction_scope'], 'slice-02')
        self.assertEqual([r['path'] for r in event['decisions']], [r['path'] for r in rounds[4:]])
        for entry in rounds[1:4]:
            self.gate(entry)
        for entry in rounds[4:]:
            self.gate(entry, 1)
        superseded = [{'path': r['path'], 'binding': r['binding']} for r in rounds[4:]]
        before = self.corrected('second-red', self.first)
        after = self.bind('second-green', self.head, 'Reran setup and GREEN on the second slice')
        after[0]['baseline_revision'] = self.first
        self.gate(self.review('tests', 'slice-02', number=3, role='fixer',
                              inputs=({**before[0], 'evidence': [obsolete]}, obsolete)), 1)
        rounds[4] = self.review('tests', 'slice-02', number=4, role='fixer', inputs=before)
        rounds[5] = self.review('code', 'slice-02', number=3, inputs=after)
        cumulative = self.bind('repeat', self.head, 'Cumulative rerun passed')
        rounds[6] = self.review('code', 'cumulative', number=5, inputs=cumulative)
        staged['slice_proofs']['slice-02'].update(baseline_evidence=before[1]['path'],
            baseline_setup_evidence=before[1]['path'], setup_evidence=after[1]['path'], behavior_evidence=after[1]['path'])
        self.check('full', rounds, **staged, test_correction=True, superseded_rounds=superseded,
                   checks=[{**c, 'evidence': cumulative[1]['path']} for c in self.checks])

    def test_unchanged_plan_only_reapproval_needs_no_execution(self):
        self.review('architecture')
        plan = self.review('tests', 'plan')
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Reassess plan',
                     '--test-correction', '--correction-scope', 'plan')
        self.gate(plan, 1)
        path = self.bound_review('tests', 'plan', 5, 'full', json.loads(Path(plan['manifest']).read_text()),
                                 self.originals['tests', 'plan'])
        self.approve_round(path, None, reason='Unchanged plan only')
        self.factory('gate', 'check', path, '--binding', plan['binding'])

    def test_staged_plan_slice_proofs_and_cumulative_review(self):
        rounds, staged = self.staged_rounds(self.review('architecture'))
        proofs = staged['slice_proofs']
        self.check('full', rounds, **staged, status=1)
        retry = ('retry', 'record', self.record, 'implement-slice-01', '--assignment', 'author-1',
                 '--attempt', '1', '--disposition')
        self.factory(*retry, 'unknown')
        self.review('code', 'cumulative', number=3, violation='invalid_gate')
        self.factory(*retry, 'resolved')
        rounds.append(self.review('code', 'cumulative', number=3))
        result = self.check('full', rounds, **staged)
        self.assertEqual({(r['gate'], r['scope']) for r in result['rounds']}, {
            ('architecture', 'ticket'), ('tests', 'plan'), ('code', 'cumulative'),
            ('tests', 'slice-01'), ('code', 'slice-01'), ('tests', 'slice-02'), ('code', 'slice-02'),
        })
        proofs['slice-01']['baseline_revision'] = self.first
        staged['baseline_revision'] = self.first
        checks = [{**check, 'revision': self.first} if check['name'] == 'baseline' else check
                  for check in self.checks]
        self.check('full', rounds, checks=checks, **staged, status=1)
        proofs['slice-01']['baseline_revision'] = self.base
        staged['baseline_revision'] = self.base
        proofs['slice-02']['behavior_evidence'] = proofs['slice-01']['behavior_evidence']
        self.check('full', rounds, **staged, status=1)
        docs = self.review('documentation', reserve=True)
        original = self.originals['documentation', 'ticket'][0]
        self.assertEqual(list(metadata(original)['approved_inputs']), [rounds[-1]['path']])
        self.gate(docs)

    def blocked_factory(self):
        # A new delivery pin explicitly associates a different Git repository.
        planning = self.root / 'planning'
        folder = ticket_project(planning)
        subprocess.run(['git', 'init', '-q'], cwd=planning, check=True)
        (planning / '.gitignore').write_text('.sdlc/orchestrations/\n')
        index = planning / '.sdlc/orchestrations/run-2/factory/factory-run.md'
        index.parent.mkdir(parents=True)
        index.write_text('# Factory run\n')
        (folder / 'intakes').mkdir()
        (folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE)
        ticket = folder / 'tickets/DEM-T-001-run-summary.md'
        ticket.write_text(TICKET + '\n## Notes\nWaiting for verification\n')
        directory = index.parent / 'DEM-T-001'
        directory.mkdir()
        branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=self.root, text=True).strip()

        def assignment(attempt, owner, **extra):
            dispatch = directory / ('ticket-dispatch.md' if attempt == 1 else f'ticket-dispatch-{attempt:02}.md')
            fields = dict(run='run-2', ticket='DEM-T-001', assignment=f'ticket-{attempt}', attempt=attempt,
                          writer='factory', orchestrator=owner, factory_run=str(index), repository=str(self.root),
                          record=str(directory / 'delivery.json'), outcome=str(directory / f'outcome-{attempt:02}.md'),
                          branch=branch, base=self.base, **extra)
            dispatch.write_text('---\n' + yaml.safe_dump(fields) + '---\nDeliver summary counts.\n')
            return dispatch

        original = assignment(1, 'original')
        self.owner = 'original'
        pin = self.factory('run', 'init', 'run-2', 'DEM-T-001', '--factory-run', index, '--owner', self.owner)
        self.record, self.delivery = Path(pin['record']), Path(pin['delivery_root'])
        self.factory('run', 'route', self.record, '--mode', 'light', '--predecessor', 'present',
                     '--replay-required', '--reason', 'Replay owner')
        self.round = Path(self.factory('round', 'create', self.record, 'final', '1', '--mode', 'light',
                                       '--binding', 'a' * 64, '--decision', 'Capture baseline')['round'])
        def transition(target, status=0):
            flags = ['--preflight'] if target == 'In Progress' else ['--manifest', self.root / 'closure.json'] if target == 'Done' else []
            result = factory_process.run([FACTORY, '--root', planning, 'ticket', 'transition', 'demo', 'DEM-T-001',
                                     '--authorize', '--reason', 'Waiting for verification' if target == 'Blocked' else 'Verified',
                                     '--to', target, *flags], capture_output=True)
            self.assertEqual(result.returncode, status, result.stdout)
        transition('In Progress')
        blocked = self.delivery / 'final-verification-report.md'
        claim = Path(str(original) + '.launch.json')
        outcome = directory / 'outcome-01.md'
        claim.write_text(json.dumps(dict(dispatch=str(original), record=str(self.record),
                                         name=self.owner, outcome=str(outcome))))
        self.block_body = self.root / 'verification.md'
        self.block_body.write_text('Waiting for verification. Reconcile the missing baseline before retrying.\n')
        self.block = ('assignment', 'block-ticket', self.record, '--attempt', '1', '--body', self.block_body)
        return planning, ticket, original, blocked, outcome, assignment, transition

    @process_policy.real_processes('crash-injection')
    def test_block_ticket_links_report_first_and_recovers_interrupted_publications(self):
        _, ticket, original, report, outcome, _, _ = self.blocked_factory()
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        evidence = self.retain('unresolved.log', 'No submission response')
        source = self.root / 'evidence.json'
        source.write_text(json.dumps([evidence]))
        args = (*self.block, '--evidence', source)
        self.factory('hold', 'record', self.record, 'unknown-submit', '--effect', 'demo')
        interrupt = '''
from pathlib import Path
import runpy, sys
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
def interrupt(event, args):
    if event == 'os.link' and Path(args[1]).name == 'outcome-01.md':
        raise OSError('outcome publication interrupted')
sys.addaudithook(interrupt)
runpy.run_path(sys.argv[0], run_name='__main__')
'''
        result = subprocess.run([sys.executable, '-c', interrupt, FACTORY, '--root', self.root, *args],
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('outcome publication interrupted', result.stdout)
        self.assertFalse(outcome.exists())
        self.assertEqual(metadata(brief)['reports'], [{'path': report.name, 'sha256': digest(report), 'after_rounds': 1}])
        self.factory(*self.block, status=1)  # Cannot replace the retained evidence with [].
        self.assertFalse(outcome.exists())
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, retry = pool.map(lambda _: self.factory(*args), range(2))
        self.assertEqual(first, retry)
        self.assertEqual((first['outcome_sha256'], first['report_sha256']), (digest(outcome), digest(report)))
        self.assertEqual(metadata(ticket)['status'], 'In Progress')
        self.factory('run', 'resume-check', self.record, status=1, violation='effect_unknown')
        for path in (outcome, report):
            fields = metadata(path)
            self.assertEqual((fields['status'], fields['writer'], fields['assignment'], fields['attempt']),
                             ('BLOCKED', 'original', 'ticket-1', 1))
            self.assertEqual(fields['evidence'], [evidence])
            self.assertEqual(fields['dispatch_sha256'], digest(original))
            self.assertIn('factoryBuild', fields)
            self.assertIn('factorySourceRevision', fields)
            self.assertTrue(path.read_bytes().endswith(self.block_body.read_bytes()))
        self.assertEqual((metadata(outcome)['report'], metadata(outcome)['report_sha256']),
                         (str(report), digest(report)))
        retained = {p: (p.stat().st_ino, p.read_bytes()) for p in (report, outcome, brief)}
        self.factory(*args)
        self.factory(*self.block, status=1)
        self.assertEqual({p: (p.stat().st_ino, p.read_bytes()) for p in retained}, retained)
        for path in (report, outcome):
            changed = retained[path][1] + b'Edited after publication'
            path.write_bytes(changed)
            self.factory(*args, status=1)
            self.assertEqual(path.read_bytes(), changed)
            path.write_bytes(retained[path][1])

        # Interruption after publishing the report, before linking it in the brief.
        outcome.unlink()
        brief.write_bytes(before)
        self.factory(*self.block, status=1)
        self.assertEqual(brief.read_bytes(), before)
        self.assertFalse(outcome.exists())
        self.assertEqual(self.factory(*args), first)
        self.assertEqual(brief.read_bytes(), retained[brief][1])
        self.assertEqual((report.stat().st_ino, report.read_bytes()), retained[report])
        self.assertEqual(outcome.read_bytes(), retained[outcome][1])
        self.assertFalse((self.delivery / 'final-verification-report-02.md').exists())

    def test_block_ticket_rejects_conflicts_before_creating_either_record(self):
        planning, _, original, report, outcome, assignment, _ = self.blocked_factory()
        wrong_tree = factory_process.run([FACTORY, '--root', planning, *self.block], capture_output=True, timeout=10)
        self.assertEqual(wrong_tree.returncode, 1, wrong_tree.stdout + wrong_tree.stderr)
        claim = Path(str(original) + '.launch.json')
        identity = json.loads(claim.read_text())
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        self.factory(*self.block[:4], '2', *self.block[5:], status=1)
        for path, change in ((claim, None), (claim, b'{}'),
                             (claim, json.dumps(dict(identity, name='another')).encode()),
                             (claim, json.dumps(dict(identity, attempt=2)).encode()),
                             (original, original.read_bytes() + b'drift'), (self.block_body, b'  \n')):
            with self.subTest(path=path):
                saved = path.read_bytes()
                if change is None:
                    path.unlink()
                else:
                    path.write_bytes(change)
                self.factory(*self.block, status=1)
                path.write_bytes(saved)
        source = self.root / 'evidence.json'
        item = self.retain('waiting.log', 'Missing baseline')
        source.write_text(json.dumps([dict(item, sha256='0' * 64)]))
        self.factory(*self.block, '--evidence', source, status=1, violation='invalid_evidence')
        source.write_text('[]')
        alias = self.root / 'alias'
        for path, target, options in ((alias, source, ['--evidence', alias]), (report, self.block_body, []),
                                      (outcome, self.block_body, [])):
            path.symlink_to(target)
            self.factory(*self.block, *options, status=1)
            self.assertTrue(path.is_symlink())
            path.unlink()
        outcome.write_text('Existing original')
        self.factory(*self.block, status=1)
        self.assertEqual(outcome.read_text(), 'Existing original')
        outcome.unlink()
        assignment(2, 'replacement')
        self.factory(*self.block, status=1)
        self.assertEqual(brief.read_bytes(), before)
        self.assertFalse(outcome.exists())
        self.assertFalse(report.exists())

    def block_for_unconfirmed_replay(self, transition):
        transition('Blocked', status=1)
        self.factory(*self.block, status=1, violation='recovery_required')
        self.factory('hold', 'record', self.record, 'unconfirmed-replay', '--effect', 'demo')
        transition('Blocked')
        handoff = self.factory(*self.block)
        proof = self.retain('replay-resolution.log', 'No submission occurred')
        self.factory('hold', 'resolve', self.record, 'unconfirmed-replay', '--authorized',
                     '--evidence', proof['path'], '--sha256', proof['sha256'])
        return handoff

    def test_rejected_producer_cannot_take_ownership(self):
        _, _, _, _, outcome, assignment, transition = self.blocked_factory()
        original = self.publish(self.round, 'author', self.capture_evidence(self.round), accept=False, reserve=True)
        self.factory('dispatch', 'settle', original.with_name('dispatch.md'), '--authorized', '--reject-incomplete',
                     '--writer-inactive', '--digest', digest(original), '--reason', 'Missing replay')
        self.block_for_unconfirmed_replay(transition)
        replacement = assignment(2, 'worker-author', resume_outcome_sha256=digest(outcome))
        self.factory('run', 'handover', self.record, '--attempt', '2', '--owner', 'worker-author',
                     '--dispatch-sha256', digest(replacement), status=1, violation='review_independence')

    def test_schedule_blocked_requires_current_reconciled_pin_and_normal_gates(self):
        planning, ticket, original, blocked, outcome, assignment, transition = self.blocked_factory()
        pending = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'pending',
                               '--writer', 'worker', '--attempt', '1', '--body', self.block_body)
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'])
        handoff = self.block_for_unconfirmed_replay(transition)
        manifest = planning / 'schedule.json'
        item = dict(id='DEM-T-001', status='Blocked', queue=None, confirmed=True, planning_verified=True,
                    active=False, pi_authorized=False, dependencies=[], writes=[str(ticket)], effects=['demo'])
        resume = ['--resume-blocked', self.record, '1', digest(original), handoff['outcome_sha256']]

        def check(*flags, expected=1, holds=(), others=(), **changes):
            manifest.write_text(json.dumps(dict(limit=2, tickets=[dict(item, **changes), *others], holds=holds)))
            proc = factory_process.run([FACTORY, '--root', planning, 'schedule', 'check', manifest,
                                   '--ticket', item['id'], *flags], capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            return json.loads(proc.stdout)['data']

        check()
        check(*resume)
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--reason', 'Worker confirmed gone')
        self.assertEqual(check(*resume, expected=0)['resumed'][item['id']]['record'], str(self.record))
        check(*resume, *resume)
        for changes in (dict(active=True), dict(confirmed=False), dict(planning_verified=False),
                        dict(queue='process-improvement'), dict(dependencies=[dict(id='dep', verified=False)]),
                        dict(holds=[dict(attempt='demo-1', state='unknown', effects=['demo'])]),
                        dict(others=[dict(item, id='active', active=True)])):
            with self.subTest(changes=changes):
                self.assertIn(item['id'], check(*resume, **changes)['held'])
        for state in ('Ready', 'In Progress', 'Draft', 'Done'):
            check(*resume, status=state)
        other = dict(item, id='other', status='Ready', writes=[], effects=[])
        check(*resume, id='wrong')
        check(*resume, others=[dict(other, active=True), dict(other, id='third', active=True)])
        check(*resume, '--ticket', 'other', others=[dict(other, effects=['demo'])])
        check(*resume, '--ticket', 'other', others=[other], expected=0)
        for i, bad in enumerate((self.record.with_name('missing.json'), '2', '0' * 64, '1' * 64), 1):
            check(*resume[:i], bad, *resume[i+1:])
        claim = Path(str(original) + '.launch.json')
        identity = json.loads(claim.read_text())
        for path, changed in ((claim, json.dumps(dict(identity, state='unknown')).encode()),
                              (claim, json.dumps(dict(identity, name='another')).encode()),
                              (claim, b'{}'), (claim, None),
                              (outcome, None), (original, original.read_bytes() + b'drift'),
                              (blocked, blocked.read_bytes() + b'drift'),
                              (ticket, ticket.read_bytes().replace(b'status: Blocked', b'status: Ready'))):
            with self.subTest(path=path):
                saved = path.read_bytes()
                if changed is None:
                    path.unlink()
                else:
                    path.write_bytes(changed)
                check(*resume)
                path.write_bytes(saved)
        saved = outcome.read_bytes()
        for changed in (saved.replace(b'BLOCKED', b'COMPLETE'), saved.replace(b'ticket-1', b'ticket-2'),
                        saved.replace(digest(blocked).encode(), b'0' * 64)):
            outcome.write_bytes(changed)
            check(*resume[:-1], digest(outcome))
        outcome.write_bytes(saved)
        self.factory('hold', 'record', self.record, 'unknown-demo', '--effect', 'demo')
        check(*resume)
        proof = self.retain('resolution.log', 'No submission occurred')
        self.factory('hold', 'resolve', self.record, 'unknown-demo', '--authorized',
                     '--evidence', proof['path'], '--sha256', proof['sha256'])
        replacement = assignment(2, 'replacement')
        check(*resume)
        handover = ('run', 'handover', self.record, '--attempt', '2', '--owner', 'replacement', '--dispatch-sha256')
        self.factory(*handover, digest(replacement), status=1, violation='invalid_resume')
        assignment(2, 'replacement', resume_outcome_sha256=digest(outcome))
        outcome.write_bytes(saved + b'drift')
        self.factory(*handover, digest(replacement), status=1, violation='invalid_resume')

    def test_separate_planning_done_after_block_rejection_snapshot_and_checkpoint(self):
        _, ticket, original, blocked, outcome, assignment, transition = self.blocked_factory()
        self.factory(*self.block)
        transition('Blocked')
        self.reports = 1
        retained = blocked.read_bytes()
        self.assertEqual(self.factory('run', 'resume-check', self.record)['report']['status'], 'BLOCKED')
        replacement = assignment(2, 'replacement', resume_outcome_sha256=digest(outcome))
        handover = ('run', 'handover', self.record, '--attempt', '2', '--owner', 'replacement', '--dispatch-sha256')
        self.factory(*handover, digest(original), status=1, violation='dispatch_identity')
        self.factory(*handover, digest(replacement))
        self.factory(*handover, digest(replacement), status=1, violation='dispatch_identity')
        resumed = self.factory('run', 'resume-check', self.record)
        self.assertEqual((resumed['owner'], resumed['report']['writer']), ('replacement', 'original'))
        self.factory(*self.block, status=1, violation='dispatch_identity')
        (self.root / 'report.json').write_text(json.dumps(dict(writer=self.owner, status='BLOCKED')))
        self.factory('artifact', 'publish', self.record, 'final-verification-report-02.md',
                     '--fields', self.root / 'report.json', '--body', self.root / 'verification.md',
                     status=1, violation='writer_mismatch')
        self.owner = 'replacement'
        self.report(status='BLOCKED')
        transition('In Progress')
        self.base = self.head
        self.requirements = self.retain('ticket.txt', 'Display all runs')
        test = self.retain('test_summary.py', 'assert summary([]) == 0\n')
        def candidate(text, number, role, verdict):
            (self.root / 'summary').write_text(text)
            artifact = self.retain(f'candidate-{number}', text)
            evidence = self.retain(f'log-{number}', f'{artifact["sha256"]}: baseline RED; setup and behavior passed')
            inputs = {'requirements': [self.requirements], 'artifact': [artifact, test], 'evidence': [evidence],
                      'technical_artifact': test['path'],
                      'snapshot': {'summary': {'artifact': artifact['path'], 'mode': '100644'}, 'removed': None},
                      'baseline_revision': self.base}
            entry = self.review('final', mode='light', inputs=(inputs, evidence), number=number, role=role, verdict=verdict)
            self.checks = [{'name': name, 'status': 'passed', 'evidence': evidence['path'],
                            'revision': self.base if name == 'baseline' else entry['revision']}
                           for name in ('baseline', 'setup', 'behavior', 'replay')]
            return entry
        rejected = candidate('Incorrect counts', 2, 'author', 'REQUEST_CHANGES')
        for owner in ('original', 'replacement'):
            self.factory('dispatch', 'prepare', rejected['path'], 'independent', '--writer', owner,
                         '--attempt', '2', '--assignment', 'conflict', '--body', self.root / 'body.md',
                         status=1, violation='review_independence')
        self.gate(rejected, 1)
        final = candidate('All counts', 3, 'fixer', 'APPROVED')
        self.gate(final)
        self.check('light', [final], revision=final['revision'], publish=False, status=1)
        self.check('light', [final], revision=final['revision'])
        (self.root / 'summary').write_text('post-review drift')
        self.check('light', [final], revision=final['revision'], publish=False, status=1)
        (self.root / 'removed').write_text('unexpected')
        (self.root / 'summary').write_text('All counts')
        self.check('light', [final], revision=final['revision'], publish=False, status=1)
        (self.root / 'removed').unlink()
        self.head = self.commit_summary('All counts')
        for check in self.checks[1:]:
            check['revision'] = self.head
        self.factory('hold', 'record', self.record, 'replay-1', '--effect', 'summary')
        self.check('light', [final], status=1)
        transition('Done', 1)
        self.factory('run', 'resume-check', self.record, status=1)
        proof = self.retain('target.log', 'Independent local target observed replay-1 success')
        self.factory('hold', 'resolve', self.record, 'replay-1', '--authorized', '--evidence', proof['path'], '--sha256', proof['sha256'])
        self.factory('run', 'resume-check', self.record)
        self.check('light', [final], publish=False)
        transition('Done')
        self.assertEqual(metadata(ticket)['status'], 'Done')
        self.assertEqual(blocked.read_bytes(), retained)
        self.assertEqual(metadata(self.delivery / 'final-verification-report-02.md')['writer'], 'replacement')
        replacement.write_text(replacement.read_text() + 'Changed instructions\n')
        self.factory('run', 'resume-check', self.record, status=1, violation='dispatch_digest')
        self.check('light', [final], publish=False, status=1)
