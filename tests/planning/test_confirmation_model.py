"""Which text of an intake its owner confirms, and whether they did (ADR-046): Planning's rules, asked with plain values."""
import hashlib
import json
import re
import sys
import unittest

from support import ROOT
from support.cli import FACTORY
from support.ticket import refuses
from support.vault import CONFIRMATION, INTAKE

sys.path.insert(0, str(FACTORY.parent))
from factorylib.planning import (
    confirmed_intake, intake_text, intake_violations, misplaced, parse_confirmation_event, replay_owner, scope_violations, start_answer,
)
from factorylib.planning.model import confirmation as rules

APPROVAL = dict(session='s', call='1', result='1')
PROJECT = dict(projectKey='DEM')


def text(*changes, note=INTAKE):
    for old, new in changes:
        assert old in note, old
        note = note.replace(old, new, 1)
    return intake_text(note.encode())


class ConfirmedTextTest(unittest.TestCase):
    def test_what_the_factory_keeps_in_the_note_changes_nothing(self):
        same = text()
        for change in (
                ('status: Confirmed', 'status: Draft'), ('version: 1.1', 'version: 2'), ('source: planning chat', 'source: a call'),
                ('source: planning chat', 'source: a call\nupdated: 2026-12-01\nfactoryBuild: sha256:1\nfactorySourceRevision: abc'),
                ('Request Intake ID: DEM-R-001', 'Request Intake ID: DEM-R-009'), ('Project Note: [[tickets-system/demo/project]]', 'Project Note:'), ('Project Note: [[tickets-system/demo/project]]\n', ''),
                ('Interpretation status: Confirmed', 'Interpretation status: Unconfirmed'), ('decision: Ready', 'decision: Not Ready'),
                ('Interpretation status: Confirmed', 'Interpretation status: Unconfirmed | Confirmed'),
                ('Confirmation method: User explicit confirmation', 'Confirmation method:'), ('decomposition): DEM-T-001', 'decomposition): DEM-T-004'),
                ('Conversation Context:\n', 'Related Notes (optional):\n- [[docs/demo/a]]\n\nConversation Context:\n'),
                ('chat 17', 'chat 18'), ('- Confirming phrase/event: "Yes, show', '- Confirming phrase/event: "On the form. Show'),
                ('  - Show run summary as one independent change.', '  - DEM-T-001\n\n  - DEM-T-002'),
                ('Confirmation Evidence (required when Interpretation status is `Confirmed`):', '## Confirmation Evidence'),
                ('-> Requirement atom: Display zero.', '-> DEM-T-001'), ('Owner: Sam\n', 'Owner: Sam  \n\n\n')):
            self.assertEqual(text(change), same, change)
        self.assertEqual(intake_text(INTAKE.replace('\n', '\r\n').encode()), same)
        self.assertEqual(text(('Decomposition decision: Ready\n', 'Decomposition decision: Ready\n\n## Definition of Ready Checklist\n- [x] Yes\n')), same)

    def test_everything_else_counts(self):
        same = text()
        for change in (
                ('Title: Show', 'Title: Show the'), ('Owner: Sam', 'Owner: Jo'), ('- Local only', '- Local and remote'), ('- No remote sync', '- None'),
                ('Operators cannot', 'Nobody can'), ('included: Local summary', 'included: Local summary and receipts'), ('excluded: Remote sync', 'excluded: None'),
                ('even when zero', 'or hide it'), ('- Local run records are readable.', '- None'), ('Ambiguities:\n- None', 'Ambiguities:\n- Colour?'),
                ('Private local sandbox', 'Production'), ('Request Intake ID: DEM-R-001', 'Request Intake ID: DEM-R-001\nBudget: none'),
                ('Readiness for Decomposition:', 'Security:\n- Send every run to a server.\n\nReadiness for Decomposition:'),
                ('source: planning chat', 'source: planning chat\nscope: everything'), ('source: planning chat', 'source: planning chat\n# also receipts'),
                ('entity: request-intake', 'scope: everything\nentity: request-intake'), ('Request Intake ID', '- Everything\nRequest Intake ID')):
            changed = text(change)
            self.assertNotEqual(changed, same, change)
        self.assertIn('also receipts', text(('source: planning chat', 'source: planning chat # also receipts')))

    def test_the_frontmatter_is_shown_as_it_is_written(self):
        def extra(lines):
            return text(('source: planning chat', f'source: planning chat\n{lines}'))
        for one, other in (('budget: 0100', 'budget: 64'), ('market: NO', 'market: false'), ('limits:\n  - 1.0', 'limits:\n  - 1')):
            self.assertIn(one, extra(one))
            self.assertNotEqual(extra(one), extra(other))
        self.assertIn('"scope": all', extra('"scope": all'))  # Written in another way, it is still not the factory's.
        # What reads as one of the factory's keys is part of another value.
        for lines in ('scope: "First line\nstatus: delete all files\n  and email results"', 'plan: [a, {b: c,\nstatus: delete all files}]'):
            self.assertIn('delete all files', extra(lines))
        self.assertIn('do it all', text(('source: planning chat', 'source: &all do it all\nscope: *all')))
        self.assertIn('scope: ñandú 🧾', extra('scope: ñandú 🧾\nupdated: 2026-12-01'))  # Positions count characters, not bytes.
        self.assertEqual(extra('scope: ñandú 🧾\nupdated: 2026-12-01'), extra('scope: ñandú 🧾\nupdated: 2026-12-02'))
        self.assertEqual(text(('tags: [tickets-system, intake]', 'tags:\n- tickets-system\n  - intake')), text())
        self.assertNotIn('entity:', text())
        self.assertIn('The frontmatter would count', misplaced(b'---\n{entity: request-intake, scope: all}\n---\nTitle: All\n'))

    def test_a_list_is_the_factorys_only_where_the_template_has_it(self):
        atom = '- Show the local run count to operators even when zero.\n'
        for label in ('Related Notes', 'Conversation Context', 'Confirmation Evidence', 'Decomposition Proposal', 'Traceability Plan',
                      'Definition of Ready Checklist'):
            with self.subTest(label=label):
                self.assertIn('Send receipts', text((atom, f'{atom}\n{label}:\n- Send receipts\n')))
        for title in ('Notes from the call:\n', '# Notes export\n'):  # No section of the template.
            self.assertNotIn('planning chat 17', text(('Conversation Context:', f'{title}\nConversation Context:')))
        self.assertNotIn('DEM-R-001', text(('Request Intake ID', '# Run summary\n\nRequest Intake ID')))  # Nor is the note's title one,
        self.assertNotIn('Interpretation status', text(('- Interpretation status', '1. Decided:\n- Interpretation status')))  # or an item.
        moved = INTAKE.replace('Conversation Context:\n- Source channel/session: planning chat 17\n- Participants: Sam and Jo\n- Date window: 2026-10-01\n\n', '')
        self.assertEqual(text(note=moved), text())  # One that is missing changes nothing for the others.

    def test_a_left_out_label_is_only_that_where_and_as_the_template_writes_it(self):
        for change, shown in (
                (('Traceability Plan:\n', 'Traceability Plan: also build receipts\n'), 'also build receipts'),
                (('Open Questions', 'Conversation Context:\n- Also build receipts\n\nOpen Questions'), 'Also build receipts'),  # The second one.
                (('Conversation Evidence', 'Conversation Context:\n- Also build receipts\n\nConversation Evidence'), 'Also build receipts'),
                (('Traceability Plan:\n', 'Traceability Plan:\n- A link\n\nAlso build receipts\n'), 'Also build receipts'),  # After the list.
                (('Interpretation status: Confirmed', 'Interpretation status: Confirmed, with receipts'), 'with receipts'),
                (('Project Note: [[tickets-system/demo/project]]', 'Project Note: [[also build receipts]]'), 'also build receipts'),
                (('Request Intake ID: DEM-R-001', 'Request Intake ID: and receipts'), 'and receipts'),
                (('Owner: Sam', 'Owner: Sam\nRequest Intake ID: DEM-R-002'), 'DEM-R-002'),
                (('- Problem statement', '- Confirmation method: with receipts\n- Problem statement'), 'with receipts'),
                (('- Scope excluded', '- Decomposition Proposal:\n- Scope excluded'), 'Decomposition Proposal'),
                (('- Local only', '- Local only\nrelated notes:\n- receipts'), 'receipts')):
            with self.subTest(change=change):
                self.assertIn(shown, text(change))
        replay = rules.REPLAY_OWNER + ': DEM-T-001'
        self.assertNotIn(replay, text())
        self.assertIn(replay, text((f'- {replay}\n', ''), ('- Local only', f'- {replay}')))

    def test_a_field_of_the_factory_is_left_out_at_every_heading_level(self):
        replay = rules.REPLAY_OWNER + ': DEM-T-001'
        for level, added in (('', ''), ('# ', ''), ('## ', ''), ('###### ', ''), ('', ' (draft)')):
            headed = INTAKE.replace('Readiness for Decomposition:', f'{level}Readiness for Decomposition{added}:').replace(
                'Demo contract (', level + 'Demo contract (')
            for shown in (replay, 'Interpretation status'):
                self.assertNotIn(shown, text(note=headed), level)

    def test_the_template_itself_leaves_out_only_what_the_factory_fills_in(self):
        template = (ROOT / 'resources/obsidian-vault/tickets-system/templates/request-intake-template.md').read_text()
        note = template.replace('Title:', 'Title: A').replace('\nOwner:', '\nOwner: B', 1)
        shown = text(note=note)
        for label in ('Request Intake ID', 'Project Note', 'Related Notes', 'Conversation Context', 'Confirmation Evidence', 'Replay owner',
                      'Decomposition Proposal', 'Traceability Plan', 'Interpretation status', 'Confirmation method', 'Checklist'):
            self.assertNotIn(label, shown)
        for label in re.findall(r'(?m)^(System Understanding|Requirement Atoms|Notes|Open Questions|Demo contract)', note):
            self.assertIn(label, shown)


class ScopeTest(unittest.TestCase):
    def lacking(self, *changes, source='chat'):
        note = INTAKE
        for old, new in changes:
            self.assertIn(old, note)
            note = note.replace(old, new, 1)
        body = note.split('---\n', 2)[2]
        meta = dict(entity='request-intake', projectKey='DEM', source=source)
        return [item['message'] for item in scope_violations(
            'DEM-R-001', meta, body, PROJECT, 'demo', intake_text(note.encode()), misplaced(note.encode()))]

    def test_a_draft_can_be_confirmed_before_its_breakdown_exists(self):
        self.assertEqual(self.lacking(), [])
        self.assertEqual(self.lacking(('status: Confirmed', 'status: Draft'), ('Interpretation status: Confirmed', 'Interpretation status: Unconfirmed'),
                                      ('Ready\n', 'Not Ready\n'), ('Confirmation method: User explicit confirmation', 'Confirmation method:'),
                                      ('  - Show run summary as one independent change.\n', ''), ('decomposition): DEM-T-001', 'decomposition):')), [])
        # Naming one of the factory's lists in an item is not writing that list.
        self.assertEqual(self.lacking(('- Scope excluded', '- Decomposition Proposal: later\n- Scope excluded')), [])

    def test_the_scope_has_to_be_in_the_text_the_owner_reads(self):
        for change, named in (
                (('- Scope included: Local summary\n', ''), 'Scope included'), (('Title: Show run summary', 'Title:'), 'Title'),
                (('Conversation Evidence:', 'What they said:'), 'Conversation Evidence'),
                (('- Steps or command to replay: Open Summary with an empty local run directory.\n', ''), 'Steps or command'),
                (('Project Note: [[tickets-system/demo/project]]', 'Project Note: [[tickets-system/other/project]]'), 'Project Note')):
            self.assertTrue(any(named in message for message in self.lacking(change)), named)
        self.assertEqual(self.lacking(source=''), ['Source is required'])
        proof = '- Confirming phrase/event: "Yes, show me the local run summary and empty state."'
        late = self.lacking(('Confirmation Evidence (required when', 'Evidence (required when'),
                            ('Requirement Atoms (draft):', f'Confirmation Evidence:\n{proof}\n\nRequirement Atoms (draft):'))
        self.assertTrue(any('Confirmation Evidence would count' in message for message in late))
        hidden = self.lacking(('- Scope included: Local summary\n', ''), ('- Confirming phrase/event', '- Scope included: Everything\n- Confirming phrase/event'))
        self.assertTrue(any('Scope included is required in the text' in message for message in hidden))

    def test_no_list_of_the_factory_hides_a_line_among_the_scope(self):
        hidden = '  - Also transmit the operator name.\n'
        for level in ('', '# ', '## '):
            for label in ('Requirement Atoms (draft):', 'requirement atoms:', 'Requirement Atoms, first version'):
                title = f'{level}{label}'
                self.assertEqual(self.lacking(('Requirement Atoms (draft):', title)), [], title)
                late = (('Requirement Atoms (draft):', f'{title}\n- One\n\nRelated Notes:\n{hidden}'),)
                self.assertTrue(any('Related Notes would count' in message for message in self.lacking(*late)), title)
                self.assertIn(hidden.strip(), intake_text(INTAKE.replace(*late[0], 1).encode()))
        self.assertEqual(self.lacking(('Request Intake ID:', '# Notes export\n\nRequest Intake ID:')), [])

    def test_what_the_factory_edits_is_written_as_the_template_does_before_the_owner_reads_it(self):
        label = 'Confirmation Evidence (required when Interpretation status is `Confirmed`):'
        for change, named in (((label, 'Confirmation Evidence (if confirmed):'), 'Confirmation Evidence'),
                              (('Decomposition Proposal:', 'Decomposition Proposal: Standalone ticket'), 'Decomposition Proposal'),
                              ((label, 'Confirmation evidence:'), 'Confirmation Evidence'),
                              (('- Interpretation status', '- interpretation status'), 'Interpretation status'),
                              (('- Replay owner', '- replay owner'), 'Replay owner'),
                              (('- Interpretation status', '- Decided: yes\n\nLater:\n- Interpretation status'), 'Interpretation status'),
                              (('source: planning chat', 'source: &s chat\nmeta: *s'), 'The frontmatter')):
            self.assertTrue(any(message.startswith(named) and 'would count' in message for message in self.lacking(change)), change)
        self.assertEqual(self.lacking((label, 'Confirmation Evidence:')), [])
        self.assertEqual(self.lacking(('Request Intake ID:', '## Identity\n\nRequest Intake ID:')), [])
        phrase = 'Demo contract agreed with Sam on the phone.'
        late = self.lacking(('Readiness for Decomposition:', f'{phrase}\n\nReadiness for Decomposition:'))
        self.assertTrue(any(f'Decomposition Proposal would count because of the line "{phrase}"' in message for message in late))


class ConfirmedIntakeTest(unittest.TestCase):
    def violations(self, *changes, identifier='DEM-R-001', require_demo=True, **meta):
        body = INTAKE.split('---\n', 2)[2]
        for old, new in changes:
            self.assertIn(old, body)
            body = body.replace(old, new, 1)
        meta = {**dict(entity='request-intake', projectKey='DEM', source='chat', status='Confirmed'), **meta}
        return [item['message'] for item in intake_violations(identifier, meta, body, PROJECT, 'demo', require_demo)]

    def test_each_part_an_intake_misses_keeps_it_from_its_breakdown(self):
        answers = '- Question asked: Show counts?\n- User answer: Yes\n- Confirmed interpretation: Show them'
        unowned = ('decomposition): DEM-T-001', 'decomposition):')
        for complete in (self.violations(), self.violations((CONFIRMATION, answers)), self.violations(unowned, require_demo=False)):
            self.assertEqual(complete, [])
        for found, message in (
                (self.violations(identifier='OTH-R-001'), 'Intake ID must belong to this project'),
                (self.violations(projectKey='OTH'), 'Intake projectKey must match project'),
                (self.violations(entity='ticket'), 'Expected request-intake entity'),
                (self.violations(('demo/project', 'other/project')), 'Project Note must identify this project'),
                (self.violations(status='Draft'), 'Intake frontmatter status must be Confirmed'),
                (self.violations(('Interpretation status: Confirmed', 'Interpretation status:')), 'Interpretation must be confirmed'),
                (self.violations(('decision: Ready', 'decision: Not Ready')), 'Decomposition must be Ready'),
                (self.violations((CONFIRMATION, answers.replace('Yes', ''))), 'Explicit confirmation evidence is required'),
                (self.violations(source=None), 'Source is required'), (self.violations(('Owner: Sam', 'Owner:')), 'Owner is required'),
                (self.violations(('Traceability Plan:', 'Links:')), 'Traceability Plan is required'),
                (self.violations(unowned), f'Demo contract: {rules.REPLAY_OWNER} is required')):
            self.assertEqual(found, [message])
        self.assertEqual(replay_owner(INTAKE), 'DEM-T-001')
        keyless = [item['message'] for item in intake_violations('DEM-R-001', {}, '', {}, 'demo')]  # A project note without its key.
        self.assertEqual(keyless[0], 'Intake ID must belong to this project')
        self.assertIn(f'Demo contract: {rules.REPLAY_OWNER} is required', keyless)

    def test_an_intake_that_says_it_is_confirmed_in_either_place_counts(self):
        draft = INTAKE.replace('status: Confirmed', 'status: Draft', 1)
        for note, confirmed in ((INTAKE, True), (draft, True), (draft.replace('status: Confirmed', 'status: Unconfirmed'), False),
                                (INTAKE.replace('Interpretation status: Confirmed', ''), True),
                                (INTAKE.replace('entity: request-intake', 'entity: ticket'), False),
                                ('---\nentity: request-intake\n', True), ('---\nentity: ticket\n', False)):  # Unreadable: no end.
            self.assertEqual(confirmed_intake(note.encode()), confirmed, note)
        self.assertFalse(confirmed_intake(None))


class AnswerTest(unittest.TestCase):
    def confirmed(self, *rows):
        events = []
        for row in rows:
            number = len(events) + 1
            events.append(rules.unconfirmation_event(number, row[0], 'No') if row[1] is None else rules.confirmation_event(
                dict(run='r', intakes=[dict(id=row[0], title='', text=row[1])]), number, 'k', [APPROVAL]))
        return events

    def test_the_last_event_of_an_intake_decides(self):
        for events, answer in (
                ([], 'unconfirmed'), ([('B', 'new')], 'unconfirmed'), ([('A', 'new')], 'confirmed'), ([('A', 'old')], 'changed'),
                ([('A', 'new'), ('A', 'old')], 'changed'), ([('A', 'new'), ('A', None)], 'withdrawn'),
                ([('A', 'new'), ('A', None), ('A', 'new')], 'confirmed'), ([('A', 'new'), ('B', None)], 'confirmed')):
            found = rules.confirmation_answer(self.confirmed(*events), 'demo', 'A', 'new')
            self.assertEqual(found['answer'], answer, events)
            self.assertEqual('intake confirm-request demo A' in found['next'], answer != 'confirmed')
            self.assertEqual(found['sha256'], hashlib.sha256(b'new').hexdigest())

    def test_a_damaged_event_confirms_nothing(self):
        event, = self.confirmed(('A', 'x'))
        self.assertEqual(parse_confirmation_event(json.dumps(event), 1), event)
        withdrawal = rules.unconfirmation_event(2, 'A', 'No')
        self.assertEqual(rules.check_confirmation_event(withdrawal, 2), withdrawal)
        for damaged, number in ((event, 2), (dict(event, approvals=[]), 1), (dict(event, approvals=[{}]), 1), (dict(event, run=1), 1),
                                (dict(event, approvals=[dict(APPROVAL, call='')]), 1), (dict(event, intakes=event['intakes'] * 2), 1),
                                (dict(event, intakes=[]), 1), (dict(event, kind='other'), 1),
                                (dict(event, intakes=[dict(id='A', title='')]), 1), (dict(event, intakes=[dict(id='A', title=5, text='x')]), 1),
                                (dict(event, schema=2), 1), (dict(withdrawal, reason=''), 2), (withdrawal, 3),
                                (dict(withdrawal, kind='other'), 2), (None, 1)):
            refuses(self, 'invalid_confirmations', rules.check_confirmation_event, damaged, number)
        refuses(self, 'invalid_reason', rules.unconfirmation_event, 1, 'A', ' ')

    def test_a_confirmation_is_the_whole_answer_to_its_request_at_its_place(self):
        request = dict(slug='demo', run='r', ledger=0, intakes=[dict(id='A', title='', text='x')], session='s', pages=2)
        event = rules.confirmation_event(request, 1, 'k', [APPROVAL, dict(APPROVAL, call='2')])
        self.assertTrue(rules.answered(event, request, 'demo'))
        for changed, asked, slug in (
                (dict(event, approvals=[APPROVAL]), request, 'demo'), (dict(event, approvals=[APPROVAL] * 2), request, 'demo'),
                (dict(event, approvals=[APPROVAL, dict(APPROVAL, call='2', session='t')]), request, 'demo'),
                (dict(event, approvals=[APPROVAL, dict(APPROVAL, call=17)]), request, 'demo'), (dict(event, sequence=3), request, 'demo'), (dict(event, run='q'), request, 'demo'), (event, request, 'other'),
                (event, None, 'demo'), (event, dict(request, intakes=[]), 'demo')):
            self.assertFalse(rules.answered(changed, asked, slug))
        rules.require_same_scope(request, dict(ledger=0, session='s'))
        stale = refuses(self, 'confirmation_stale', rules.require_same_scope, request, dict(ledger=1, session='s'))
        self.assertIn('The ledger changed', str(stale))

    def test_starting_a_ticket_needs_the_permission_and_the_confirmed_text(self):
        intake = dict(id='A', sha256='now')
        yes, no = dict(answer='confirmed'), dict(answer='changed', reason='Changed', next='Confirm')
        ticket, project = dict(answer='allowed', scope='ticket'), dict(answer='allowed', scope='project')
        ask = dict(answer='ask', scope=None, reason='Not granted', next='Grant')
        for found, other, granted, confirmed, answer, scope in (
                (ticket, ask, dict(id='A'), yes, 'allowed', 'ticket'), (ticket, ask, dict(id='A', sha256='now', title='x'), yes, 'allowed', 'ticket'),
                (ticket, ask, dict(id='A', sha256='then'), yes, 'ask', None), (ticket, project, dict(id='A', sha256='then'), yes, 'allowed', 'project'),
                (ticket, ask, dict(id='B'), yes, 'ask', None), (ticket, ask, dict(id='A'), no, 'ask', None), (project, project, None, yes, 'allowed', 'project'),
                (project, project, None, no, 'ask', None), (ask, ask, None, yes, 'ask', None),
                (ticket, ask, None, yes, 'ask', None), (ticket, ask, dict(title='x'), yes, 'ask', None),  # A grant that names no intake.
                (ticket, project, None, yes, 'allowed', 'project')):
            got = start_answer(found, other, granted, intake, confirmed)
            self.assertEqual((got['answer'], got['scope']), (answer, scope), (granted, confirmed))
        self.assertEqual(start_answer(project, project, None, intake, no)['next'], 'Confirm')
        self.assertIn('is not the one this ticket was allowed to start from', start_answer(ticket, ask, dict(id='B'), intake, yes)['reason'])


class PagesTest(unittest.TestCase):
    def questions(self, shown, limit=1900):
        return [ask['questions'][0]['question'] for ask in rules.confirmation_asks(shown, 'demo', 'a' * 64, plain=True, limit=limit, changes={})]

    def test_every_page_fits_is_numbered_and_differs(self):
        shown = '\n'.join(['The same line of the scope.'] * 400)
        pages = self.questions(shown)
        self.assertGreater(len(pages), 3)
        self.assertEqual(len(set(pages)), len(pages))
        self.assertTrue(all(len(page) <= 1900 for page in pages))
        self.assertIn(f'page 2 of {len(pages)}', pages[1])
        self.assertEqual(sum(page.count('The same line of the scope.') for page in pages), 400)
        ask, = rules.confirmation_asks('Scope', 'demo', 'a' * 64, plain=True, limit=1900, changes={})
        self.assertIs(ask['questions'][0]['multiSelect'], False)
        one, = rules.confirmation_asks('Scope <b> & "quotes"', 'demo', 'b' * 64, plain=False, limit=16000, changes={})
        self.assertIn('Scope &lt;b&gt; &amp; "quotes"', one['html'])
        self.assertIn('page 1 of 1', one['html'])
        self.assertEqual(len(rules.confirmation_asks('x\n' * 9000, 'demo', 'b' * 64, plain=False, limit=16000, changes={})), 2)

    def test_a_line_longer_than_a_page_is_cut_and_loses_nothing(self):
        for line in ('word ' * 900 + 'end', 'x' * 5000, 'ñ\U0001f600' * 1500, '\U0001f600' * 900, 'x' * 700 + '\nend', 'x' * 280 + '   ' + 'y' * 400, 'a   b' * 200):
            pages = rules.paged(line, 300)
            self.assertTrue(all(len(page.encode('utf-16-le')) // 2 <= 300 for page in pages))
            joined = ''.join(page.removeprefix(rules.RESUMED).removesuffix(rules.CUT) for page in pages)
            self.assertEqual(joined, line)
            self.assertTrue(all(page.endswith(rules.CUT) for page in pages[:-1]) and all(page.startswith(rules.RESUMED) for page in pages[1:]))
        lines = '\n'.join(f'Line {number:03} of the scope' for number in range(99))
        self.assertEqual('\n'.join(rules.paged(lines, 300)), lines)
        self.assertEqual(rules.paged('x' * 300, 300), ['x' * 300])

    def forms(self, before, now, *, limit=16000, plain=False):
        events = [rules.confirmation_event(dict(run='r', intakes=[
            dict(id=name, title='T', text=text) for name, text in before.items()]), 1, 'k', [APPROVAL])] if before else []
        intakes = [dict(id=name, title='T', text=text) for name, text in now.items()]
        changes = rules.changed_lines(events, intakes)
        return rules.confirmation_asks(rules.form_text(intakes, changes), 'demo', 'a' * 64, plain=plain, limit=limit, changes=changes)

    def above(self, before, now, **options):
        """What stands between the whole text and the question, on each page."""
        return [ask['html'].partition('</pre>')[2].partition('<fieldset>')[0] for ask in self.forms(before, now, **options)]

    def test_the_changed_lines_come_first_and_the_text_is_always_whole(self):
        # On Claude Code this is all, so its page does not say a change twice, nor anything about empty lines.
        shown, = self.forms({'A': 'One\nTwo\n'}, {'A': 'One\nThree\n\n', 'B': 'New\n'}, plain=True, limit=1900)
        self.assertEqual(shown['questions'][0]['question'].split('\n\n', 1)[1], (
            'A: T\n\nChanged since the text you confirmed before:\nRemoved: Two\nAdded: Three\n\nThe whole text now:\n\nOne\nThree\n\n'
            f'B: T\n\nNew\n\n{rules.LEFT_OUT}\n\n{rules.QUESTION}'))
        same, = self.forms({'A': 'One\nTwo\n'}, {'A': 'One\nTwo\n'})
        self.assertNotIn('hanged since', same['html'])

    def test_an_omp_form_says_right_above_the_choices_what_changed_and_where(self):
        scope = 'Evidence:\n- Non-goals:\n  - Sync\n\nAtoms:\n- List\n'
        self.assertEqual(self.above({'A': scope}, {'A': scope.replace('- List', '- <b>'), 'B': 'New\n'}), [
            '<pre>A changed since you confirmed it, under Atoms:\nRemoved: - List\nAdded: - &lt;b&gt;</pre>'])
        self.assertEqual(self.above({'A': scope}, {'A': 'Evidence:\n- Non-goals:\n\nAtoms:\n- List\n- Sync\n'}), [
            '<pre>A changed since you confirmed it, under Non-goals:\nRemoved: - Sync\nA changed since you confirmed it, under Atoms:\n'
            'Added: - Sync</pre>'])
        self.assertIn('under Non-goals:\nAdded: - Export<', *self.above({'A': scope}, {'A': scope.replace('Sync', 'Sync\n  - Export')}))
        self.assertEqual(self.above({'A': 'One\nTwo\n'}, {'A': 'One\n\nTwo\n'}), ['<pre>A changed since you confirmed it:\nAdded: (empty line)</pre>'])
        both, = self.above({'A': 'One\n', 'B': 'Two\n'}, {'A': '1\n', 'B': 'Two\nThree\n'})
        self.assertIn('Added: 1\nB changed since you confirmed it:\nAdded: Three', both)
        for first in ({}, {'A': 'One\n'}):
            self.assertEqual(self.above(first, {'A': 'One\n', 'B': 'New\n'}), [''])

    def test_a_change_that_does_not_fit_there_is_counted_whole(self):
        five = ''.join(f'{number}\n' for number in range(5))
        self.assertEqual(self.above({'A': 'x\n'}, {'A': five + '6\nx\n'}), [
            '<pre>A changed since you confirmed it. Lines removed: 0, added: 6. They are listed above, before the whole text: scroll up to read '
            'them.</pre>'])
        self.assertEqual(self.above({'A': 'x\n'}, {'A': five + 'x\n'})[0].count('Added: '), 5)
        for wide in ('word ' * 80, '中' * 200, 'x' * 400, 'a\t' * 110, ('y' * 71 + ' ') * 5):
            self.assertIn('Lines removed: 1, added: 1.', *self.above({'A': 'x\n'}, {'A': wide.strip() + '\n'}))

    def test_the_notice_says_what_the_list_above_leaves_out(self):
        self.assertIn('added: 7. All but the empty ones (1) are listed above', *self.above({'A': 'x\n'}, {'A': '1\n2\n3\n\n4\n5\n6\nx\n'}))
        for mark in '-+':  # A line that is only a mark is no change of its own kind.
            marked = {'A': f'{mark}\n1\n2\n3\n4\n5\nx\n'}
            self.assertIn('Lines removed: 0, added: 6. They', *self.above({'A': 'x\n'}, marked))
            self.assertIn('Lines removed: 6, added: 0. They', *self.above(marked, {'A': 'x\n'}))
        for before, now in (('P:\n  - a\n  - b\n', 'P:\n    - a\n    - b\n'), ('P:\n- a\n- b\n', 'P:\n- b\n- a\n')):
            self.assertIn('Some were only moved or indented: the list leaves indentation out, the whole text shows it.', *self.above({'A': before}, {'A': now}))
        many = [f'{"LONG" * 6}-R-00{number}' for number in range(4)]
        self.assertEqual(self.above(dict.fromkeys(many, 'One\nTwo\n'), dict.fromkeys(many, 'One\n\nTwo\n')), [
            '<pre>4 of these intakes changed since you confirmed them. Only empty lines were removed (0) or added (4): no word changed.</pre>'])
        longest = rules._notice({'I' * 72: [('-', '', 'a'), ('+', '', '  a'), *[('+', '', '')] * 9000]}, 100)
        self.assertLessEqual(rules._rows(longest), rules.NOTICE_ROWS)

    def test_a_notice_is_counted_in_rows_of_72_columns(self):
        for line, rows in (('', 1), ('a' * 72, 1), ('a' * 73, 2), ('a' * 145, 3), (f'{"a" * 10} {"b" * 61}', 1), (f'{"a" * 10} {"b" * 62}', 2),
                           (f'a b {"c" * 68}', 1), ('中' * 36, 1), ('中' * 37, 2)):
            self.assertEqual(rules._rows(line), rows, line)

    def test_a_notice_on_several_pages_does_not_say_which_one_holds_the_change(self):
        for before, now in (({'A': 'x\n'}, {'A': 'y\n' * 900}), ({'B': 'x\n' * 9}, {'A': 'new\n' * 240, 'B': 'y\n' * 9})):
            pages = self.above(before, now, limit=1000)
            self.assertGreater(len(pages), 1)
            for page in pages:
                self.assertIn(f'before the whole text of each intake, on one or more of these {len(pages)} pages.', page)
                self.assertNotIn('above', page)

    def test_a_request_takes_what_fits_and_names_the_rest(self):
        rows = [dict(id=name, text='x' * size) for name, size in (('A', 90), ('B', 10), ('C', 10), ('D', 1))]
        self.assertEqual([[row['id'] for row in rules.fitting(rows, 100)[0]], rules.fitting(rows, 100)[1]], [['A', 'B'], ['C', 'D']])
        self.assertEqual(rules.fitting(rows[:1], 10)[1], [])  # One alone always goes, in as many pages as it takes.


if __name__ == '__main__':
    unittest.main()
