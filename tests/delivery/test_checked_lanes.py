"""What a checked round asks of the lanes, the route and the rounds around it (ADR-051)."""
from pathlib import Path

from factorylib.cli import _checked, _lanes, _review_status
from factorylib._layout import layout
from factorylib.delivery.retry import reset_lane
from factorylib.delivery.ticket import read_brief
from support.checked import FIXER_CHECK, CheckedFixture, finding, item, ref
from support.handoff import digest, metadata


class CheckedLanesTest(CheckedFixture):
    def route(self, *flags, **expected):
        return self.call('run', 'route', self.record, '--mode', 'full', '--predecessor', 'present', '--replay-required',
                         '--reason', 'Slices', *flags, **expected)

    def test_a_route_change_waits_for_the_checker_it_would_remove(self):
        """C3: a ruling that arrives after its decision left the route would decide nothing and be lost."""
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker = self.prepare_lane(path, 'checker')
        before = metadata(self.delivery_brief())['routes']
        self.route('--staged', status=1, violation='invalid_route')
        self.assertEqual(metadata(self.delivery_brief())['routes'], before)
        self.stalled(checker)
        again = self.prepare_lane(path, 'checker')
        self.stalled(again)
        self.route('--staged')
        # Nothing could ever spend a reservation of that lane now.
        offered = self.call('retry', 'inspect', self.record, 'tests-ticket-checker')
        self.assertTrue(offered['haltEquivalent'])
        self.assertFalse({'narrow', 'replace', 'upgrade', 'retain'}.intersection(offered['actions']), offered['actions'])
        nxt = dict(again, assignment='checker-new', attempt=again['attempt'] + 1)
        self.record_lane(nxt, 'strategy', '--reason', 'Another way', '--expected', 'A ruling', status=1, violation='invalid_route')
        # N3, B2: what the removed decision left goes to the next ruling of the same gate.
        found = self.owed('tests', 'plan')
        self.assertEqual([entry['ref'] for entry in found['findings']], [ref(a)])
        self.assertEqual(self.owed('code', 'slice-01')['findings'], [])

    def test_a_reserved_strategy_of_the_checker_holds_the_route_too(self):
        path = self.round_of_tests()
        self.both(path)
        for _ in range(2):
            self.stalled(self.prepare_lane(path, 'checker'))
        self.record_lane(dict(path=path, role='checker', assignment='checker-tests-round-02-3', attempt=3), 'strategy',
                         '--reason', 'Another way', '--expected', 'A ruling')
        self.route('--staged', status=1, violation='invalid_route')

    def test_the_checker_has_a_budget_of_its_own(self):
        """O7, A8: its stalls halt no other lane, the snapshot stays closed, and its end is the owner's decision."""
        path = self.round_of_tests()
        self.both(path)
        for _ in range(2):
            self.stalled(self.prepare_lane(path, 'checker'))
        self.prepare_lane(path, 'checker', status=1, violation='retry_halted')
        self.prepare_lane(path, 'fresh-b', status=1, violation='review_closed')
        budgets = self.statuses()['tests', 'ticket']['budgets']
        self.assertEqual([budgets[role]['retry']['haltEquivalent'] for role in ('checker', 'contextual-a', 'fresh-b')], [True, False, False])
        # A lane never leaves its own prerequisite.
        body = self.reviews.root / 'body.md'
        self.call('dispatch', 'prepare', path, 'checker', '--assignment', 'other', '--attempt', '3', '--body', body,
                  '--prerequisite', 'tests-ticket-fresh-b', status=1, violation='prerequisite_switched')

    def test_the_owner_may_renew_an_exhausted_checker(self):
        """O7, A8: the checker spends its slots like any lane, and only its own budget is then the owner's to renew."""
        path = self.round_of_tests()
        self.both(path)
        for _ in range(2):
            self.stalled(self.prepare_lane(path, 'checker'))
        slot = dict(path=path, role='checker', assignment='checker-tests-round-02-3', attempt=3)
        self.record_lane(slot, 'strategy', '--reason', 'Another way', '--expected', 'A ruling')
        self.stalled(self.prepare_lane(path, 'checker'))
        slot = dict(slot, assignment='checker-tests-round-02-4', attempt=4)
        # The checker already runs on the model an upgrade leads to, so its last attempt keeps it (ADR-034). An upgrade is
        # offered as for every lane; recording it names the one that this lane takes.
        model = _lanes.lane('reviewChecker')['model']
        self.assertEqual(_lanes.projected_upgrade(model), model)
        self.assertIn('upgrade', self.call('retry', 'inspect', self.record, 'tests-ticket-checker')['actions'])
        self.record_lane(slot, 'retained', '--seat', 'reviewChecker', '--prior-model', model, '--model', model,
                         '--reason', 'Two stalls', '--expected', 'A ruling', '--authorizer', 'factory-policy',
                         '--policy', 'one retention')
        last = self.prepare_lane(path, 'checker')
        self.call('dispatch', 'settle', last['dispatch'], '--authorized', '--never-launched', '--reason', 'The session ended')
        self.record_lane(last, 'stalled', '--actual-model', model)
        status = self.statuses()['tests', 'ticket']
        self.assertEqual((status['next']['action'], status['next']['actor'], status['next']['canBlock']), ('exhausted', 'owner', True))
        self.assertEqual(status['next']['lane'], dict(role='checker', prerequisite='tests-ticket-checker', stop='exhausted'))
        self.assertIs(reset_lane([status], 'tests-ticket-checker', {('tests', 'ticket', 'checker')}), status)

    def test_an_approved_review_stays_in_sight_while_an_attempt_is_unsettled(self):
        """B6: the ruling approved, but the reservation its checker ran under still has no outcome."""
        path = self.round_of_tests()
        self.both(path)
        for _ in range(2):
            self.stalled(self.prepare_lane(path, 'checker'))
        slot = dict(path=path, role='checker', assignment='checker-tests-round-02-3', attempt=3)
        self.record_lane(slot, 'strategy', '--reason', 'Another way', '--expected', 'A ruling')
        checker = self.prepare_lane(path, 'checker')
        self.rule(path, prepared=checker)
        step = self.next()
        self.assertEqual((step['action'], step['actor']), ('reconcile', 'coordinator'))
        self.assertIn('tests-ticket-checker', step['reason'])
        self.record_lane(checker, 'resolved')
        self.assertIsNone(self.next())

    def owed(self, gate, scope):
        opened = layout('open', str(self.record))
        return _checked.owes(opened, read_brief(Path(opened['ticket_run']))[0], gate, scope)

    def delivery_brief(self):
        return self.reviews.delivery / 'ticket-run.md'

    def test_every_surface_gives_the_rounds_one_answer(self):
        """A1, B4: the gate, the review, the status, blockage and the next decision's admission never disagree."""
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')

        def surfaces(**expected):
            for command in ('gate', 'review'):
                self.call(command, 'check', path, '--binding', metadata(path)['binding'], **expected)
        surfaces(status=1, violation='review_not_approved')
        self.assertEqual(self.statuses()['tests', 'ticket']['answer']['answer'], 'check')
        code = self.producing('code')
        self.prepare_lane(code, 'author', status=1, violation='review_not_approved')
        checker = self.prepare_lane(path, 'checker')
        self.rule(path, [item('T1', 'LATER', ref(a))], prepared=checker)
        surfaces()
        self.assertNotIn(('tests', 'ticket'), self.statuses())
        self.prepare_lane(code, 'author')

    def corrections(self, path):
        opened = layout('open', str(self.record))
        brief = read_brief(Path(opened['ticket_run']))[0]
        rounds = [(link, fields) for link in brief['rounds'] if (fields := metadata(Path(link)))['gate'] == 'tests']
        return _review_status.requested_changes(opened, brief, rounds, digest(self.producers['tests', 'ticket'][-1]))[1]

    def test_only_a_ruling_that_asks_for_changes_authorizes_a_correction(self):
        """O4, A2: neither two rejections without a ruling nor an approving ruling does."""
        path = self.round_of_tests()
        a, b = self.both(path, a='REQUEST_CHANGES', b='REQUEST_CHANGES')
        self.assertEqual(self.corrections(path), [])
        ruling = self.rule(path, [item('T1', 'BLOCK', ref(a), ref(b))])
        self.assertEqual(self.corrections(path), [digest(ruling)])
        path = self.round_of_tests('second', role='fixer')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'CLOSED'), item('T2', 'WRONG', ref(a))])
        self.assertEqual(self.corrections(path), [])
        self.gate(path)

    def test_only_an_approval_must_cite_what_the_round_bound(self):
        """O1: a reviewer that asks for changes may show an observation of its own, and the ruling still approves."""
        path = self.round_of_tests()
        self.verdict(path, 'contextual-a')
        prepared = self.prepare_lane(path, 'fresh-b')
        bound, self.evidence = self.evidence, self.reviews.retain('own.log', 'Ran the demo: the count is missing\n')
        b = self.verdict(path, 'fresh-b', 'REQUEST_CHANGES', [finding()], prepared=prepared)
        self.evidence = bound
        self.rule(path, [item('T1', 'LATER', ref(b))])
        self.gate(path)

    def test_a_rejection_from_before_the_update_is_ruled_on_as_one_finding(self):
        """N9, B8: the round keeps its meaning, and the decision goes on under the rule with nothing forgotten."""
        path, old = self.before_the_rule('first')
        self.prepare_lane(path, 'checker', status=1, violation='review_seats')
        self.assertEqual(self.next()['action'], 'triage')
        self.call('review', 'dispose', path, '--assignment', metadata(old)['assignment'], '--attempt', '1', '--disposition',
                  'artifact_defect', '--reason', 'Fix it')
        path = self.round_of_tests('second', role='fixer')
        self.assertEqual(metadata(path)['ruling_rule'], 1)
        self.both(path)
        checker = self.prepare_lane(path, 'checker')
        self.rule(path, prepared=checker, status=1, violation='ruling_incomplete')
        self.rule(path, [item('T1', 'CLOSED', digest(old))], prepared=checker)
        self.gate(path)


class CheckedSlicesTest(CheckedFixture):
    staged = True

    def round_of_plan(self, name):
        inputs = dict(self.reviews.final[0], artifact=[self.reviews.retain(f'{name}.md', f'{name}: slice 1 counts\n')],
                      slices=['slice-01', 'slice-02'], evidence=[])
        inputs['technical_artifact'] = inputs['artifact'][0]['path']
        for field in ('revision', 'baseline_revision', 'proof'):
            inputs.pop(field, None)
        self.produce('tests', 'plan')
        self.evidence = None
        return self.open_review('tests', inputs, 'plan')

    def test_a_gap_of_the_plan_goes_to_the_test_author_and_to_the_next_checker(self):
        """N8, C4, D2: a plan gap never blocks; the tests answer it, and only their ruling can close it."""
        path = self.round_of_plan('plan')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('P1', 'GAP', ref(a), title='The empty list')])
        self.gate(path)
        inputs, self.evidence = self.version_of('slice', of_slice=True)
        author = self.prepare_lane(self.producing('tests', 'slice-01'), 'author')
        text = Path(author['dispatch']).read_text()
        self.assertIn('Gaps the plan review left to the tests', text)
        self.assertIn('P1 [GAP] The empty list', text)
        self.complete(author, self.evidence)
        path = self.open_review('tests', inputs, 'slice-01')
        self.both(path)
        checker = self.prepare_lane(path, 'checker')
        self.assertEqual([entry['id'] for entry in metadata(Path(checker['dispatch']))['owes']['carried']], ['P1'])
        self.rule(path, prepared=checker, status=1, violation='ruling_incomplete')
        self.rule(path, [item('P1', 'CLOSED')], prepared=checker)
        self.gate(path)
        author = self.prepare_lane(self.producing('code', 'slice-01'), 'author')
        self.assertNotIn('P1', Path(author['dispatch']).read_text())

    def test_a_fixer_of_a_plan_is_told_nothing_about_tests(self):
        path = self.round_of_plan('plan')
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('P1', 'BLOCK', ref(a))])
        text = Path(self.prepare_lane(self.producing('tests', 'plan'), 'fixer')['dispatch']).read_text()
        self.assertIn('P1 [BLOCK] Item P1', text)
        self.assertNotIn(FIXER_CHECK, text)

    def review_slice(self, scope, *ruling):
        inputs, self.evidence = self.version_of(scope, of_slice=True)
        self.produce('tests', scope, evidence=self.evidence)
        path = self.open_review('tests', inputs, scope)
        self.both(path)
        checker = self.prepare_lane(path, 'checker')
        self.rule(path, ruling, prepared=checker)
        return path, checker

    def test_a_gap_of_another_slice_holds_only_that_slice(self):
        """Every slice's review is given the plan's gaps, and the first one was sent back for a test that is not its own."""
        path = self.round_of_plan('plan')
        a, b = self.both(path, a='REQUEST_CHANGES', b='REQUEST_CHANGES')
        self.rule(path, [item('P1', 'GAP', ref(a)), item('P2', 'LATER', ref(b))])
        path, checker = self.review_slice('slice-01', item(
            'P1', 'GAP', untestable=True, fix='No test can show this: the plan puts it in slice-02.'))
        self.assertIn('"No test can show this: the plan puts it in slice-NN"', Path(checker['dispatch']).with_name('claims.md').read_text())
        self.gate(path)
        self.assertEqual([entry['id'] for entry in self.owed('tests', 'slice-02')['carried']], ['P1'])
        self.assertEqual([entry['id'] for entry in self.leftovers()], ['P1', 'P2'])  # Until that slice covers it.
        # A leftover of a plan has no commit to name, and can still be written, left with the owner and filed.
        written = self.call('leftover', 'text', self.record, 'P2')
        self.assertIn('The tests review of plan, before anything was built', written['body'])
        self.call('leftover', 'end', self.record, 'P1', '--with-owner')
        self.call('leftover', 'end', self.record, 'P2', '--issue', self.create_issue(written['body']))
        self.assertEqual([entry['end']['kind'] for entry in self.leftovers()], ['owner', 'issue'])

    def leftovers(self):
        return self.call('leftover', 'list', self.record)['leftovers']

    def owed(self, gate, scope):
        opened = layout('open', str(self.record))
        return _checked.owes(opened, read_brief(Path(opened['ticket_run']))[0], gate, scope)
