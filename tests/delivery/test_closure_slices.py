"""Staged proof: the approved plan, slice tests and GREEN, and the cumulative review."""
import json
from pathlib import Path
import subprocess
import sys
from unittest import mock

from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import metadata

sys.path.insert(0, str(FACTORY.parent))
from factorylib._layout import layout
from factorylib.cli.gate import delivery_route
from factorylib.core import Failure
from factorylib.delivery.ticket import read_brief


class ClosureSliceTest(ClosureFixture):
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
            self.review('code', 'slice-01', number=number, inputs=(bad, log), violation='review_preflight')
            self.matrix_dispatch(number, scope='slice-02', status=1)
        self.gate(self.review('code', 'slice-01', number=5, inputs=(current, log)))
        self.matrix_dispatch(5, scope='slice-02')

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

    def test_only_resolvable_green_or_bound_snapshot_unlocks_next_slice(self):
        self.review('architecture')
        self.review('tests', 'plan')
        self.review('tests', 'slice-01', inputs=self.with_test_file(self.bind('red', self.base, 'Expected failure')))
        candidate, log = self.bind('green', self.first, 'Setup and behavior passed')
        blob = subprocess.check_output(['git', 'rev-parse', 'HEAD:summary'], cwd=self.root, text=True).strip()
        # An unknown commit is refused by gate check.
        self.gate(self.review('code', 'slice-01', number=2, inputs=({**candidate, 'revision': 'f' * 40}, log)), 1)
        self.matrix_dispatch(2, scope='slice-02', status=1)
        # The same log, already bound to another candidate, is not GREEN of this one: refused before review.
        self.review('code', 'slice-01', number=3, inputs=({**candidate, 'revision': blob}, log),
                    violation='review_preflight')
        self.matrix_dispatch(3, scope='slice-02', status=1)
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
        self.review('tests', 'slice-02', number=3, role='fixer', inputs=({**before[0], 'evidence': [obsolete]}, obsolete),
                    violation='review_preflight')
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
        self.check_waiting_route()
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
        # No producer dispatches on the cumulative review: admission refuses one before it verifies the slices, all
        # approved here (Astra review of #186).
        producer = self.factory('round', 'create', self.record, 'code', '20', '--scope', 'cumulative',
                                '--decision', 'Rework the cumulative candidate', '--binding', 'a' * 64)['round']
        self.factory('dispatch', 'prepare', producer, 'fixer', '--assignment', 'cumulative-fix', '--writer', 'worker',
                     '--attempt', '1', '--body', self.root / 'body.md', status=1, violation='invalid_round')

    def check_waiting_route(self):
        """The decision an objective waits on (#185): the gate sequence before its own, with the plan's slices, as
        GateRound's production_prefix orders it, and admission's own checks find the decisions before it current."""
        opened = layout('open', str(self.record), '--worktree', str(self.root))
        brief = read_brief(Path(opened['ticket_run']))[0]
        order = [('architecture', 'ticket'), ('tests', 'plan'), ('tests', 'slice-01'), ('code', 'slice-01'),
                 ('tests', 'slice-02'), ('code', 'slice-02'), ('code', 'cumulative')]
        for pending in (('tests', 'plan'), ('code', 'slice-01'), ('tests', 'slice-02')):
            with self.subTest(pending=pending):
                route = delivery_route(opened, brief, [dict(gate=pending[0], scope=pending[1])])
                self.assertEqual(route, {key: (pending, True) if order.index(pending) < order.index(key) else None
                                         for key in order})
        # Where admission refuses the review's binding to its predecessors' current verdicts, the earlier decision
        # comes first, so nothing waits on the review (Astra review of #186).
        refused = Failure('invalid_gate', 'Review requires current predecessor approvals')
        with mock.patch('factorylib.cli.gate.check_predecessor_approvals', side_effect=refused):
            route = delivery_route(opened, brief, [dict(gate='code', scope='slice-01')])
        self.assertEqual(route[('code', 'cumulative')], (('code', 'slice-01'), False))
        # An unreadable plan withholds every wait rather than failing inspection: the plan's review reports its
        # reconciliation, and admission refuses as before (Opus and Astra reviews of #186).
        links = [Path(opened['delivery_root']) / link for link in brief['rounds']]
        plan = [link for link in links if (metadata(link)['gate'], metadata(link)['scope']) == order[1]][-1]
        manifest = Path(opened['delivery_root']) / metadata(plan)['manifest']
        hidden = manifest.with_name(manifest.name + '.hidden')
        manifest.rename(hidden)
        try:
            route = delivery_route(opened, brief, [dict(gate='tests', scope='plan')])
        finally:
            hidden.rename(manifest)
        self.assertFalse(any(found and found[1] for found in (route or {}).values()))
