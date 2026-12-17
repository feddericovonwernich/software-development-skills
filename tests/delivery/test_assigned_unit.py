"""The CLI leads every checkpoint dispatch with its assigned unit (ADR-020, EP-043)."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from support.handoff import metadata
from support.objective import ObjectiveFixture

from factorylib.delivery.ticket import assignment_brief, dispatch_body

STEPS = [dict(id='schema', writes=['schema.py'], check='Schema lists the run fields'),
         dict(id='storage', writes=['counts.py'], check='Empty count is zero'),
         dict(id='integrate', writes=['cli.py'], check='CLI prints the stored count')]
HEADER, CONTEXT, NOTES = '## Assigned unit', '## Context only (not this assignment)', '## Coordinator notes'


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

    def test_milestone_is_never_integration(self):
        children = [dict(id='empty', writes=['cli.py'], check='Empty prints zero'),
                    dict(id='many', writes=['cli.py'], check='Two print two')]
        brief = assignment_brief(self.fields(step='integrate', milestones=children, milestone=children[0]))
        self.assertEqual((brief['unit'], brief['kind'], brief['checkpoint']), ('empty', 'milestone', 'integrate'))
        self.assertFalse(brief['integration'])
        self.assertEqual(brief['downstream'], ['many', 'integrate'])
        self.assertEqual(brief['context']['parent'], {'id': 'integrate', 'check': 'CLI prints the stored count'})

    def test_body_order_and_dispatches_without_a_checkpoint(self):
        notes = 'Integrate the CLI so it prints the stored count.\n'
        brief, body = dispatch_body(self.fields(step='storage'), notes)
        self.assertTrue(body.startswith(HEADER + '\n'))
        self.assertEqual(body.count(HEADER), 1)
        self.assertLess(body.index(CONTEXT), body.index(NOTES))
        self.assertTrue(body.endswith(NOTES + '\n\n' + notes))
        self.assertIn('- Integration: false', body)
        self.assertEqual(dispatch_body(dict(role='author', gate='code'), 'Do it.\n')[0], None)
        self.assertTrue(dispatch_body(dict(role='author', gate='code'), 'Do it.\n')[1].startswith('Do it.\n\nImplement'))
        self.assertEqual(dispatch_body(dict(role='author', gate='tests'), 'Write tests.\n'), (None, 'Write tests.\n'))


class AssignedUnitTest(ObjectiveFixture):
    def run_check(self, module, expression):
        output = subprocess.check_output([sys.executable, '-B', '-c', f'from {module} import *; print({expression})'],
                                         cwd=self.f.root)
        self.log.write_bytes(f'{module}: {expression} -> '.encode() + output)
        self.assertEqual(self.submit('complete', '--evidence', self.log), 'COMPLETE')

    def prepared(self, number, *options, role='author'):
        """Prepare through the CLI and return its assignment, as the coordinator receives it."""
        assignment, writer = f'counts-{number}', f'author-{number}'
        result = self.call('dispatch', 'prepare', self.f.round, role, '--prerequisite', 'counts',
                           '--assignment', assignment, '--attempt', str(number), '--writer', writer,
                           '--body', self.body, *options)
        self.number, self.assignment, self.writer = str(number), assignment, writer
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
        body = text[text.index(HEADER):]
        self.assertEqual(text.count(HEADER), 1)
        self.assertNotIn('Integrate the CLI', body[:body.index(NOTES)])
        self.assertIn('- Unit: `storage` (recheck)', body)
        self.assertIn('- Write only: `counts.py`', body)
        self.assertIn('- Then, in order, each in its own assignment: `integrate`', body)
        self.assertTrue(body.endswith(NOTES + '\n\nIntegrate the CLI so it prints the stored count.\n'))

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
