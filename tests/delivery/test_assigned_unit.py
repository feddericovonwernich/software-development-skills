"""The CLI leads every checkpoint dispatch with its assigned unit (ADR-020, EP-043)."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from support.handoff import metadata
from support.objective import ObjectiveFixture

from factorylib.delivery.assignment import HANDOFFS, SAFE_STOPS
from factorylib.delivery.ticket import assignment_brief, dispatch_body
from factorylib.delivery.ticket.model.units import IMPLEMENTATION_DUTY

STEPS = [dict(id='schema', writes=['schema.py'], check='Schema lists the run fields'),
         dict(id='storage', writes=['counts.py'], check='Empty count is zero'),
         dict(id='integrate', writes=['cli.py'], check='CLI prints the stored count')]
TASK, DETAILS, FINISH, BACKGROUND = '## Task', '## Details', '## Finish', '## Background (not your task)'


class AssignedUnitModelTest(unittest.TestCase):
    def fields(self, **extra):
        return dict(role='author', gate='code', decision='Implement count behavior', steps=STEPS, **extra)

    def test_kinds_scope_and_downstream(self):
        brief = assignment_brief(self.fields(step='storage'))
        self.assertEqual((brief['unit'], brief['kind'], brief['writes'], brief['verify']),
                         ('storage', 'implement', ['counts.py'], 'Empty count is zero'))
        self.assertFalse(brief['integration'])
        self.assertEqual(brief['downstream'], ['integrate'])
        self.assertEqual(brief['context'], {'decision': 'Implement count behavior',
                                            'integrate': {'id': 'integrate', 'check': 'CLI prints the stored count'}})
        recheck = assignment_brief(self.fields(step='storage', recheck={'after': 'a' * 64}))
        self.assertEqual((recheck['kind'], recheck['recheck'], recheck['integration']), ('recheck', True, False))
        integrate = assignment_brief(self.fields(step='integrate', recheck={'after': 'a' * 64}))
        self.assertEqual((integrate['kind'], integrate['integration'], integrate['downstream']), ('integrate', True, []))
        self.assertNotIn('integrate', integrate['context'])
        unintegrated = assignment_brief(dict(self.fields(step='schema'), steps=STEPS[:2]))
        self.assertEqual((unintegrated['downstream'], unintegrated['context']), (['storage'], {'decision': 'Implement count behavior'}))

    def test_milestone_is_never_integration(self):
        children = [dict(id='empty', writes=['cli.py'], check='Empty prints zero'),
                    dict(id='many', writes=['cli.py'], check='Two print two'), dict(id='wide', writes=['cli.py'], check='Ten align')]
        self.assertEqual(assignment_brief(self.fields(step='integrate', milestones=children, milestone=children[1]))['downstream'],
                         ['wide', 'integrate'])
        brief = assignment_brief(self.fields(step='integrate', milestones=children, milestone=children[0]))
        self.assertEqual((brief['unit'], brief['kind'], brief['checkpoint']), ('empty', 'milestone', 'integrate'))
        self.assertFalse(brief['integration'])
        self.assertEqual(brief['downstream'], ['many', 'wide', 'integrate'])
        self.assertEqual(brief['context']['parent'], {'id': 'integrate', 'check': 'CLI prints the stored count'})
        self.assertIn('one part of `integrate`, which is checked separately: CLI prints the stored count',
                      dispatch_body(self.fields(step='integrate', milestones=children, milestone=children[0]), 'Do it.\n')[1])

    def test_body_order_and_dispatches_without_a_checkpoint(self):
        notes = 'Integrate the CLI so it prints the stored count.\n'
        body = dispatch_body(self.fields(step='storage'), notes)[1]
        self.assertTrue(body.startswith(TASK + '\n'))
        places = [body.index(part) for part in (TASK, DETAILS, notes, FINISH, BACKGROUND)]
        self.assertEqual(places, sorted(places))
        self.assertIn('This proves only this unit, not the integrated behavior.', body)
        self.assertIn('- Change only: `counts.py`\n- Done when: Empty count is zero\n', body)
        for background in ('This work belongs to: Implement count behavior', 'Later, each in its own assignment: `integrate`',
                           'What `integrate` will show: CLI prints the stored count'):
            self.assertIn(background, body[places[-1]:])
        whole = dispatch_body(self.fields(step='integrate'), notes)[1]
        self.assertIn('connect the finished parts', whole)
        self.assertNotIn('Later, each', whole)
        self.assertIn(BACKGROUND, whole)
        alone = dict(self.fields(step='integrate'), decision=None, steps=STEPS[2:])
        self.assertNotIn(BACKGROUND, dispatch_body(alone, notes)[1])
        unit, body = dispatch_body(dict(role='author', gate='code'), 'Do it.\n')
        self.assertIsNone(unit)
        self.assertTrue(body.startswith(f'Do it.\n\n{IMPLEMENTATION_DUTY}\n\n{FINISH}\n'))

    def test_a_recheck_never_asks_for_an_implementation(self):
        """A recheck once said the code need not be edited and then to implement it, and workers edited working code."""
        storage = dict(step='storage', recheck={'after': 'a' * 64})
        children = [dict(id='empty', writes=['cli.py'], check='Empty prints zero')]
        milestone = dict(step='integrate', recheck={'after': 'a' * 64}, milestones=children, milestone=children[0])
        for fields in (storage, milestone, dict(step='integrate', recheck={'after': 'a' * 64})):
            body = dispatch_body(self.fields(**fields), 'Rerun it.\n')[1]
            self.assertIn('change it only if the check fails', body)
            self.assertNotIn(IMPLEMENTATION_DUTY, body)
            self.assertIn('No edit is needed for that.', body)

    def test_every_producer_is_told_when_it_is_finished(self):
        """Authors of tests reported PARTIAL because nothing said that the expected failure completes them."""
        self.assertIn('the change is made in full and its check passes', dispatch_body(self.fields(step='storage'), 'Do it.\n')[1])
        for gate, says in (('tests', 'it is not a failing behavior'), ('architecture', 'done in full'),
                           ('documentation', 'which decisions you documented')):
            unit, body = dispatch_body(dict(role='author', gate=gate), 'Write it.\n')
            self.assertEqual((unit, body.count(FINISH)), (None, 1))
            self.assertTrue(body.startswith('Write it.\n'))
            self.assertIn(says, body[body.index(FINISH):])
            self.assertIn('Attach the full text of what you wrote', body)
            self.assertNotIn(IMPLEMENTATION_DUTY, body)

    def test_only_optional_background_may_be_missing(self):
        """Workers stopped for records they did not need; a required input still stops them, whether or not the check runs."""
        finish = dispatch_body(self.fields(step='storage'), 'Do it.\n')[1].partition(FINISH)[2]
        self.assertIn('Before you call an input missing, check the path you were given.', finish)
        self.assertIn('A same-name file cannot replace a required original or revision.', finish)
        self.assertIn('A new file the task asks you to create is not a missing prerequisite.', finish)
        self.assertIn('If the task requires the input and it is not there, stop, even if the check would run without it.', finish)
        self.assertIn('If it is only background, go on', finish)
        self.assertIn('Never retry an action whose effect is uncertain.', finish)

    def test_absent_code_completes_a_test_only_after_an_observed_setup(self):
        finish = dispatch_body(dict(role='author', gate='tests'), 'Write it.\n')[1].partition(FINISH)[2]
        self.assertIn('show from your run that the setup worked', finish)
        self.assertIn('If the setup failed or you cannot tell, the task is not finished.', finish)

    def test_a_bound_check_names_the_one_way_to_run_it(self):
        check = dict(setup=None, test=['python3', '-m', 'unittest', 'a b'], report=dict(format='junit', path='r.xml'), timeout_seconds=9)
        body = dispatch_body(self.fields(step='storage', check=check), 'Do it.\n')[1]
        self.assertIn("`factory_run_check`. It runs `python3 -m unittest 'a b'`, and replaces `r.xml`", body)
        self.assertIn('`evidence` paths it returned as `evidence_refs`', body)
        self.assertLess(body.index('factory_run_check'), body.index(BACKGROUND))
        body = dispatch_body(self.fields(step='storage', check=dict(check, setup=['./prepare', 'x'])), 'Do it.\n')[1]
        self.assertIn("It runs first `./prepare x`, then `python3 -m unittest 'a b'`", body)

    def test_the_words_of_every_stop_are_the_ones_the_factory_takes(self):
        check = dict(setup=None, test=['true'], report=dict(format='junit', path='r.xml'), timeout_seconds=9)
        body = dispatch_body(self.fields(step='storage', check=check), 'Do it.\n')[1]
        for word in (*HANDOFFS, *SAFE_STOPS):
            self.assertIn(f'\x60{word}\x60', body)
        self.assertIn('If you changed code, save the diff', body)
        retained = dict(revision='a' * 40, source=dict(scope='plan'))
        body = dispatch_body(dict(role='author', gate='code', check=check, verify_retained=retained), 'Verify it.\n')[1]
        for wrong in ('PARTIAL', 'diff', 'documentation'):
            self.assertNotIn(wrong, body)
        self.assertIn('**NO_PROGRESS**: the check ran and failed', body)
        for says in ('Do not edit product', '- Change only: nothing\n', '**COMPLETE**: the check passes on the unchanged candidate.',
                     f"The candidate is `{'a' * 40}`, approved in code/plan."):
            self.assertIn(says, body)
        brief = assignment_brief(dict(role='author', gate='code', check=check, verify_retained=retained))
        self.assertEqual((brief['kind'], brief['writes'], brief['recheck'], brief['integration'], brief['downstream']),
                         ('verify', [], False, False, []))

    def test_only_work_reviewed_as_a_whole_reports_its_matrix_and_documentation(self):
        whole, child = 'which approved test matrix and baseline', dict(id='empty', writes=['cli.py'], check='Empty prints zero')
        for fields, says in ((self.fields(step='integrate'), True), (dict(role='author', gate='code'), True),
                             (self.fields(step='storage'), False), (dict(role='author', gate='tests'), False),
                             (self.fields(step='integrate', milestones=[child], milestone=child), False)):
            self.assertEqual(whole in dispatch_body(fields, 'Do it.\n')[1], says, fields)
        for role, findings in (('author', False), ('fixer', True)):
            body = dispatch_body(dict(role=role, gate='code'), 'Do it.\n')[1]
            self.assertEqual('For each finding, say what you changed' in body, findings)
            self.assertIn('if you changed code, its diff', body)


class AssignedUnitTest(ObjectiveFixture):
    def run_check(self, module, expression):
        output = subprocess.check_output([sys.executable, '-B', '-c', f'from {module} import *; print({expression})'],
                                         cwd=self.f.root)
        self.log.write_bytes(f'{module}: {expression} -> '.encode() + output)
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')

    def prepared(self, number, *options, role='author'):
        """Prepare through the CLI and return its assignment, as the coordinator receives it."""
        assignment = f'counts-{number}'
        result = self.call('dispatch', 'prepare', self.f.round, role, '--prerequisite', 'counts',
                           '--assignment', assignment, '--attempt', str(number), '--body', self.body, *options)
        self.number, self.assignment, self.writer = str(number), assignment, result['writer']
        self.dispatch, self.original = result['dispatch'], Path(result['outcome'])
        self.completion = result['completion']
        self.call('dispatch', 'reserve', self.dispatch, '--digest', result['sha256'])
        return result['assignment']

    def test_vf117(self):
        """A storage recheck under a parent integration objective gets one coherent unit and no integration credit."""
        plan = self.f.delivery / 'steps.json'
        plan.write_text(json.dumps(STEPS))
        self.assertEqual(self.prepared(1, '--steps', plan)['unit'], 'schema')
        schema = self.f.root / 'schema.py'
        schema.write_text('FIELDS = ("runs",)\n')
        self.run_check('schema', 'FIELDS')
        self.assertEqual(self.prepared(2)['unit'], 'storage')
        self.product.write_text('def count(runs): return len(runs)\n')
        self.run_check('counts', 'count([])')
        self.prepared(3, '--restart-step', 'schema', role='fixer')
        schema.write_text('FIELDS = ("runs", "count")\n')
        self.run_check('schema', 'FIELDS')

        # The coordinator's prose asks for integration; the CLI selected the storage recheck.
        self.body.write_text('Integrate the CLI so it prints the stored count.\n')
        unit = self.prepared(4)
        dispatch = metadata(Path(self.dispatch))
        self.assertIn('recheck', dispatch)
        # ADR-021: preparation returns what completing it requires, the same kind the unit leads with.
        self.assertEqual({key: self.completion[key] for key in ('kind', 'change', 'proof')},
                         dict(kind='recheck', change='none_required', proof='execution'))
        self.assertEqual(unit, dict(
            unit='storage', kind='recheck', checkpoint='storage', writes=['counts.py'], verify='Empty count is zero',
            recheck=True, integration=False, downstream=['integrate'],
            context={'decision': dispatch['decision'],
                     'integrate': {'id': 'integrate', 'check': 'CLI prints the stored count'}}))
        self.assertEqual(dispatch['progress_baseline']['writes'], ['counts.py'])
        text = Path(self.dispatch).read_text()
        body = text[text.index(TASK):]
        self.assertEqual(text.count(TASK), 1)
        self.assertNotIn('Integrate the CLI', body[:body.index(DETAILS)])
        self.assertIn('Check that `storage` still works', body)
        self.assertIn('- Change only: `counts.py`', body)
        self.assertIn('- Later, each in its own assignment: `integrate`', body[body.index(BACKGROUND):])
        self.assertIn('\n\nIntegrate the CLI so it prints the stored count.\n', body[body.index(DETAILS):body.index(FINISH)])

        # Fresh storage proof on unchanged code completes the recheck, and earns no integration credit.
        self.run_check('counts', 'count([]) == 0')
        state = self.inspect()
        self.assertEqual(state['actions'], ['continue'])
        self.assertEqual(state['nextStep']['id'], 'integrate')
        self.assertEqual(self.prepared(5)['kind'], 'integrate')
        integrate = assignment_brief(metadata(Path(self.dispatch)))
        self.assertEqual((integrate['integration'], integrate['downstream']), (True, []))


if __name__ == '__main__':
    unittest.main()
