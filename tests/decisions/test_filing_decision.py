"""Which issue may be filed now, by whose word, and which items does it end? (ADR-052)

TicketDelivery owns the texts and what an issue holds, Planning the permission. These are the rules without a CLI."""
from pathlib import Path
import sys

from support.cli import FACTORY
from support.looks import issue
from support.refusing import Refusing

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib import planning
from factorylib.delivery.ticket import (
    delivery_marker, filing_digest, fixed_binding, held_items, leftover_end, leftover_goes, leftovers, look_pin, owner_answers, plan_filing, require_answered,
    require_by_hand, require_end, require_other_ticket, require_read, search_since, unfinished, was_sent,
)

WHERE = dict(repository='github.com/acme/app', public=False)
MERGED = dict(reviewed='r1', commit='m1', changed=False)
OPENED = dict(ticket='DEM-T-001', run='run-1')
PIN = dict(rule=1, since='2026-12-25T00:30:00Z')
URL = 'https://github.com/acme/app/issues/7'


def entry(identity='T1', state='LATER', **changes):
    item = dict(dict(id=identity, state=state, title=f'Problem {identity}', why='It counts one.', places='a.py:1', fix='Count zero.',
                     data_risk=False, untestable=False, serious=False, **{'from': []}), **changes)
    return dict(gate='tests', scope='ticket', round='x', order=0, ruling='l1', item=item, carried=False, look='look')


def answered(goes, identity='T1', **bound):
    return dict(dict(kind='leftover', ruling='l1', item=identity, goes=goes), **bound)


class FilingDecisionTest(Refusing):
    def plan(self, entries, answers=(), issues=None, *, where=WHERE, merge=MERGED, events=()):
        found = leftovers(entries, list(events), list(answers))
        return plan_filing(dict(issues=issues or [issue(row['item']['id']) for row in entries]), found, where, merge, ['/work/app'], '/home/me',
                           delivery_marker(OPENED, PIN))

    def basis(self, *args, **kwargs):
        row, = self.plan(*args, **kwargs)
        return row['waits']['code'] if row['waits'] else row['basis']

    def test_the_permission_covers_only_what_the_owner_need_not_decide_about(self):
        self.assertEqual(self.basis([entry()]), 'permission')
        for mark in (dict(state='UNPROVEN'), dict(serious=True), dict(data_risk=True)):
            self.assertEqual(self.basis([entry(**mark)]), 'owner_answer_required')
            self.assertEqual(self.basis([entry(**mark)], [answered('issue', **WHERE)]), 'owner')

    def test_the_owners_word_holds_for_the_repository_and_the_merge_they_saw(self):
        """A-M10, O-S6, O-M9."""
        public, changed = dict(WHERE, public=True), dict(reviewed='r1', commit='m2', changed=True)
        serious, said = [entry(serious=True)], [answered('issue', **WHERE)]
        self.assertEqual(self.basis(serious, said, where=public), 'owner_answer_required')
        self.assertEqual(self.basis(serious, said, where=dict(WHERE, repository='github.com/acme/other')), 'owner_answer_required')
        # What was merged is not what was closed: every item needs a word about that merge.
        self.assertEqual(self.basis([entry()], merge=changed), 'owner_answer_required')
        self.assertEqual(self.basis([entry()], [answered('issue', **WHERE, merged='m1')], merge=changed), 'owner_answer_required')
        self.assertEqual(self.basis([entry()], [answered('issue', **WHERE, merged='m2')], merge=changed), 'owner')

    def test_a_text_that_may_be_private_waits_for_the_owners_own_issue(self):
        """O-M8, A-M6."""
        secret = issue('T1', what='Call it with ghp_' + 'a1B2' * 9)
        self.assertEqual(self.basis([entry()], issues=[secret]), 'credential_outgoing')
        self.assertEqual(leftovers([entry()], [], [answered(URL)])[0]['end'], dict(kind='issue', at=URL))
        self.assertEqual(leftover_goes(entry(), URL)['goes'], URL)
        # O-L5: the owner keeps their items where they want, also in another tracker.
        self.assertEqual(leftovers([entry(serious=True)], [], [answered('https://tracker.example/T-3')])[0]['end']['kind'], 'kept')
        self.refused('answer_not_due', leftover_goes, entry(), 'https://tracker.example/T-3')
        self.refused('answer_not_due', leftover_goes, entry(), 'my own list')  # A real problem still has no other place.

    def test_the_owner_can_say_that_the_merge_fixed_it(self):
        """O-M1: only when it brought something the last look did not see, and in their words."""
        changed = dict(reviewed='r1', commit='m2', changed=True, differences=['a.py differs'])
        self.assertEqual(fixed_binding(changed), dict(merged='m2', differences=['a.py differs']))
        self.refused('answer_not_due', fixed_binding, MERGED)
        said = leftover_goes(entry(), 'fixed: it counts zero')['goes']
        found, = leftovers([entry()], [], [answered(said, merged='m2')])
        self.assertEqual(found['end'], dict(kind='fixed', at='fixed: it counts zero (m2)'))
        for goes in ('fixed', 'fixed: '):
            self.refused('invalid_answer', leftover_goes, entry(), goes)

    def test_only_the_answers_that_an_item_accepts_are_offered(self):
        """O-M1."""
        plain, serious = entry()['item'], entry(serious=True)['item']
        self.assertEqual(owner_answers(plain, changed=True), 'issue|fix|URL|"fixed: HOW"')
        self.assertEqual(owner_answers(serious), 'issue|fix|PLACE|URL')
        self.assertEqual(owner_answers(serious, issue=False, repository=False), 'fix|PLACE')

    def test_the_ticket_that_ends_an_item_is_still_to_be_done(self):
        """A-M6."""
        require_other_ticket('DEM-T-009', 'Draft', 'DEM-T-001')
        for wrong in (('DEM-T-001', 'Ready'), ('DEM-T-009', 'Done'), ('DEM-T-009', 'Cancelled')):
            self.refused('leftover_ticket', require_other_ticket, *wrong, 'DEM-T-001')

    def test_the_text_is_for_somebody_who_does_not_know_the_ticket(self):
        said = issue('T1', 'T2', what='See /work/app/a.py and @someone in /home/me/notes')
        row, = self.plan([entry(), entry('T2', 'GAP', why='No test gives it nothing.')], issues=[said], merge=dict(reviewed='r1', commit=None, changed=False))
        for expected in ('See a.py', '## Steps', '## Done when', 'A missing test', 'No test gives it nothing.', 'not merged yet'):
            self.assertIn(expected, row['body'])
        for private in ('/work', '/home', '@someone', OPENED['run'], OPENED['ticket']):
            self.assertNotIn(private, row['body'])
        files, = self.plan([entry()], merge=dict(MERGED, reviewed=None))
        self.assertNotIn('The review saw this', files['body'])
        merged, = self.plan([entry()])
        self.assertIn('The review saw this in `r1`. The change was merged with `m1`, which can hold more', merged['body'])

    def test_an_issue_ends_the_items_whose_marker_and_text_it_holds(self):
        """A-M6, O-M5, A2-M3."""
        row, = self.plan([entry(), entry('T2')], issues=[issue('T1', 'T2')])
        self.assertEqual(held_items(row['sections'], row['body'].replace('\n', '\r\n')), ['T1', 'T2'])
        marker = delivery_marker(OPENED, PIN)
        self.assertEqual(held_items(row['sections'], row['body'].replace(marker('T2'), '')), ['T1'])
        self.assertEqual(held_items(row['sections'], row['body'].replace('Problem T1', 'Another')), ['T2'])

    def test_a_ticket_that_started_over_has_other_markers(self):
        """O-M4. A delivery without the pin keeps the ones it has."""
        again = dict(OPENED, run='run-2')
        self.assertNotEqual(delivery_marker(OPENED, PIN)('T1'), delivery_marker(again, PIN)('T1'))
        self.assertEqual(delivery_marker(OPENED, None)('T1'), delivery_marker(again, None)('T1'))

    def test_what_has_an_end_or_will_be_fixed_is_not_filed_again(self):
        both = [entry(), entry('T2')]
        shared = [issue('T1', 'T2')]
        row, = self.plan(both, issues=shared, events=[leftover_end(both[0], 'issue', URL, 1)])
        self.assertEqual(row['items'], ['T2'])
        row, = self.plan(both, [answered('fix')], issues=shared)
        self.assertEqual(row['items'], ['T2'])

    def test_the_rest_of_a_group_says_what_is_already_settled(self):
        """R2-M2: its title and prose were written for all of it."""
        changed = dict(reviewed='r1', commit='m2', changed=True)
        both, said = [entry(), entry('T2')], [answered('fixed: it counts zero', merged='m2'), answered('issue', 'T2', **WHERE, merged='m2')]
        row, = self.plan(both, said, issues=[issue('T1', 'T2')], merge=changed)
        self.assertEqual((row['items'], row['basis']), (['T2'], 'owner'))
        self.assertTrue(row['body'].startswith('Not part of this issue, already settled: Problem T1.\n'))
        row, = self.plan(both, issues=[issue('T1', 'T2')])
        self.assertNotIn('Not part of this issue', row['body'])

    def test_an_answer_after_the_end_is_refused(self):
        """R2-M1."""
        filed, = leftovers([entry()], [leftover_end(entry(), 'issue', URL, 1)], [])
        for goes in ('fix', 'issue', URL):
            self.assertIn(URL, self.refused('leftover_ended', leftover_goes, filed, goes))

    def test_a_request_without_an_answer_is_known(self):
        """A-M5."""
        sent = leftover_end(entry(), 'request', 'github.com/acme/app', 1)
        found, = leftovers([entry()], [sent], [])
        self.assertTrue(was_sent(found, [sent]))
        self.assertFalse(was_sent(found, [sent, leftover_end(entry(), 'unfiled', 'HTTP 422', 2)]))
        self.assertIsNone(found['end'])

    def test_the_digest_covers_the_texts_the_repository_and_the_merge(self):
        """O-M6."""
        plan = self.plan([entry()])
        digest = filing_digest(plan, WHERE, MERGED)
        require_read(digest, digest)
        for other in (filing_digest(plan, dict(WHERE, public=True), MERGED), filing_digest(plan, WHERE, dict(MERGED, commit='m2')),
                      filing_digest(self.plan([entry(why='Another')]), WHERE, MERGED), None):
            self.refused('filing_unread', require_read, other, digest)

    def test_a_serious_problem_waits_for_the_owner_before_the_ticket_closes(self):
        """N2, A2-M1."""
        serious = [entry(serious=True)]
        self.refused('invalid_closure', require_answered, leftovers(serious, [], []))
        self.refused('invalid_closure', require_answered, leftovers(serious, [], [answered('fix')]))
        for goes in ('issue', URL, 'my own list'):
            require_answered(leftovers(serious, [], [answered(goes)]))
        require_answered(leftovers([entry(state='UNPROVEN'), entry('T2', data_risk=True)], [], []))
        # After it, "fix it now" is a corrective ticket.
        fix, = leftovers(serious, [], [answered('fix')])
        self.assertEqual(unfinished([fix]), [fix])
        require_end(fix, 'ticket')
        done, = leftovers(serious, [leftover_end(fix, 'ticket', 'DEM-T-009', 1)], [answered('fix')])
        require_answered([done])
        self.assertEqual(unfinished([done]), [])
        require_by_hand(fix, 'ticket', True, 'next')
        for kind, closed in (('issue', True), ('owner', True), ('ticket', False)):
            self.refused('leftover_filed', require_by_hand, fix, kind, closed, 'next')
        self.refused('owner_answer_required', require_end, leftovers(serious, [], [])[0], 'ticket')

    def test_the_pin_says_from_when_an_issue_can_be_its_own(self):
        self.assertEqual(search_since(PIN), '2026-12-24T23:30:00Z')
        self.assertIsNone(look_pin({}))
        self.refused('invalid_brief', look_pin, dict(last_look=dict(rule=2, since='x')))


class FilePermissionDecisionTest(Refusing):
    def answer(self, where, *, project=None, ticket=None):
        def event(seen, tickets):
            return dict(kind='grant', permissions=['file-issues'], tickets=tickets, run='run-1', checks=[], request='a', repository=seen)
        state = planning.permission_state([event(seen, tickets) for seen, tickets in ((project, []), (ticket, ['T'])) if seen])
        view = dict(approval='a', permissions=['file-issues'], checks=[])
        grant = state['tickets'].get('T', dict(grants={}))['grants'].get('file-issues') or {}
        found, alone = (planning.permission_answer('file-issues', one, view, view, ticket='T', run='run-1')
                        for one in (state, planning.without_ticket_grant(state, 'T', 'file-issues')))
        return planning.file_answer(found, alone, grant.get('repository'), state['project'].get('repository'), where)['answer']

    def test_a_grant_holds_for_the_repository_the_owner_saw_while_it_is_no_more_public(self):
        """A-M10, O-S6."""
        public, other = dict(WHERE, public=True), dict(WHERE, repository='github.com/acme/other')
        for kind in ('project', 'ticket'):
            self.assertEqual([self.answer(where, **{kind: WHERE}) for where in (WHERE, public, other, None)], ['allowed', 'ask', 'ask', 'ask'])
            self.assertEqual([self.answer(where, **{kind: public}) for where in (WHERE, public)], ['allowed'] * 2)
        self.assertEqual(self.answer(WHERE, project=WHERE, ticket=other), 'allowed')  # Either grant is enough.
        self.assertEqual(self.answer(other, project=WHERE, ticket=other), 'allowed')
        self.refused('no_issue_repository', planning.issue_repository, ['file-issues'], None)
