"""Test corrections: protected approved tests, corrected tests and the current GREEN."""
import json
from pathlib import Path

import yaml

from support.closure_reviews import ClosureReviews
from support.handoff import digest, metadata


class ClosureCorrections(ClosureReviews):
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
