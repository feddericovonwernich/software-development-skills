"""May this answer count for the project's owner? (ADR-053)

Planning's `answered_by` decides it for every form, from the choice that was picked, what the request keeps for the delegate and
the ledger of delegations at that moment. `cli/_approval.py` is its only caller, and a guard rule keeps it so.
"""
from datetime import datetime, timezone
import sys
import unittest

from support import owner_forms
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.core import Failure
from factorylib.delivery.assignment import coordinator_name, names_session, owner_name
from factorylib.delivery.gate import delegable_answer, look_waiver, owner_answer, require_not_the_owners
from factorylib.delivery.gate.model.answers import check_owner_answer
from factorylib.delivery.ticket import brief_intake, decision_view, decisions_text, pinned_intake, recorded, require_one_answerer

NOW, END = '2026-06-01T10:00:00Z', '2026-06-08T10:00:00Z'
NAME = 'Robin'
APPROVAL = owner_forms.APPROVAL


def named(sequence=1, answers=('intakes', 'items'), until=END, name=NAME):
    return dict(schema=1, sequence=sequence, kind='delegation', name=name, answers=list(answers), until=until, run='run-1',
                request='a' * 64, approval=APPROVAL)


def ended(sequence=2):
    return planning.end_delegation(sequence, 'The owner is back')


class Refusal(unittest.TestCase):
    def refused(self, code, call, *args, **options):
        with self.assertRaises(Failure) as caught:
            call(*args, **options)
        self.assertEqual(caught.exception.code, code)
        return str(caught.exception)


class AnswerTest(Refusal):
    def counts(self, events, kinds=('items',), *, chosen=True, now=NOW, offered=None):
        offered = offered or dict(name=NAME, delegation=1, kinds=list(kinds))
        return planning.answered_by(chosen, offered, lambda: events, now)

    def test_the_owner_always_answers_and_the_delegate_while_it_is_in_force(self):
        def unread():
            raise AssertionError('An answer of the owner does not read the delegations')
        for offered in (None, dict(name=NAME, delegation=1, kinds=['items'])):
            self.assertIsNone(planning.answered_by(False, offered, unread, NOW))
        self.assertEqual(self.counts([named()]), dict(name=NAME, delegation=1))
        self.assertEqual(self.counts([named()], now='2026-06-08T09:59:59Z')['name'], NAME)
        both = self.counts([ended(1), named(2)], offered=dict(name=NAME, delegation=2, kinds=['items']))
        self.assertEqual(both['delegation'], 2)

    def test_an_answer_after_the_end_or_a_change_does_not_count(self):
        for events, now in (([named()], END), ([named()], '2026-07-01T00:00:00Z'), ([named(), ended()], NOW), ([], NOW),
                            ([named(), named(2)], NOW), ([named(), named(2, name='Alex')], NOW)):
            with self.subTest(events=len(events), now=now):
                self.refused('delegation_ended', self.counts, events, now=now)

    def test_a_kind_that_the_owner_did_not_list_stays_theirs(self):
        self.assertIn('data-risk', self.refused('delegate_not_allowed', self.counts, [named()], ['data-risk']))
        self.refused('delegate_not_allowed', self.counts, [named()], ['ticket-permissions', 'items'])
        self.refused('delegate_not_allowed', planning.answered_by, True, None, lambda: [named()], NOW)

    def test_a_form_offers_the_choice_only_for_what_is_listed(self):
        self.assertEqual(planning.offer([named()], ['items'], NOW), dict(name=NAME, delegation=1, kinds=['items']))
        for events, kinds, now in (([named()], [], NOW), ([named()], ['leftovers'], NOW), ([named()], ['items', 'budgets'], NOW),
                                   ([named()], ['items'], END), ([named(), ended()], ['items'], NOW), ([], ['items'], NOW)):
            self.assertIsNone(planning.offer(events, kinds, now))

    def test_one_of_them_answers_every_page(self):
        mine, theirs = dict(APPROVAL), dict(APPROVAL, delegate=True)
        self.assertFalse(require_one_answerer([mine, mine]))
        self.assertTrue(require_one_answerer([theirs, theirs]))
        self.refused('reset_held', require_one_answerer, [mine, theirs])

    def test_a_recorded_answer_names_only_the_delegate_it_was_asked_of(self):
        offered = dict(name=NAME, delegation=1, kinds=['items'])
        for approval, request, valid in (
                (APPROVAL, {}, True), (APPROVAL, dict(delegate=offered), True),
                (dict(APPROVAL, delegate=dict(name=NAME, delegation=1)), dict(delegate=offered), True),
                (dict(APPROVAL, delegate=dict(name=NAME, delegation=1)), {}, False), (dict(APPROVAL, delegate=True), dict(delegate=offered), False),
                (dict(APPROVAL, delegate=dict(name='Alex', delegation=1)), dict(delegate=offered), False),
                (dict(APPROVAL, delegate=dict(name=NAME, delegation=2)), dict(delegate=offered), False)):
            self.assertEqual(planning.attributed(approval, request), valid)
        question = dict(owner_forms.QUESTIONS['item'])
        event = owner_answer(question, 1, 'a' * 64, dict(APPROVAL, delegate=dict(name=NAME, delegation=1)))
        self.refused('invalid_answers', check_owner_answer, event, question)
        check_owner_answer(event, dict(question, delegate=offered))


class NamingTest(Refusal):
    def test_a_name_is_plain_and_means_neither_the_owner_nor_the_factory(self):
        for name in ('Robin', 'A. B. Smith-Jones', 'Zoë', 'helper 2', 'x' * 40):
            self.assertEqual(planning.delegate_name(name, names_session(name)), name)
        for name in ('', ' Robin', 'Robin ', 'Ro  bin', 'x' * 41, 'Ro\nbin', 'Ro<b>', 'Ro_bin', '-x', 'owner', 'The Owner', 'me', 'Factory',
                     'the-coordinator', 'delegate', coordinator_name('DEM'), owner_name('DEM-T-001', 1), 'dem-t-001-tests-author-1',
                     'dem-t-001-code-s01-b-2'):
            with self.subTest(name=name):
                self.refused('invalid_delegation', planning.delegate_name, name, names_session(name))

    def test_each_kind_is_named_once_and_there_is_always_an_end(self):
        self.assertEqual(planning.delegated_answers(['budgets', 'intakes']), ['intakes', 'budgets'])
        for values in ([], ['items', 'items'], ['project-permissions'], ['everything']):
            self.refused('invalid_delegation', planning.delegated_answers, values)
        now = datetime(2026, 6, 1, 10, tzinfo=timezone.utc)
        self.assertEqual(planning.delegation_end(now, planning.USUAL_DAYS), END)
        for days in (0, -1, 31):
            self.refused('invalid_delegation', planning.delegation_end, now, days)

    def test_the_end_that_is_shown_is_the_end_that_counts(self):
        end = planning.delegation_end(datetime(2026, 6, 1, 12, 30, 59, 5, tzinfo=timezone.utc), 1)
        self.assertEqual((end, planning.shown_moment(end)), ('2026-06-02T12:30:00Z', '2026-06-02 12:30 UTC'))
        self.assertIsNone(planning.delegation([named(until=end)], '2026-06-02T12:30:00Z'))
        self.assertTrue(planning.delegation([named(until=end)], '2026-06-02T12:29:59Z'))

    def test_a_naming_event_says_what_its_request_does(self):
        event = named(2)
        request = dict({name: event[name] for name in ('name', 'answers', 'until', 'run')}, slug='demo', ledger=1, session=APPROVAL['session'])
        self.assertTrue(planning.named_as_asked(event, request, 'demo'))
        for change in (dict(name='Alex'), dict(answers=['intakes']), dict(until=NOW), dict(run='run-2'), dict(ledger=0), dict(session='/t'), dict(slug='other')):
            self.assertFalse(planning.named_as_asked(event, dict(request, **change), 'demo'), change)
        for request in (None, {}):
            self.assertFalse(planning.named_as_asked(event, request, 'demo'))

    def test_a_naming_form_holds_for_one_state_of_the_ledger(self):
        request = dict(slug='demo', run='run-1', ledger=1, session='/s')
        planning.require_fresh_naming(request, dict(request))
        for change in (dict(ledger=2), dict(run='run-2'), dict(session='/t')):
            self.refused('delegation_stale', planning.require_fresh_naming, request, dict(request, **change))

    def test_a_damaged_event_is_refused(self):
        from factorylib.planning.model import check_delegation_event
        for event in (named(), ended(1)):
            self.assertEqual(check_delegation_event(event, 1), event)
        for event in (None, {}, named(2), dict(named(), answers=[]), dict(named(), answers=['items', 'intakes']), dict(named(), until='soon'),
                      dict(named(), name='owner'), dict(named(), approval={}), dict(named(), kind='other'), dict(ended(1), reason=''),
                      dict(named(), approval=dict(APPROVAL, delegate=dict(name=NAME, delegation=1)))):
            self.refused('invalid_delegations', check_delegation_event, event, 1)
        self.refused('invalid_reason', planning.end_delegation, 1, ' ')


class KindTest(Refusal):
    """What each request asks of a delegation. The aggregate that owns the request says it, and never whether it is met."""

    def test_answers_to_a_review(self):
        rounds = dict(kind='rounds', rounds=5)
        self.assertEqual(delegable_answer(rounds, False), (['review-rounds'], ''))
        self.assertEqual(delegable_answer(dict(rounds, rounds=6), False)[0], [])
        self.assertEqual([delegable_answer(dict(kind=kind), risk)[0] for kind in ('item', 'leftover') for risk in (False, True)],
                         [['items'], ['data-risk'], ['leftovers'], ['data-risk']])
        waiver = look_waiver(dict(next=dict(action='exhausted'), round='/r.md'))
        self.assertEqual(delegable_answer(waiver, False)[0], [])

    def test_an_answer_that_the_owner_gave_themselves_is_theirs_to_change(self):
        """O-L1."""
        by = dict(APPROVAL, delegate=dict(name=NAME, delegation=1))
        rounds, one, goes = (dict(owner_forms.QUESTIONS[kind]) for kind in ('rounds', 'item', 'leftover'))
        for request in (one, goes):
            before = dict(request, approval=APPROVAL, ruling='f' * 64)
            self.assertEqual(delegable_answer(request, False, [before])[0], [])
            self.assertIn('themselves', delegable_answer(request, False, [before])[1])
            for other in (dict(before, approval=by), dict(before, decision=1, approval=None), dict(before, kind='look')):
                self.assertTrue(delegable_answer(request, False, [other])[0])
        # Rounds add up: nothing of the owner's is replaced. The most in one answer stays.
        self.assertEqual(delegable_answer(dict(rounds, rounds=5), False, [dict(rounds, approval=APPROVAL)])[0], ['review-rounds'])
        self.assertEqual(delegable_answer(dict(rounds, rounds=6), False, [dict(rounds, approval=APPROVAL)])[0], [])
        self.assertTrue(delegable_answer(goes, False, [dict(one, item=goes['item'], approval=APPROVAL)])[0])
        # Nor does a decision that the factory took with a delegate's permission.
        mine, theirs = dict(one, approval=APPROVAL), planning.given_by(by)
        self.assertIn('T1', self.refused('owner_answer_required', require_not_the_owners, one, theirs, [mine]))
        require_not_the_owners(one, {}, [mine])
        require_not_the_owners(one, theirs, [dict(one, approval=by)])

    def grant(self, names, *, tickets=(), checks=(), sequence=1, **more):
        return planning.grant_event(owner_forms.grant(tickets, planning.permission_names(names), checks, **more), sequence, f'k{sequence}', APPROVAL)

    def kinds(self, events, names, *, checks=(), tickets=('DEM-T-001',), views=None, run='run-1'):
        view = dict(approval=events[0]['request'], permissions=events[0]['permissions'], checks=events[0]['checks']) if events else None
        return planning.delegable_grant(events, dict(
            tickets=list(tickets), permissions=names, checks=list(checks), views=views or [view, view], run=run))

    def test_permissions_of_a_ticket(self):
        everything = self.grant(['commit', 'push', 'merge'], checks=['CI/test'])
        self.assertEqual(self.kinds([], ['commit', 'next-ticket']), (['ticket-permissions'], ''))
        self.assertEqual(self.kinds([], ['decide'])[0], ['ticket-permissions', 'items'])
        self.assertEqual(self.kinds([], ['commit'], tickets=())[0], [])
        # Which checks a merge needs is the owner's: every one of theirs stays, and another may join.
        self.assertEqual(self.kinds([], ['merge'], checks=['CI/any'])[0], [])
        self.assertEqual(self.kinds([everything], ['merge'], checks=['CI/any'])[0], [])
        self.assertEqual(self.kinds([everything], ['merge'], checks=['CI/any', 'CI/test'])[0], ['ticket-permissions'])
        own = self.grant(['merge'], tickets=['DEM-T-001'], checks=['CI/slow'])
        self.assertEqual(self.kinds([own], ['merge'], checks=['CI/slow'], views=[None, None], run='run-2')[0], ['ticket-permissions'])
        self.assertEqual(self.kinds([own], ['merge'], checks=['CI/any'], views=[None, None], run='run-2')[0], [])
        self.assertEqual(self.kinds([own], ['merge'], checks=['CI/slow'], tickets=['DEM-T-001', 'DEM-T-002'], views=[None, None], run='run-2')[0], [])
        # In the run it holds for, the owner's own permission stays as they gave it. What a delegate gave can be asked again.
        self.assertIn('merge: the owner allowed this', self.kinds([own], ['merge', 'push'], checks=['CI/slow'], views=[None, None])[1])
        self.assertEqual(self.kinds([own], ['push'], views=[None, None])[0], ['ticket-permissions'])
        theirs = dict(self.grant(['push'], tickets=['DEM-T-001']), approval=dict(APPROVAL, delegate=dict(name=NAME, delegation=1)))
        self.assertEqual(self.kinds([theirs], ['push'], views=[None, None])[0], ['ticket-permissions'])

    def test_what_a_project_form_ended_for_one_ticket_was_taken_back(self):
        """A-M1, O-M1."""
        where = dict(repository=dict(repository='github.com/a/b', public=False))
        for name, more in (('push', {}), ('decide', {}), ('file-issues', where), ('merge', dict(checks=['CI/test']))):
            with self.subTest(name=name):
                own = self.grant([name], tickets=['DEM-T-001'], **more)
                narrow = self.grant(['commit'], sequence=2)
                views = [dict(approval='k2', permissions=['commit'], checks=[])] * 2
                found, why = self.kinds([own, narrow], [name], checks=more.get('checks', ()), views=views)
                self.assertEqual(found, [])
                self.assertIn(f'{name}: this was taken back', why)
                if name != 'merge':
                    self.assertTrue(self.kinds([own, narrow], [name], tickets=['DEM-T-002'], views=views)[0])
                    again = self.grant([name], tickets=['DEM-T-001'], sequence=3, **more)
                    self.assertTrue(self.kinds([own, narrow, again], [name], views=views, run='run-2')[0])

    def test_what_was_taken_back_only_the_owner_gives_again(self):
        first = self.grant(['commit', 'push'])

        def withdrawal(names, sequence=2, tickets=()):
            return planning.withdrawal_event(sequence, list(tickets), names, 'No', None, None)
        narrowed = self.grant(['commit'], sequence=2)
        carried = [dict(approval='k2', permissions=['commit'], checks=[])] * 2
        for events, views in (([first, withdrawal(['push'])], None), ([first, withdrawal(['push'], tickets=['DEM-T-001'])], None),
                              ([first, narrowed], carried)):
            found, why = self.kinds(events, ['push'], views=views)
            self.assertEqual(found, [])
            self.assertIn('push', why)
            self.assertEqual(self.kinds(events, ['commit'], views=views)[0], ['ticket-permissions'])
        again = self.grant(['commit', 'push'], sequence=3)
        self.assertEqual(self.kinds([first, withdrawal(['push']), again], ['push'], views=[dict(approval='k3', permissions=['commit', 'push'],
                                                                                              checks=[])] * 2)[0], ['ticket-permissions'])
        # The owner can also remove a name from the project's file by hand, in the commit or only on disk yet.
        whole, less = dict(approval='k1', permissions=['commit', 'push'], checks=[]), dict(approval='k1', permissions=['commit'], checks=[])
        for views in ([whole, less], [less, whole], [whole, None]):
            self.assertEqual(self.kinds([first], ['push'], views=views)[0], [])

    def test_intakes(self):
        rows = [dict(id='A', title='', text='a'), dict(id='B', title='', text='b')]
        event = planning.confirmation_event(dict(run='run-1', intakes=rows), 1, 'k', [APPROVAL])
        back = planning.unconfirmation_event(2, 'A', 'No')
        self.assertEqual(planning.delegable_confirmation([], ['A'])[0], ['intakes'])
        self.assertEqual(planning.delegable_confirmation([event, back], ['B'])[0], ['intakes'])
        self.assertEqual(planning.delegable_confirmation([event, back], ['B', 'A'])[0], [])
        self.assertEqual(planning.delegable_confirmation([event, back, dict(event, sequence=3)], ['A'])[0], ['intakes'])


class WordsTest(Refusal):
    """Every text about a recorded answer takes its words from that answer, and a public one holds no name."""
    maxDiff = None
    by = dict(APPROVAL, delegate=dict(name=NAME, delegation=1))

    def test_without_a_delegation_every_form_event_and_answer_is_as_before(self):
        import json
        kept, now = json.loads(owner_forms.KEPT.read_text()), owner_forms.as_kept()
        self.assertEqual(set(kept), set(now))
        for name, text in kept.items():
            with self.subTest(name=name):
                self.assertEqual(now[name], text)

    def test_a_permission_says_who_gave_it(self):
        event = planning.grant_event(owner_forms.grant(), 1, 'k', self.by)
        state = planning.permission_state([event])
        found = planning.permission_answer('commit', state, None, None, ticket='DEM-T-001', run='run-1')
        self.assertEqual((found['answer'], found['approval']), ('allowed', dict(delegate=dict(delegation=1))))
        self.assertTrue(found['reason'].startswith("The owner's delegate allowed it"))
        later = planning.permission_answer('commit', state, None, None, ticket='DEM-T-001', run='run-2')
        self.assertTrue(later['reason'].startswith("The owner's delegate allowed it"))
        self.assertNotIn('approval', later)
        self.assertNotIn('approval', planning.file_answer(dict(found, scope='ticket'), later, None, None, None))

    def test_an_intake_says_who_confirmed_it_and_a_brief_that_a_delegate_did(self):
        event = planning.confirmation_event(dict(run='run-1', intakes=owner_forms.BEFORE), 1, 'k', [self.by])
        found = planning.confirmation_answer([event], 'demo', 'DEM-R-001', owner_forms.BEFORE[0]['text'])
        self.assertTrue(found['reason'].startswith("The owner's delegate confirmed"))
        changed = planning.confirmation_answer([event], 'demo', 'DEM-R-001', 'Other')
        self.assertIn("the text that the owner's delegate confirmed", changed['reason'])
        seen = planning.changed_lines([event], owner_forms.INTAKES)
        own = planning.by_owner([event], owner_forms.INTAKES)
        self.assertFalse(own)
        for plain in (True, False):
            asks = planning.confirmation_asks(planning.form_text(owner_forms.INTAKES, seen, own=own), 'demo', 'a' * 64, plain=plain, limit=1900,
                                              changes=seen, own=own)
            self.assertNotIn('you confirmed', str(asks))
        pin = pinned_intake('DEM-R-001', 'b' * 64, by_delegate=True)
        self.assertEqual(brief_intake(dict(intake=pin)), pin)
        for damaged in (dict(pin, delegate=NAME), dict(pin, delegate=1.5), dict(pin, extra=True)):
            self.refused('invalid_brief', brief_intake, dict(intake=damaged))

    def test_the_decisions_of_a_pull_request_name_nobody(self):
        theirs = recorded([], 'Show zero?', 'docs/a.md', 'w', 1, approval=self.by)
        both = recorded(theirs, 'Show one?', 'docs/b.md', 'w', 1)
        self.assertEqual(decision_view(theirs, {'docs/a.md': 'd'})[0]['approval'], dict(delegate=dict(delegation=1)))
        self.assertNotIn(NAME, str(theirs))
        self.assertIn("The owner's delegate allows the factory", decisions_text(theirs))
        self.assertIn("The owner, or the owner's delegate, allows the factory", decisions_text(both))
        self.assertNotIn(NAME, decisions_text(both))

    def test_the_checker_reads_that_a_delegate_answered_and_never_their_name(self):
        """O-M2: what the checker writes can end in a public issue."""
        from factorylib.cli import _checked
        item = dict(item='T1', question=dict(title='Zero', why='Zero?'), answer='Yes', approval=self.by)
        text = _checked.answers_text([item, dict(item, adr='docs/a.md')])
        self.assertIn("Given by the owner's delegate.", text)
        self.assertNotIn(NAME, text)
        self.assertIn('approves no new account', text)
        self.assertIn("with the permission of the owner's delegate: `docs/a.md`", text)
        self.assertNotIn("The owner's answers", text)
        self.assertEqual(_checked.answers_title([dict(item, approval=APPROVAL)]), "The owner's answers")

    def test_what_was_taken_back_or_limited_says_nobodys_name(self):
        """O-L3: a withdrawal does not record who asked for it."""
        confirmed = planning.confirmation_event(dict(run='run-1', intakes=owner_forms.BEFORE), 1, 'k', [APPROVAL])
        found = planning.confirmation_answer([confirmed, planning.unconfirmation_event(2, 'DEM-R-001', 'No')], 'demo', 'DEM-R-001', 'x')
        self.assertEqual(found['reason'], 'The confirmation of the intake DEM-R-001 was withdrawn: No')
        limit = planning.permission_state([planning.withdrawal_event(1, ['DEM-T-001'], ['push'], 'No', None, None)])
        self.assertEqual(planning.permission_answer('push', limit, None, None, ticket='DEM-T-001', run='r')['reason'], 'This is a limit for DEM-T-001')

    def test_a_delivery_stays_with_the_project_it_was_started_in(self):
        self.assertEqual([planning.pinned_project(pinned, 'demo') for pinned in (None, 'demo')], ['demo', 'demo'])
        self.assertIn('demo', self.refused('project_changed', planning.pinned_project, 'demo', 'other'))


class FormTest(Refusal):
    offered = dict(name=NAME, delegation=1, kinds=['intakes'])

    def test_the_choice_comes_last_and_the_owners_stay_as_they_are(self):
        form = planning.confirmation_asks('Text', 'demo', 'a' * 64, plain=False, limit=99, changes={})[0]['html']
        more = planning.confirmation_asks('Text', 'demo', 'a' * 64, plain=False, limit=99, changes={}, offered=self.offered)[0]['html']
        self.assertEqual(planning.form_choices(more), [*planning.form_choices(form), "I am Robin, the owner's delegate: Confirm this scope"])
        self.assertIn('value="deny" checked>Not yet', more)
        self.assertLess(more.index('uses only the last one'), more.index('<fieldset>'))
        self.assertEqual(planning.with_delegate(form, None, field='f', label='l'), form)

    def test_a_page_on_claude_code_stays_within_its_limit(self):
        pages = planning.confirmation_asks('word ' * 900, 'demo', 'a' * 64, plain=True, limit=1900, changes={}, offered=self.offered)
        self.assertGreater(len(pages), 2)
        for page in pages:
            question = page['questions'][0]
            self.assertLessEqual(len(question['question']), 1900)
            self.assertEqual(len(question['options']), 3)
            self.assertIn('uses only the last one', question['question'])


if __name__ == '__main__':
    unittest.main()
