"""What agents read of a dispatch and of an outcome, while the records keep everything (ADR-050)."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from support import factory_process
from support.cli import FACTORY
from support.handoff import HandoffFixture, digest, metadata

from factorylib.delivery.assignment import handoff_view, task_sheet

SHA = 'a' * 64


class TaskSheetTest(unittest.TestCase):
    def sheet(self, body='Do it.\n', **fields):
        dispatch = dict(role='author', gate='code', scope='slice-01', ticket='DEM-T-001', assignment='storage-3', attempt=3,
                        outcome='/run/outcome.md', **fields)
        return task_sheet(dispatch, body, worktree='/work', scratch='/run/scratch/storage-3', path='/run/dispatch.md')

    def test_it_shows_what_the_writer_acts_on_and_leaves_the_bookkeeping_in_the_record(self):
        sheet = self.sheet(binding=SHA, step='storage', fresh_after_repair=['b' * 64], milestone_exclude={'x.py': ['c' * 64]},
                           factoryBuild='sha256:' + 'd' * 64, approved_tests=dict(path='/run/tests/round.md', binding=SHA, verdicts=[]),
                           approved_inputs={'/run/architecture/round.md': dict(binding=SHA, verdicts=[])},
                           progress_baseline=dict(writes=['counts.py'], dirty={'old.py': {'sha256': 'e' * 64}},
                                                  protected={'tests/test_counts.py': {'sha256': 'f' * 64}}))
        for shown in ('Do it.', '/work', '/run/scratch/storage-3', '/run/outcome.md', '/run/dispatch.md', 'tests/test_counts.py',
                      '/run/tests/round.md', '/run/architecture/round.md'):
            self.assertIn(shown, sheet)
        for digit in 'abcdef':
            self.assertNotIn(digit * 64, sheet)
        self.assertNotIn('old.py', sheet)

    def test_an_issued_body_is_shown_as_it_was_dispatched(self):
        body = '## Assigned unit\n\n- Unit: \x60storage\x60\n\n## Coordinator notes\n\nOld notes.'
        self.assertIn(f'\n\n{body}\n\n## Where\n', self.sheet(body))

    def test_what_may_change_is_always_said_once(self):
        """The unit says it for a checkpoint, and a verification changes nothing."""
        self.assertIn('- Change only: \x60src\x60', self.sheet(progress_baseline=dict(writes=['src'])))
        self.assertIn('- Change only: what the task says may change. No paths were bound to it', self.sheet(progress_baseline=dict(writes=[])))
        for bound in (dict(step='storage'), dict(verify_retained={})):
            self.assertNotIn('Change only', self.sheet(progress_baseline=dict(writes=['src']), **bound))

    def test_reviewers_have_none(self):
        self.assertIsNone(task_sheet(dict(role='fresh-b'), 'Review.', worktree='', scratch='', path=''))


class HandoffViewTest(unittest.TestCase):
    def view(self, body='## Done\n\nAll of it.\n', **fields):
        metadata = dict(role='author', gate='code', scope='slice-01', round=2, writer='w-1', assignment='storage-3', attempt=3,
                        decision='Build it', binding=SHA, status='BLOCKED', outcome='/run/outcome.md')
        return handoff_view({**metadata, **fields}, body, digest='b' * 64, validation='/run/v.json', judgments=['Check who wrote it.'])

    def test_it_leads_with_the_result_and_ends_with_the_whole_report(self):
        view = self.view(disposition='PARTIAL', handoff=dict(category='resource_limit', reason='Out of quota'))
        self.assertTrue(view.startswith('# PARTIAL (status BLOCKED): \x60storage-3\x60, attempt 3\n'))
        self.assertTrue(view.endswith('## Report\n\n## Done\n\nAll of it.\n\n(end of report)\n'))
        # A verdict is the result; an original from before dispositions leads with its status.
        self.assertTrue(self.view(verdict='APPROVED', status='COMPLETE').startswith('# APPROVED (status COMPLETE): '))
        self.assertTrue(self.view().startswith('# BLOCKED: '))
        for shown in ('Check who wrote it.', 'Out of quota', 'w-1', 'Build it', SHA, 'b' * 64, '/run/v.json', '/run/outcome.md'):
            self.assertIn(shown, view)

    def test_every_exception_is_shown(self):
        clean = dict(changed_paths={'counts.py': {}}, outside_scope=[], protected_inputs=dict(changed_paths=[], retained_intact=True))
        self.assertIn('- Changed in its scope:\n  - `counts.py`\n', self.view(progress=clean))
        for unexceptional in (clean, dict(changed_paths={})):
            self.assertNotIn('**', self.view(progress=unexceptional))
        view = self.view(progress=dict(clean, error='observation_failed', outside_scope=['cli.py'], evidence=[],
                                       check_receipt=dict(path='r.json', cause='test_failed'),
                                       protected_inputs=dict(changed_paths=['tests/t.py'], retained_intact=False)))
        for shown in ('observation_failed', 'outside its scope**: \x60cli.py\x60', 'Approved files changed**: \x60tests/t.py\x60',
                      'no longer intact', 'failed (test_failed)'):
            self.assertIn(shown, view)
        self.assertIn('No evidence, because: Plan only', self.view(verdict='APPROVED', evidence_not_applicable='Plan only'))

    def test_it_never_calls_an_unobserved_or_out_of_scope_change_nothing(self):
        nothing = 'Changed in its scope: nothing'
        intact = dict(changed_paths=[], retained_intact=True)
        unknown = self.view(progress=dict(changed_paths={}, error='observation_failed', protected_inputs=intact))
        self.assertNotIn(nothing, unknown)
        self.assertIn('What changed is unknown', unknown)
        for elsewhere, shown in ((dict(outside_scope=['cli.py']), 'cli.py'), (dict(publication_inputs=['plan.md']), 'plan.md'),
                                 (dict(protected_inputs=dict(changed_paths=['tests/t.py'], retained_intact=True)), 'tests/t.py')):
            view = self.view(progress={**dict(changed_paths={}, protected_inputs=intact), **elsewhere})
            self.assertIn(nothing, view)
            self.assertIn(f'\x60{shown}\x60', view)

    def test_a_checked_round_shows_its_findings_its_items_and_the_reasons_of_a_fixer(self):
        """ADR-051: whoever routes the round reads what was claimed and what was ruled, and from which claim."""
        claim = dict(id='F1', title='Empty list', why='It counts\none.', places='a.py:1', data_risk=True)
        found = self.view(verdict='REQUEST_CHANGES', findings=[dict(claim, mark='now')])
        for shown in ('F1', 'to fix now', 'security', 'Empty list', 'why: It counts one.', 'where: a.py:1'):
            self.assertIn(shown, found)
        item = dict(claim, id='T1', state='BLOCK', fix='Count zero.', **{'from': [f'{SHA}:F1']}, untestable=False)
        ruled = self.view(verdict='RULING', items=[item])
        for shown in ('# RULING', 'T1', 'BLOCK', f'from {SHA[:12]}:F1', 'resolved when: Count zero.'):
            self.assertIn(shown, ruled)
        self.assertIn('Items: none', self.view(verdict='RULING', items=[]))
        self.assertIn('Less than zero cannot happen.', self.view(gap_reasons={'T1': 'Less than zero cannot happen.'}))
        self.assertNotIn('Findings', self.view(verdict='APPROVED', findings=[]))

    def test_evidence_is_listed_once_with_its_credit(self):
        proof, other = dict(path=f'e/{SHA}/a.log', sha256=SHA), dict(path='e/b.log', sha256='c' * 64)
        view = self.view(evidence=[proof, other], progress=dict(evidence=[proof['path'], other['path']], execution_proof=[SHA]))
        self.assertEqual((view.count('a.log'), view.count('b.log')), (1, 1))
        self.assertIn(f'\x60e/{SHA}/a.log\x60 - credited as execution proof', view)
        self.assertIn(f"\x60e/b.log\x60 (sha256 {'c' * 64})\n", view)


class AgentViewsTest(HandoffFixture):
    initial_gate = 'final'

    def text(self, *args, status=0):
        run = factory_process.run([FACTORY, '--root', self.root, *map(str, args)], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, status, run.stdout + run.stderr)
        return run.stdout

    def prepare(self, **expected):
        body = self.root / 'body.md'
        body.write_text('Count the runs.\n')
        return self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'count', '--attempt', '1', '--body', body,
                            **expected)

    def outcome(self):
        """A published outcome of the factory's own author."""
        prepared = self.prepare()
        (self.root / 'summary').write_text('Definite count\n')
        log = Path(prepared['scratch_dir']) / 'check.log'
        log.write_text('Ran 1 test\nOK\n')
        self.factory('assignment', 'complete', prepared['dispatch'], '--body', self.root / 'body.md', '--evidence', log)
        return prepared

    def test_preparing_makes_the_scratch_directory_and_keeps_what_is_in_it(self):
        scratch = self.delivery / 'scratch/count'
        scratch.mkdir(parents=True)
        (scratch / 'earlier.log').write_text('kept\n')
        self.assertEqual(self.prepare()['scratch_dir'], str(scratch))
        self.assertEqual((scratch / 'earlier.log').read_text(), 'kept\n')

    def test_an_unusable_scratch_path_prepares_nothing(self):
        scratch, before = self.delivery / 'scratch/count', self.round.read_bytes()
        scratch.parent.mkdir()
        scratch.write_text('')
        self.prepare(status=1, violation='unsafe_path')
        scratch.unlink()
        scratch.symlink_to(self.root)
        self.prepare(status=1)
        self.assertEqual(self.round.read_bytes(), before)
        self.assertFalse(list(self.delivery.rglob('dispatch.md')))

    def test_a_writer_reads_the_sheet_and_programs_keep_the_record(self):
        with patch.dict(os.environ, SOFTWARE_FACTORY_FEEDBACK_ROOT='/planning/feedback'):
            prepared = self.prepare()
            context = self.factory('assignment', 'context', prepared['dispatch'])
            sheet = self.text('assignment', 'context', prepared['dispatch'], '--text')
        self.assertEqual(sheet, context['sheet'])
        self.assertEqual(context['binding'], metadata(Path(prepared['dispatch']))['binding'])
        self.assertIn('Count the runs.', sheet)
        # The only feedback file the write guard lets this writer create.
        self.assertIn('\x60/planning/feedback/count.md\x60', sheet)
        self.assertLess(len(sheet), len(json.dumps(context)) - len(json.dumps(sheet)))

    def test_a_reviewer_context_is_unchanged(self):
        review = self.review_round()
        prepared = self.factory('dispatch', 'prepare', review, 'independent', '--assignment', 'look', '--attempt', '1',
                                '--body', self.root / 'body.md')
        self.assertNotIn('sheet', self.factory('assignment', 'context', prepared['dispatch']))
        refused = json.loads(self.text('assignment', 'context', prepared['dispatch'], '--text', status=1))
        self.assertEqual(refused['violations'][0]['code'], 'invalid_dispatch')

    def test_reading_saves_the_same_validation_that_acceptance_checks(self):
        prepared = self.outcome()
        target = (self.round, 'count', '1')
        validated = json.loads(self.text('handoff', 'validate', *target))
        read = self.factory('handoff', 'read', *target)
        saved = Path(read['validation'])
        self.assertEqual(json.loads(saved.read_text()), validated)
        self.assertEqual(saved.parent, Path(prepared['scratch_dir']))
        self.assertEqual((read['sha256'], self.text('handoff', 'read', *target, '--text')), (validated['data']['sha256'], read['view']))
        self.assertIn('Count the runs.', read['view'])
        self.assertIn(validated['judgment_required'][0], read['view'])
        # Reading accepted nothing, and only an unchanged saved validation accepts.
        self.assertNotIn('outcome_sha256', metadata(self.round)['assignments'][0])
        original = saved.read_text()
        saved.write_text(original.replace('COMPLETE', 'PARTIAL'))
        accept = ('handoff', 'accept', *target, '--writer', prepared['writer'], '--validation', saved)
        self.factory(*accept, status=1, violation='attestation_mismatch')
        self.factory('handoff', 'read', *target, status=1, violation='attestation_mismatch')
        saved.write_text(original)
        self.factory(*accept)
        self.assertEqual(metadata(self.round)['assignments'][0]['outcome_sha256'], digest(Path(prepared['outcome'])))

    def test_reading_refuses_what_validation_refuses(self):
        self.prepare()
        target = (self.round, 'count', '1')
        for options in ((), ('--text',)):
            refused = json.loads(self.text('handoff', 'read', *target, *options, status=1))
            self.assertEqual(refused, json.loads(self.text('handoff', 'validate', *target, status=1)))
        self.assertFalse(list((self.delivery / 'scratch').rglob('validation-*')))


if __name__ == '__main__':
    unittest.main()
