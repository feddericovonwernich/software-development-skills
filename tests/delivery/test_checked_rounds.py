"""A checked round through the CLI: the lane, its order, its closed snapshot and what each surface answers (ADR-051)."""
from pathlib import Path

from support.checked import FIXER_CHECK, CheckedFixture, finding, item, ref
from support.handoff import digest, metadata


class CheckedRoundTest(CheckedFixture):
    def test_a_ruling_approves_although_a_reviewer_asks_for_changes(self):
        path = self.round_of_tests()
        self.refused_gate(path, 'review_seats')
        a, b = self.both(path, b='REQUEST_CHANGES')
        self.refused_gate(path)
        self.assertEqual(self.next()['command'][:4], ['dispatch', 'prepare', str(path), 'checker'])
        ruling = self.rule(path, [item('T1', 'LATER', ref(b))])
        self.gate(path)
        self.assertIsNone(self.next())
        # The ruling is an accepted input of the work that builds on this round (O7).
        code = self.producing('code')
        self.assertIn(digest(ruling), str(metadata(Path(self.prepare_lane(code, 'author')['dispatch']))))

    def test_both_seats_are_staffed_whatever_the_first_one_says(self):
        """O2: a rejection of the first seat neither waits for triage nor for the other seat's approval."""
        path = self.round_of_tests()
        b = self.verdict(path, 'fresh-b', 'REQUEST_CHANGES', [finding()])
        step = self.next()
        self.assertEqual((step['action'], step['actor']), ('prepare', 'coordinator'), step)
        self.assertTrue(self.call('objective', 'inspect', self.record)['reviewRecovery'])
        self.prepare_lane(path, 'checker', status=1, violation='ruling_not_due')
        # O12: a REQUEST_CHANGES has no disposition here.
        self.call('review', 'dispose', path, '--assignment', metadata(b)['assignment'], '--attempt', '1', '--disposition',
                  'artifact_defect', '--reason', 'Fix it', status=1, violation='disposition_not_rejection')
        self.verdict(path, 'contextual-a')
        self.assertEqual(self.next()['command'][3], 'checker')

    def test_the_ruling_routes_and_the_fixer_gets_its_items(self):
        path = self.round_of_tests()
        a, b = self.both(path, a='REQUEST_CHANGES', b='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'BLOCK', ref(a)), item('T2', 'GAP', ref(b))])
        self.refused_gate(path)
        step = self.next()
        self.assertEqual((step['action'], step['canBlock']), ('correct', False), step)
        fixer = self.prepare_lane(self.producing('tests'), 'fixer')
        text, fields = Path(fixer['dispatch']).read_text(), metadata(Path(fixer['dispatch']))
        self.assertEqual((fields['ruling']['blocks'], fields['ruling']['gaps']), (['T1'], ['T2']))
        self.assertIn('T1 [BLOCK] Item T1', text)
        self.assertIn('T2 [GAP] Item T2', text)

    def test_a_fixer_of_a_code_ruling_goes_through_its_tests_again(self):
        """A new test that refuses a correct product cost another review round."""
        tests = self.round_of_tests()
        self.both(tests)
        self.rule(tests)
        code = self.round_of_code()
        a, _ = self.both(code, a='REQUEST_CHANGES')
        self.rule(code, [item('C1', 'BLOCK', ref(a))])
        fixer = self.prepare_lane(self.producing('code'), 'fixer')
        text = Path(fixer['dispatch']).read_text()
        self.assertLess(text.index('C1 [BLOCK] Item C1'), text.index(FIXER_CHECK))

    def test_a_blocked_verdict_keeps_its_disposition_route(self):
        """N1, C2: BLOCKED says the review could not be done. Its disposition routes the round and authorizes the correction."""
        path = self.round_of_tests()
        a, b = self.both(path, a='REQUEST_CHANGES', b='BLOCKED', found_b=[finding(title='The baseline does not run')])
        step = self.next()
        self.assertEqual(step['action'], 'triage', step)
        self.prepare_lane(path, 'checker', status=1, violation='ruling_not_due')
        self.call('review', 'dispose', path, '--assignment', metadata(b)['assignment'], '--attempt', '1', '--disposition',
                  'artifact_defect', '--reason', 'The baseline must run')
        self.assertEqual(self.next()['action'], 'correct')
        self.refused_gate(path)
        # Its finding and the other seat's wait for the next ruling (O3, A3).
        path = self.round_of_tests('second', role='fixer')
        self.both(path)
        checker = self.prepare_lane(path, 'checker')
        self.rule(path, [item('T1', 'LATER', ref(a))], prepared=checker, status=1, violation='ruling_incomplete')
        self.rule(path, [item('T1', 'LATER', ref(a)), item('T2', 'CLOSED', ref(b))], prepared=checker)
        self.gate(path)

    def test_the_snapshot_closes_when_the_checker_is_prepared(self):
        """N2, B1: no ruling can miss a verdict."""
        path = self.round_of_tests()
        self.both(path)
        checker = self.prepare_lane(path, 'checker')
        self.prepare_lane(path, 'fresh-b', status=1, violation='review_closed')
        self.assertEqual(self.next()['action'], 'launch')
        self.rule(path, prepared=checker)
        self.prepare_lane(path, 'checker', status=1, violation='ruling_not_due', says='every question of its last one has an answer')
        self.gate(path)

    def test_a_checker_waits_for_every_review_of_the_decision(self):
        path = self.round_of_tests()
        self.both(path)
        late = self.prepare_lane(path, 'fresh-b')
        self.prepare_lane(path, 'checker', status=1, violation='review_unfinished')
        self.verdict(path, 'fresh-b', 'REQUEST_CHANGES', [finding()], prepared=late)
        self.prepare_lane(path, 'checker')

    def test_only_the_continuing_reviewer_and_the_checker_see_earlier_findings(self):
        """O8, A9: a fresh reviewer, also in a later round, judges the version as if nobody had."""
        path = self.round_of_tests()
        a, b = self.both(path, a='REQUEST_CHANGES', b='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'BLOCK', ref(a), ref(b))])
        path = self.round_of_tests('second', role='fixer')
        fresh, again = self.prepare_lane(path, 'fresh-b'), self.prepare_lane(path, 'contextual-a')
        for prepared, sees in ((fresh, False), (again, True)):
            fields, text = metadata(Path(prepared['dispatch'])), Path(prepared['dispatch']).read_text()
            packet = Path(prepared['dispatch'] + '.audit.json').read_text()
            names = [Path(source['path']).name for source in fields.get('lane_inputs', [])]
            self.assertEqual(names, ['changes.diff', 'open-items.md'] if sees else [], prepared['role'])
            self.assertEqual('lane_input' in packet, sees)
            self.assertNotIn('Item T1', text)
        changes = (Path(again['dispatch']).parent / 'changes.diff').read_text()
        self.assertIn('+assert summary([]) == 0  # second', changes)
        self.assertIn('Item T1', (Path(again['dispatch']).parent / 'open-items.md').read_text())

    def test_a_fixer_answers_each_gap_of_the_first_ruling_before_the_next_round(self):
        """B3, P2: the tests change, or every gap has a reason; the next ruling judges the reasons."""
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'GAP', ref(a))])
        self.open_review('tests', self.last_inputs, violation='gaps_unanswered')
        self.assertIn('Dispatch a fixer', self.next()['reason'])
        self.prepare_lane(self.producing('tests'), 'author', status=1, violation='fixer_required')
        fixer = self.produce('tests', role='fixer', evidence=self.evidence)
        self.assertIn(f'The next ruling judges the reason.\n\n{FIXER_CHECK}', Path(fixer['dispatch']).read_text())
        self.open_review('tests', self.last_inputs, violation='gaps_unanswered')
        self.produce('tests', role='fixer', reasons={'T1': 'The product cannot return less than zero.'}, evidence=self.evidence)
        path = self.open_review('tests', self.last_inputs)
        # Who judges the reasons reads them, and the fresh reviewer never does.
        found, (a, b) = ref(a), (self.prepare_lane(path, 'contextual-a'), self.prepare_lane(path, 'fresh-b'))
        self.verdict(path, 'contextual-a', prepared=a)
        self.verdict(path, 'fresh-b', prepared=b)
        checker = self.prepare_lane(path, 'checker')
        for prepared, reads in ((a, True), (checker, True), (b, False)):
            reasons = Path(prepared['dispatch']).with_name('gap-reasons.md')
            bound = [source['path'] for source in metadata(Path(prepared['dispatch'])).get('lane_inputs', [])]
            self.assertEqual([reasons.is_file(), str(reasons.relative_to(self.reviews.delivery)) in bound], [reads, reads], prepared['role'])
            if reads:
                self.assertIn('T1 Item T1\n\nThe product cannot return less than zero.', reasons.read_text())
        self.rule(path, [], prepared=checker, status=1, violation='ruling_incomplete')
        self.rule(path, [item('T1', 'GAP', found)], prepared=checker)
        self.gate(path)  # A gap blocks once (O5, A5): it is a leftover now.

    def test_a_reason_ends_when_a_later_fixer_is_handed_the_same_gap(self):
        """Reasons of two fixers, each for another gap, together admitted tests that neither had changed."""
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        self.rule(path, [item('T1', 'GAP', ref(a)), item('T2', 'GAP')])
        for reasons in ({'T1': 'The product cannot count below zero.'}, {'T2': 'The list is never missing.'}):
            fixer = self.produce('tests', role='fixer', reasons=reasons, evidence=self.evidence)
            self.assertEqual(metadata(Path(fixer['dispatch']))['ruling']['gaps'], ['T1', 'T2'])
            self.open_review('tests', self.last_inputs, violation='gaps_unanswered')
        # The third one changes the tests for T1: only T2 is still left as it was.
        path = self.round_of_tests('second', role='fixer', reasons={'T2': 'A missing list is refused before.'})
        self.both(path)
        reasons = Path(self.prepare_lane(path, 'checker')['dispatch']).with_name('gap-reasons.md').read_text()
        self.assertIn('T2 Item T2\n\nA missing list is refused before.', reasons)
        for gone in ('T1', 'The list is never missing.'):
            self.assertNotIn(gone, reasons)

    def test_what_a_lane_was_given_must_still_be_there_when_its_outcome_counts(self):
        path = self.round_of_tests()
        a, _ = self.both(path, a='REQUEST_CHANGES')
        checker = self.prepare_lane(path, 'checker')
        claims = Path(checker['dispatch']).with_name('claims.md')
        given, items = claims.read_text(), [item('T1', 'LATER', ref(a))]
        claims.write_text('other')
        self.reserve(checker, status=1, violation='invalid_manifest')
        claims.write_text(given)

        def changed(call, **expected):
            claims.write_text(given.replace('contextual-a', 'fresh-b'))
            call(status=1, violation='lane_source_changed', **expected)
            claims.write_text(given)
        changed(lambda **expected: self.rule(path, items, prepared=checker, **expected))
        self.rule(path, items, prepared=checker, accept=False)
        changed(lambda **expected: self.accepted(checker, **expected))
        # A file that stays changed strands nobody: the ruling is retired, and the checker starts again.
        claims.write_text('other')
        self.call('dispatch', 'settle', checker['dispatch'], '--authorized', '--reason', 'Its claims changed', '--writer-inactive',
                  '--digest', digest(Path(checker['outcome'])))
        self.rule(path, items)
        self.gate(path)

    def test_a_checked_review_is_told_where_its_problems_go(self):
        """The closing text asked for the findings in body, against the task above it; the checker reads only the entries."""
        _, old = self.before_the_rule('before')
        path = self.round_of_tests('after', role='fixer')
        for role in ('contextual-a', 'fresh-b'):
            text = Path(self.prepare_lane(path, role)['dispatch']).read_text()
            self.assertIn('BLOCKED), findings (every problem, as entries) and body (only the coverage list and what you checked).', text)
            self.assertNotIn('body (your findings)', text)
        text = Path(old).with_name('dispatch.md').read_text()
        self.assertIn('(APPROVED, REQUEST_CHANGES or BLOCKED) and body (your findings). For APPROVED', text)
        self.assertNotIn('coverage list and what', text)
