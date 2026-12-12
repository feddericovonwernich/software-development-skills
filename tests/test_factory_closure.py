import json
from pathlib import Path
import subprocess

from test_factory_handoff import HandoffFixture, digest, metadata
from test_factory_cli import FACTORY, project
from test_factory_vault import TICKET, INTAKE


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

    def setUp(self):
        super().setUp()
        self.artifacts = {}
        self.originals = {}
        self.reports = 0
        self.base = self.commit_summary('No summary\n')
        self.first = self.commit_summary('Show nonempty run counts\n')
        self.head = self.commit_summary('Show all run counts, including zero\n')
        self.requirements = self.retain('requirements.txt', 'Show the local run count even when zero.\n')
        self.final = self.bind('final', self.head, f'{self.base} baseline: count missing\n'
                                                  f'{self.head} setup, behavior and replay passed\n')
        self.checks = [{'name': name, 'status': 'passed', 'evidence': self.final[1]['path'],
                        'revision': self.base if name == 'baseline' else self.head}
                       for name in ('baseline', 'setup', 'behavior', 'replay')]

    def review(self, gate, scope='ticket', *, mode='full', number=2, inputs=None, revision=None, approve=True,
               verdict='APPROVED', role='author', checklist=False):
        if not metadata(self.delivery / 'ticket-run.md')['routes']:
            self.factory('run', 'route', self.record, '--mode', mode, '--replay-required',
                         '--reason', 'Demo replay owner', *(['--checklist'] if checklist else []))
        bound, evidence = inputs or self.final
        bound = dict(bound)
        if scope == 'plan':
            bound.update(slices=['slice-01', 'slice-02'], evidence=[])
        if scope.startswith('slice-'):
            names = ('baseline', 'baseline_setup') if gate == 'tests' else ('setup', 'behavior')
            proof = {name + '_status': 'passed' for name in names}
            proof.update({name + '_evidence': evidence['path'] for name in names})
            if gate == 'tests':
                proof['baseline'] = 'red'
            bound['proof'] = proof
        originals = self.originals.setdefault((gate, scope), [])
        if not checklist and scope != 'cumulative':
            producer = Path(self.factory('round', 'create', self.record, gate, str(2 * number - 1), '--scope', scope,
                                         '--mode', mode, '--decision', 'Produce inputs', '--binding', 'a' * 64)['round'])
            originals.append(self.publish(producer, role, evidence))
        if gate == 'code':
            if scope != 'ticket':
                originals = self.originals.get(('code', 'ticket'), []) + originals
            originals = self.originals.get(('final', 'ticket'), []) + originals
        path = self.bound_review(gate, scope, 2 * number, mode, bound, originals, checklist=checklist)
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
        source.write_text(json.dumps(dict(writer='orchestrator', **fields)))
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
        final = self.review('final', mode='light', checklist=True)
        checklist = self.check('checklist', [final])
        self.assertEqual([c['name'] for c in checklist['checks']], ['setup', 'behavior', 'replay'])
        self.check('checklist', [final], review_mode='full', status=1)
        self.check('checklist', [final], test_correction=True, status=1)

    def test_unapproved_rounds_cannot_be_recorded_as_renewals(self):
        a = self.review('architecture', approve=False)
        command = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Contract contradiction')
        self.factory(*command, '--architecture-drift', status=1)
        self.approve_round(a['path'], self.final[1])
        self.review('tests', verdict='REQUEST_CHANGES')
        self.factory(*command, '--test-correction', status=1)
        self.assertEqual(metadata(self.delivery / 'ticket-run.md')['renewals'], [])

    def test_gate_requires_predecessors_and_current_approval_after_rejection(self):
        code = self.review('code')
        self.gate(code, 1)
        architecture = self.review('architecture')
        self.gate(architecture)
        rejected = self.review('architecture', number=3, verdict='REQUEST_CHANGES')
        self.gate(architecture, 1)
        self.gate(rejected, 1)
        self.gate(self.review('architecture', number=4, role='fixer'))
        self.factory('run', 'route', self.record, '--mode', 'full', '--staged', '--reason', 'Isolate preserved work')
        self.gate(self.review('tests', 'plan'))
        self.gate(self.review('tests', 'slice-02'), 1)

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
        self.publish(path, 'contextual-a', self.final[1], writer='worker-author')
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
        inputs = {**self.final[0], 'artifact': [art],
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

    def test_late_prerequisite_verdict_requires_new_dependent_reviews(self):
        a = self.review('architecture', approve=False)
        t, c = self.review('tests'), self.review('code')
        self.gate(c, 1)
        self.approve_round(a['path'], self.final[1])
        self.gate(c, 1)
        self.check('full', [a, t, c], status=1)
        t = self.review('tests', number=3)
        self.gate(c, 1)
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

    def test_held_prepared_dispatch_is_not_launchable(self):
        c = self.review('code')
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

    def test_full_drift_and_test_correction_need_current_affected_gates(self):
        old_architecture = self.review('architecture', number=1)
        old_tests = self.review('tests', number=1)
        old_code = self.review('code', number=1)
        self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'Invalid baseline and contract',
                     '--architecture-drift', '--test-correction')
        self.gate(old_architecture, 1)
        architecture = self.review('architecture')
        tests = self.review('tests')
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


    def test_staged_plan_slice_proofs_and_cumulative_review(self):
        rounds = [self.review('architecture'), self.review('tests', 'plan')]
        proofs = {}
        for scope, base, head in (('slice-01', self.base, self.first), ('slice-02', self.first, self.head)):
            before = self.bind(scope + '-baseline', base, f'{base} setup passed; expected count missing\n')
            after = self.bind(scope + '-candidate', head, f'{head} setup and behavior passed\n')
            rounds.append(self.review('tests', scope, inputs=before))
            after[0]['baseline_revision'] = base
            rounds.append(self.review('code', scope, inputs=after, revision=head))
            proofs[scope] = {
                'baseline': 'red', 'baseline_revision': base, 'revision': head,
                'baseline_status': 'passed', 'baseline_setup_status': 'passed',
                'setup_status': 'passed', 'behavior_status': 'passed',
                'baseline_evidence': before[1]['path'], 'baseline_setup_evidence': before[1]['path'],
                'setup_evidence': after[1]['path'], 'behavior_evidence': after[1]['path'],
            }
        staged = {'staged': True, 'slices': list(proofs), 'slice_proofs': proofs,
                  'baseline': 'not_applicable', 'baseline_revision': self.base}
        self.check('full', rounds, **staged, status=1)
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

    def test_separate_planning_done_after_block_rejection_snapshot_and_checkpoint(self):
        # A new delivery pin explicitly associates a different Git repository.
        planning = self.root / 'planning'
        folder = project(planning)
        subprocess.run(['git', 'init', '-q'], cwd=planning, check=True)
        (planning / '.gitignore').write_text('.sdlc/orchestrations/\n')
        index = planning / '.sdlc/orchestrations/run-2/factory/factory-run.md'
        index.parent.mkdir(parents=True)
        index.write_text('# Factory run\n')
        (folder / 'intakes').mkdir()
        (folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE)
        ticket = folder / 'tickets/DEM-T-001-run-summary.md'
        ticket.write_text(TICKET + '\n## Notes\nWaiting for verification\n')
        pin = self.factory('run', 'init', 'run-2', 'DEM-T-001', '--factory-run', index)
        self.record, self.delivery = Path(pin['record']), Path(pin['delivery_root'])
        self.factory('run', 'route', self.record, '--mode', 'light', '--replay-required', '--reason', 'Replay owner')
        self.round = Path(self.factory('round', 'create', self.record, 'final', '1', '--mode', 'light',
                                       '--binding', 'a' * 64, '--decision', 'Capture baseline')['round'])
        def transition(target, status=0):
            flags = ['--preflight'] if target == 'In Progress' else ['--manifest', self.root / 'closure.json'] if target == 'Done' else []
            result = subprocess.run([FACTORY, '--root', planning, 'ticket', 'transition', 'demo', 'DEM-T-001',
                                     '--authorize', '--reason', 'Waiting for verification' if target == 'Blocked' else 'Verified',
                                     '--to', target, *flags], capture_output=True)
            self.assertEqual(result.returncode, status, result.stdout)
        transition('In Progress')
        transition('Blocked')
        blocked = self.report(status='BLOCKED')
        retained = blocked.read_bytes()
        self.assertEqual(self.factory('run', 'resume-check', self.record)['report']['status'], 'BLOCKED')
        transition('In Progress')
        self.base = self.head
        self.requirements = self.retain('ticket.txt', 'Display all runs')
        def candidate(text, number, role, verdict):
            (self.root / 'summary').write_text(text)
            artifact = self.retain(f'candidate-{number}', text)
            evidence = self.retain(f'log-{number}', 'Baseline RED; setup and behavior passed')
            inputs = {'requirements': [self.requirements], 'artifact': [artifact], 'evidence': [evidence],
                      'snapshot': {'summary': {'artifact': artifact['path'], 'mode': '100644'}, 'removed': None},
                      'baseline_revision': self.base}
            entry = self.review('final', mode='light', inputs=(inputs, evidence), number=number, role=role, verdict=verdict)
            self.checks = [{'name': name, 'status': 'passed', 'evidence': evidence['path'],
                            'revision': self.base if name == 'baseline' else entry['revision']}
                           for name in ('baseline', 'setup', 'behavior', 'replay')]
            return entry
        rejected = candidate('Incorrect counts', 2, 'author', 'REQUEST_CHANGES')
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
