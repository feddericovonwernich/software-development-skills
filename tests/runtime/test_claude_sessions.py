"""The Claude Code harness adapter (runtime/_claude.py, ADR-027), on synthetic Claude Code transcripts and Herdr rows.

Herdr reports `agent: claude` for a Claude Code pane but no session reference without its Claude integration,
so the foreground launch argument (`claude --session-id <uuid>`) identifies the session.
"""
import os
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch

from support.cli import FACTORY
from support.continuity import StructuredHerdr
from support.ticket import refuses
from support.transcripts import KEEP, claude_answer, claude_ask, claude_asked, claude_header, claude_typed, write

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import _approval
from factorylib.core import Failure
from factorylib.delivery import ticket as model
from factorylib.planning import with_delegate

SESSION = '11111111-2222-4333-8444-555555555555'
OTHER = '66666666-7777-4888-8999-000000000000'
FORM, FIELD, LABEL = '<form><input type="radio" name="retry_reset" value="approve"></form>', 'retry_reset', 'Approve'


class ClaudeTranscriptTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.cwd = self.dir / 'checkout.v2_x'
        self.enterContext(patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.dir / 'config')))
        self.ref = runtime.Reference('claude', 'id', SESSION)
        self.path = runtime.transcript(self.ref, self.cwd)
        write(self.path, claude_header(SESSION, self.cwd))

    def approval(self, *entries):
        offset = self.path.stat().st_size
        write(self.path, entries)
        return model.owner_approval(runtime.approval_entries(self.path, offset, 'claude'), FORM, field=FIELD,
                                    label=LABEL, session=str(self.path))

    def test_transcript_location(self):
        slug = str(self.cwd).replace('/', '-').replace('.', '-').replace('_', '-')
        self.assertEqual(self.path, self.dir / 'config/projects' / slug / f'{SESSION}.jsonl')
        self.assertIsNone(runtime.transcript(runtime.Reference('claude', 'id', '../escape'), self.cwd))
        self.assertIsNone(runtime.transcript(self.ref, '/' + 'x' * 200))
        self.assertEqual(runtime.transcript_harness(self.path), 'claude')

    def test_header_is_the_first_entry_with_a_cwd(self):
        self.assertEqual(runtime.session_header(self.path, 'claude'), dict(type='session', id=SESSION, cwd=str(self.cwd)))
        mixed = self.dir / 'mixed.jsonl'
        write(mixed, [*claude_header(SESSION, self.cwd)[:2], *claude_header(OTHER, self.cwd)[2:]])
        self.assertRaises(ValueError, runtime.session_header, mixed, 'claude')
        empty = self.dir / 'empty.jsonl'
        write(empty, claude_header(SESSION, self.cwd)[:3])
        self.assertRaises(ValueError, runtime.session_header, empty, 'claude')
        for entry in ([], dict(cwd=str(self.cwd)), dict(sessionId=SESSION, cwd=1),
                      dict(sessionId='', cwd=str(self.cwd)), dict(sessionId=123, cwd=str(self.cwd))):
            with self.subTest(entry=entry):
                write(empty, [entry], mode='w')
                self.assertRaises(ValueError, runtime.session_header, empty, 'claude')

    def test_session_matches_on_its_harness(self):
        path = runtime.Reference('claude', 'path', str(self.path))
        self.assertTrue(runtime.session_matches(path, {'id': SESSION, 'harness': 'claude'}, cwd=self.cwd))
        self.assertEqual(runtime.transcript(path, self.cwd), self.path)
        self.assertFalse(runtime.session_matches(path, {'id': OTHER, 'harness': 'claude'}))
        self.assertFalse(runtime.session_matches(path, {'id': SESSION, 'harness': 'claude'}, cwd=self.dir))
        self.assertFalse(runtime.session_matches(path, {'id': SESSION}))
        self.assertTrue(runtime.session_matches(self.ref, {'path': str(self.path), 'harness': 'claude'}))
        row = dict(agent='claude', agent_session=dict(source='herdr:claude', agent='claude', kind='id', value=SESSION))
        self.assertEqual(runtime.reference(row), self.ref)

    def test_owner_approval(self):
        approval = self.approval(claude_typed(SESSION, self.cwd, 'approve'), claude_ask(SESSION, self.cwd, FORM, LABEL),
                                 claude_answer(SESSION, self.cwd, FORM, LABEL))
        self.assertEqual((approval['call'], approval['session']), ('toolu_01', str(self.path)))

    def test_refusals(self):
        ask = claude_ask(SESSION, self.cwd, FORM, LABEL)
        refuses(self, 'reset_denied', self.approval, ask, claude_answer(SESSION, self.cwd, FORM, 'Keep blocked'))
        refuses(self, 'reset_denied', self.approval, ask, claude_answer(SESSION, self.cwd, FORM, LABEL, error=True))
        # A typed message, a meta entry or a subagent's exchange is not the owner's native decision.
        refuses(self, 'approval_required', self.approval, claude_typed(SESSION, self.cwd, LABEL),
                claude_typed(SESSION, self.cwd, f'"{FORM}"="{LABEL}"', isMeta=True))
        refuses(self, 'approval_required', self.approval, claude_ask(SESSION, self.cwd, FORM, LABEL, isSidechain=True),
                claude_answer(SESSION, self.cwd, FORM, LABEL, isSidechain=True))
        refuses(self, 'approval_required', self.approval, ask, claude_answer(SESSION, self.cwd, FORM, LABEL, isMeta=True))
        refuses(self, 'approval_required', self.approval, claude_ask(SESSION, self.cwd, FORM + ' ', LABEL),
                claude_answer(SESSION, self.cwd, FORM + ' ', LABEL))
        refuses(self, 'reset_held', self.approval, ask, claude_answer(SESSION, self.cwd, FORM, LABEL),
                claude_answer(SESSION, self.cwd, FORM, LABEL))
        ask['message']['content'][0]['input'] = {}
        refuses(self, 'approval_required', self.approval, ask, claude_answer(SESSION, self.cwd, FORM, LABEL))


class ClaudeLocateTest(StructuredHerdr, unittest.TestCase):
    def setUp(self):
        self.install_snapshot()
        self.cwd = str(Path(self.enterContext(TemporaryDirectory())).resolve())
        self.refs = {'id': SESSION, 'harness': 'claude'}

    def pane(self, pane, argv, *, name='claude', session=None, status='working'):
        # Claude Code's MCP servers share its foreground process group.
        processes = [dict(pid=20, name=name, cwd=self.cwd, argv=argv), dict(pid=21, name='uv', cwd=self.cwd, argv=['uv'])]
        row = dict(pane_id=pane, workspace_id=pane.split(':')[0], agent='claude', agent_status=status, cwd=self.cwd,
                   process_info=dict(pane_id=pane, foreground_process_group_id=20, foreground_processes=processes))
        if session:
            row['agent_session'] = dict(source='herdr:claude', agent='claude', kind='id', value=session)
        return row

    def locate(self, *rows, refs=None, original='w1:p1'):
        self.observe(*rows)
        return runtime.locate(runtime.snapshot(), original, self.refs if refs is None else refs, self.cwd)

    def test_foreground_launch_identifies_the_session(self):
        launched = self.pane('w1:p2', ['claude', '--session-id', SESSION, '--model', 'opus'])
        unrelated = self.pane('w1:p3', ['claude'])
        self.assertEqual(self.locate(launched, unrelated), ('working', 'w1:p2'))
        self.assertEqual(self.locate(self.pane('w1:p2', ['claude', f'--session-id={SESSION}'], status='idle')),
                         ('idle', 'w1:p2'))
        self.assertEqual(self.locate(self.pane('w1:p2', ['claude', '--resume', SESSION])), ('working', 'w1:p2'))
        self.assertEqual(self.locate(launched, self.pane('w1:p4', ['claude', '--session-id', SESSION])), ('unknown', 'w1:p1'))
        self.assertEqual(self.locate(self.pane('w1:p2', ['node', 'cli.js'], name='node')), ('unknown', 'w1:p1'))
        self.assertEqual(self.locate(launched, refs=dict(self.refs, harness='other')), ('unknown', 'w1:p1'))
        launched['process_info']['pane_id'] = 'w1:p3'
        self.assertEqual(self.locate(launched), ('unknown', 'w1:p1'))

    def test_other_sessions_are_not_followed(self):
        for argv in (['claude', '--session-id', OTHER], ['claude', '--resume', SESSION, '--fork-session'],
                     ['claude', '--session-id', SESSION, '--resume', OTHER]):
            with self.subTest(argv=argv):
                self.assertEqual(self.locate(self.pane('w1:p2', argv), original='w1:p9'), ('missing', 'w1:p9'))
        # An OMP reference never finds a Claude Code pane, nor a Claude reference an OMP one.
        self.assertEqual(self.locate(self.pane('w1:p2', ['claude', '--session-id', SESSION]), refs={'id': SESSION},
                                     original='w1:p9'), ('missing', 'w1:p9'))
        omp = dict(pane_id='w1:p2', workspace_id='w1', agent='omp', agent_status='idle', cwd=self.cwd,
                   agent_session=dict(source='herdr:omp', agent='omp', kind='id', value=SESSION))
        self.assertEqual(self.locate(omp, original='w1:p9'), ('missing', 'w1:p9'))


    def test_herdr_reference_corroborates(self):
        reported = self.pane('w1:p2', ['claude'], session=SESSION)
        self.assertEqual(self.locate(reported), ('working', 'w1:p2'))
        path = Path(self.cwd) / f'{SESSION}.jsonl'
        write(path, claude_header(SESSION, self.cwd))
        self.assertEqual(runtime.locate(runtime.snapshot(), 'w1:p1', dict(self.refs, path=str(path))),
                         ('working', 'w1:p2'))
        self.assertEqual(self.locate(self.pane('w1:p2', ['claude', '--session-id', SESSION], session=OTHER),
                                     original='w1:p9'), ('missing', 'w1:p9'))


class ClaudeOwnerApprovalTest(StructuredHerdr, unittest.TestCase):
    """The scheduling owner's session and approval as the reset, legacy and reviewer decisions ask for them."""

    def setUp(self):
        self.install_snapshot()
        self.dir = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.planning = self.dir / 'planning'
        self.enterContext(patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.dir / 'config'), HERDR_PANE_ID='w1:p1'))
        self.owner = dict(run='r', pane='w1:p1', factory_run='/f', session_id=SESSION, harness='claude')
        self.transcript = runtime.transcript(runtime.Reference('claude', 'id', SESSION), self.planning)
        write(self.transcript, claude_header(SESSION, self.planning))
        launch = dict(pid=20, name='claude', cwd=str(self.planning), argv=['claude', '--session-id', SESSION])
        self.row = dict(pane_id='w1:p1', workspace_id='w1', agent='claude', agent_status='working', cwd=str(self.planning),
                        process_info=dict(pane_id='w1:p1', foreground_process_group_id=20, foreground_processes=[launch]))

    def session(self, row=None, owner=None):
        self.observe(row or self.row)
        return _approval.session(runtime.snapshot(), owner or self.owner, self.planning)

    def test_owner_transcript_and_approval(self):
        path = self.session()
        self.assertEqual(path, self.transcript)
        offset = path.stat().st_size
        write(path, [claude_typed(SESSION, self.planning, LABEL), claude_ask(SESSION, self.planning, FORM, LABEL),
                     claude_answer(SESSION, self.planning, FORM, LABEL)])
        approval = _approval.verify(path, FORM, offset, field=FIELD, label=LABEL)
        self.assertEqual((approval['session'], approval['call']), (str(path), 'toolu_01'))

    def test_the_choice_of_a_delegate_needs_every_choice_of_the_form(self):
        """O-L9: the coordinator writes the options here, so one of them can be missing. ADR-053."""
        offered = dict(name='Robin', delegation=1, kinds=['items'])
        events = [dict(kind='delegation', name='Robin', sequence=1, answers=['items'], until='9999-01-01T00:00:00Z')]
        form = with_delegate(f'<form><fieldset><label><input value="deny">{KEEP}</label><label><input value="approve">{LABEL}</label></fieldset></form>',
                             offered, field=FIELD, label=LABEL)
        mine, path = f"I am Robin, the owner's delegate: {LABEL}", self.session()

        def answered(label, *options, call):
            offset = path.stat().st_size
            question = dict(question=form, header='Decision', multiSelect=False, options=[dict(label=name, description='') for name in options])
            write(path, [claude_asked(SESSION, self.planning, dict(questions=[question]), call), claude_answer(SESSION, self.planning, form, label, call=call)])
            return _approval.verify(path, form, offset, field=FIELD, label=LABEL, offered=offered, standing=lambda: events)
        self.assertEqual(answered(mine, KEEP, LABEL, mine, call='a')['delegate'], dict(name='Robin', delegation=1))
        self.assertNotIn('delegate', answered(LABEL, KEEP, LABEL, mine, call='b'))
        for number, (label, options) in enumerate(((LABEL, (KEEP, LABEL)), (mine, (KEEP, mine)), (mine, (KEEP, LABEL, mine, 'Other')))):
            with self.assertRaises(Failure) as caught:
                answered(label, *options, call=f'c{number}')
            self.assertEqual(caught.exception.code, 'reset_held')

    def test_owner_must_be_the_launched_session(self):
        other = dict(self.row['process_info']['foreground_processes'][0], argv=['claude', '--session-id', OTHER])
        moved = dict(self.row, process_info=dict(self.row['process_info'], foreground_processes=[other]))
        for row, owner in ((moved, None), (None, dict(self.owner, harness='omp')), (None, dict(self.owner, harness='x'))):
            with self.subTest(owner=owner), self.assertRaises(Failure):
                self.session(row, owner)
        for fields in (dict(pane='bad'), dict(session='relative'), dict(session_id=''), dict(session=str(self.transcript))):
            with self.subTest(fields=fields), self.assertRaises(Failure) as caught:
                self.session(owner={**self.owner, **fields})
            self.assertEqual(caught.exception.code, 'continuity_owner')
        self.transcript.unlink()
        with self.assertRaisesRegex(Failure, 'original native session'):
            self.session()
        write(self.transcript, [dict(cwd=str(self.planning))], mode='w')
        with self.assertRaisesRegex(Failure, 'verify owner session header'):
            self.session()
        write(self.transcript, claude_header(OTHER, self.planning), mode='w')
        with self.assertRaises(Failure) as caught:
            self.session()
        self.assertEqual(caught.exception.code, 'reset_held')


if __name__ == '__main__':
    unittest.main()
