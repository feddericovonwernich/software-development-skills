"""The OMP harness adapter (runtime/_omp.py) behind the harness port (ADR-027), on synthetic OMP transcripts.

Records written before the port name no harness; they read as OMP. The end-to-end OMP behaviour is pinned
by the unchanged suites that use it: tests/cli/test_runtime.py (locate, pending transcripts and dual
references), tests/delivery/test_reset.py, test_legacy.py and test_review_approval.py (owner approvals),
tests/verify/test_*_fixture.py (upgrades) and tests/delivery/test_continuity.py.
"""
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from support.cli import FACTORY
from support.ticket import refuses
from support.transcripts import omp_answer, omp_ask, omp_chat, omp_header, write

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.delivery import ticket as model

FORM, FIELD, LABEL = '<form><input type="radio" name="retry_reset" value="approve"></form>', 'retry_reset', 'Approve'


class OmpSessionTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = self.dir / '2026-12-17T00-00-00-000Z_owner.jsonl'
        write(self.path, omp_header('owner', self.dir))

    def approval(self, *entries):
        offset = self.path.stat().st_size
        write(self.path, entries)
        return model.owner_approval(runtime.approval_entries(self.path, offset), FORM, field=FIELD, label=LABEL,
                                    session=str(self.path))

    def test_legacy_reference_reads_as_omp(self):
        row = dict(agent='omp', agent_session=dict(source='herdr:omp', agent='omp', kind='path', value=str(self.path)))
        self.assertEqual(runtime.reference(row), runtime.Reference('omp', 'path', str(self.path)))
        self.assertIs(runtime.shell_only('w1:p1', row), False)
        self.assertEqual(runtime.harness({'id': 'owner'}), 'omp')
        self.assertEqual(runtime.harness(None), 'omp')
        self.assertIsNone(runtime.harness({'id': 'owner', 'harness': 'other'}))
        self.assertIsNone(runtime.reference(dict(agent_session=dict(row['agent_session'], agent='claude'))))
        self.assertEqual(runtime.transcript_harness(self.path), 'omp')
        self.assertIsNone(runtime.reference(dict(row, agent_session=dict(row['agent_session'], source='unverified'))))

    def test_header_after_title(self):
        self.assertEqual(runtime.session_header(self.path), dict(type='session', id='owner', cwd=str(self.dir)))
        ref = runtime.Reference('omp', 'path', str(self.path))
        self.assertTrue(runtime.session_matches(ref, {'id': 'owner'}, cwd=self.dir))
        self.assertFalse(runtime.session_matches(ref, {'id': 'other'}))
        self.assertFalse(runtime.session_matches(ref, {'id': 'owner'}, cwd=self.dir.parent))
        self.assertFalse(runtime.session_matches(ref, {'id': 'owner', 'harness': 'claude'}))
        self.assertTrue(runtime.session_matches(runtime.Reference('omp', 'id', 'owner'), {'path': str(self.path)}))
        alias = self.dir / 'linked.jsonl'
        alias.symlink_to(self.path)
        self.assertFalse(runtime.session_matches(ref._replace(value=str(alias)), {'id': 'owner'}))
        self.path.write_text('not JSON\n')
        self.assertIs(runtime.session_matches(ref, {'id': 'owner'}), False)

    def test_owner_approval(self):
        approval = self.approval(omp_chat('approve'), omp_ask(FORM), omp_answer(FIELD, LABEL))
        self.assertEqual((approval['call'], approval['session']), ('call-1', str(self.path)))

    def test_refusals(self):
        refuses(self, 'reset_denied', self.approval, omp_ask(FORM), omp_answer(FIELD, LABEL, approved=False))
        refuses(self, 'approval_required', self.approval, omp_chat('{"retry_reset": "approve"}'))
        refuses(self, 'approval_required', self.approval, omp_ask(FORM + ' '), omp_answer(FIELD, LABEL))
        refuses(self, 'reset_held', self.approval, omp_ask(FORM), omp_answer(FIELD, LABEL), omp_answer(FIELD, LABEL))
        unconfirmed = omp_answer(FIELD, LABEL)
        unconfirmed['message']['content'][0]['type'] = 'thinking'
        refuses(self, 'reset_denied', self.approval, omp_ask(FORM), unconfirmed)
        unconfirmed['message']['content'] = [dict(type='text', text='User answers: {"other": "approve"}')]
        refuses(self, 'reset_denied', self.approval, omp_ask(FORM), unconfirmed)
        errored = omp_answer(FIELD, LABEL)
        errored['message'].pop('isError')
        refuses(self, 'reset_denied', self.approval, omp_ask(FORM), errored)
        garbage = self.dir / 'garbage.jsonl'
        garbage.write_text('not json\n')
        refuses(self, 'reset_held', model.owner_approval, runtime.approval_entries(garbage, 0), FORM, field=FIELD,
                label=LABEL, session=str(garbage))


if __name__ == '__main__':
    unittest.main()
