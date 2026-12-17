"""Deliveries with bound evidence, reviewed rounds, reports and closure checks."""
import json
from pathlib import Path
import subprocess

from support.handoff import HandoffFixture, digest, metadata
from support.vault import TICKET, INTAKE, ticket_project


class ClosureReviews(HandoffFixture):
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
        """Capture a run's output file into the evidence directory, which retains it under its digest (ADR-025)."""
        source = self.root / name
        source.write_text(text)
        dest = (self.round.parent / 'evidence').relative_to(self.delivery)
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
        self.retain_inputs()

    def retain_inputs(self):
        """Retain the requirements, design and final proof in the current delivery root."""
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

    def snapshot(self, test, evidence, implementation=None):
        files = {'summary': implementation or self.artifacts[self.head], 'test_summary.py': test}
        for name, entry in files.items():
            (self.root / name).write_bytes((self.delivery / entry['path']).read_bytes())
        return dict(requirements=[self.requirements], artifact=list(files.values()), evidence=[evidence],
                    baseline_revision=self.base, technical_artifact=test['path'],
                    snapshot={k: dict(mode='100644', artifact=v['path']) for k, v in files.items()}), evidence
