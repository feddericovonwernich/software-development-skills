"""Deliveries reviewed through every gate up to closure."""
import json
from pathlib import Path
import subprocess

import yaml

from support import factory_process
from support.cli import FACTORY
from support.handoff import HandoffFixture, digest, metadata
from support.vault import TICKET, INTAKE, ticket_project


class ClosureFixture(HandoffFixture):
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

    def matrix_dispatch(self, number, *, scope='ticket', status=0, role='author'):
        path = self.factory('round', 'create', self.record, 'tests', str(number), '--scope', scope,
                            '--decision', 'Produce tests', '--binding', 'a' * 64)['round']
        body = self.root / 'test-task.md'
        body.write_text('Check empty counts against approved design.')
        return self.factory('dispatch', 'prepare', path, role, '--assignment', f'matrix-{number}',
                            '--attempt', '1', '--writer', 'test-worker', '--body', body, status=status)

    def code_dispatch(self, number, writer='worker', status=0, prerequisite='compile', role='author', violation=None):
        path = self.factory('round', 'create', self.record, 'code', str(number),
                            '--decision', 'Implement', '--binding', 'a' * 64)['round']
        return self.factory('dispatch', 'prepare', path, role, '--assignment', f'writer-{number}',
                            '--attempt', str(number), '--writer', writer, '--body', self.root / 'body.md',
                            '--prerequisite', prerequisite, status=int(bool(status or violation)),
                            violation=violation)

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
