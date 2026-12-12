import json
from pathlib import Path
import subprocess

from test_factory_handoff import HandoffFixture


class FactoryClosureTest(HandoffFixture):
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
        retained = self.retain(name + '.json', json.dumps(inputs))
        manifest = self.delivery / retained['path']
        binding = self.factory('binding', 'inspect', self.record, manifest)['binding']
        return {'manifest': str(manifest), 'binding': binding}, evidence

    def setUp(self):
        super().setUp()
        self.artifacts = {}
        self.base = self.commit_summary('No summary\n')
        self.first = self.commit_summary('Show nonempty run counts\n')
        self.head = self.commit_summary('Show all run counts, including zero\n')
        self.requirements = self.retain('requirements.txt', 'Show the local run count even when zero.\n')
        self.final = self.bind('final', self.head, f'{self.base} baseline: count missing\n'
                                                  f'{self.head} setup, behavior and replay passed\n')
        self.checks = [{'name': name, 'status': 'passed', 'evidence': self.final[1]['path'],
                        'revision': self.base if name == 'baseline' else self.head}
                       for name in ('baseline', 'setup', 'behavior', 'replay')]

    def review(self, gate, scope='ticket', *, mode='full', number=2, inputs=None, revision=None, approve=True):
        bound, evidence = inputs or self.final
        created = self.factory('round', 'create', self.record, gate, str(number), '--scope', scope, '--mode', mode,
                               '--decision', f'Approve {gate} for {scope}?', '--binding', bound['binding'])
        if approve:
            self.approve_round(created['round'], evidence=evidence)
        entry = {**bound, 'path': created['round']}
        if gate in ('code', 'final'):
            entry['revision'] = revision or self.head
        return entry

    def check(self, mode, rounds, *, status=0, **changes):
        data = {'record': str(self.record), 'ticket': 'DEM-T-001', 'revision': self.head, 'mode': mode,
                'rounds': rounds, 'replay_required': True, 'staged': False, 'architecture_drift': False,
                'test_correction': False, 'checks': self.checks}
        if mode == 'checklist':
            data.update(review_mode='light', checks=self.checks[1:])
        else:
            data.update(baseline='red', baseline_revision=self.base)
        path = self.root / 'closure.json'
        path.write_text(json.dumps({**data, **changes}))
        return self.factory('closure', 'check', path, status=status)

    def test_light_and_verification_only_checklist_require_current_final_approval(self):
        final = self.review('final', mode='light', approve=False)
        self.check('light', [final], status=1)
        self.approve_round(final['path'], evidence=self.final[1])
        result = self.check('light', [final])
        self.assertEqual(result['rounds'][0]['inspection']['inputs']['evidence'], [self.final[1]])
        checklist = self.check('checklist', [final])
        self.assertEqual([c['name'] for c in checklist['checks']], ['setup', 'behavior', 'replay'])
        self.check('checklist', [final], review_mode='full', status=1)
        self.check('checklist', [final], test_correction=True, status=1)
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

    def test_full_drift_and_test_correction_need_current_affected_gates(self):
        old_architecture = self.review('architecture', number=1, approve=False)
        old_tests = self.review('tests', number=1, approve=False)
        old_code = {'path': str(self.round), 'binding': 'a' * 64}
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
        self.check('full', [architecture, tests, code, documentation], docs_required=True)
        self.review('code', number=3, approve=False)
        self.check('full', [architecture, tests, code], status=1)


    def test_staged_plan_slice_proofs_and_cumulative_review(self):
        rounds = [self.review('architecture'), self.review('tests', 'plan')]
        proofs = {}
        for scope, base, head in (('slice-01', self.base, self.first), ('slice-02', self.first, self.head)):
            before = self.bind(scope + '-baseline', base, f'{base} setup passed; expected count missing\n')
            after = self.bind(scope + '-candidate', head, f'{head} setup and behavior passed\n')
            rounds.append(self.review('tests', scope, inputs=before))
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
