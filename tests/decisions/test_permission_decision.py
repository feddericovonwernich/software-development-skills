"""May the factory take this action without asking its owner? (ADR-045)

Planning's `permission_answer` decides it from the ledger's events and the two copies of the project's record.
The commands, the schedule, publication and delegated decisions ask it and add only facts of their own.
What a merge without the owner may contain is test_publication_decision's.
"""
import json
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import planning
from factorylib.core import Failure

RUN, TICKET = 'run-1', 'DEM-T-001'
ALL = list(planning.PERMISSIONS)


def grant(names, *, tickets=(), checks=None, key='a', run=RUN):
    checks = checks if checks is not None else ['CI/test'] if 'merge' in names else []
    return dict(kind='grant', permissions=planning.permission_names(names), tickets=list(tickets), run=run, checks=checks,
                request=key)


def request(names, *, tickets=(), checks=()):
    return dict(tickets=list(tickets), run=RUN, permissions=names, checks=list(checks), intakes={}, before='', record=None)


def withdrawal(names, *, tickets=()):
    return dict(kind='withdrawal', permissions=planning.permission_names(names), tickets=list(tickets))


def view(names, *, approval='a', checks=('CI/test',)):
    return dict(approval=approval, permissions=list(names), checks=list(checks))


def verdict(action, *events, committed=None, current=None, ticket=TICKET, run=RUN):
    carried = view(ALL)
    return planning.permission_answer(action, planning.permission_state(events), committed or carried, current or carried,
                                      ticket=ticket, run=run)


class PermissionDecisionTest(unittest.TestCase):
    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_nothing_is_allowed_until_the_owner_grants_it(self):
        for action in ALL:
            found = planning.permission_answer(action, planning.permission_state([]), None, None, ticket=TICKET, run=RUN)
            self.assertEqual(found['answer'], 'ask')
            self.assertIn('permission request', found['next'])
            self.assertEqual(verdict(action, grant(ALL))['answer'], 'allowed')

    def test_what_stays_the_owners_can_be_neither_granted_nor_allowed(self):
        for action in planning.OWNER_ONLY:
            self.assertEqual(verdict(action, grant(ALL))['answer'], 'owner')
            self.refused('owner_only', planning.permission_names, [action])
        self.refused('unknown_permission', verdict, 'deploy', grant(ALL))
        self.refused('unknown_permission', planning.permission_names, ['deploy'])
        for names in ([], ['push', 'push']):
            self.refused('invalid_permissions', planning.permission_names, names)

    def test_both_copies_of_the_record_must_carry_the_ledgers_approval_and_name_it(self):
        events = [grant(ALL)]
        for changed in (view([name for name in ALL if name != 'push']), view(ALL, approval='older')):
            self.assertEqual(verdict('push', *events, committed=changed)['answer'], 'ask')
            self.assertEqual(verdict('push', *events, current=changed)['answer'], 'ask')
        self.assertEqual(verdict('decide', *events, current=view(['decide']))['answer'], 'allowed')
        # A name added to the record by hand counts for nothing.
        self.assertEqual(verdict('merge', grant(['push']))['answer'], 'ask')
        # A checkout with an older record is told to take the current one.
        found = verdict('push', grant(ALL), current=view(ALL, approval='older'))
        self.assertIn('permission record', found['next'])
        never = verdict('decide', grant(['push']), current=view(['push'], approval='older'))
        self.assertIn('for this ticket', never['next'], 'a current record would not allow it either')
        whole = verdict('decide', grant(['push']), ticket=None)
        self.assertNotIn('for this ticket', whole['next'])

    def test_a_record_without_its_ledger_must_be_confirmed(self):
        found = planning.permission_answer('push', planning.permission_state([]), view(ALL), view(ALL))
        self.assertEqual(found['answer'], 'ask')
        declined = planning.permission_state([dict(kind='declined')])
        for state, committed, current, standing in (
                (planning.permission_state([]), view(ALL), None, 'unconfirmed'), (planning.permission_state([]), None, view(ALL), 'unconfirmed'),
                (planning.permission_state([]), None, None, 'unrecorded'), (declined, None, None, 'declined')):
            self.assertEqual(planning.record_standing(state, committed, current)[0], standing)
        self.assertFalse(planning.permission_state([dict(kind='declined'), grant(['push'])])['declined'])

    def test_a_ticket_grant_holds_for_its_ticket_in_its_run(self):
        events = [grant(['push'], tickets=[TICKET])]
        self.assertEqual(verdict('push', *events)['scope'], 'ticket')
        self.assertEqual(verdict('push', *events, ticket='DEM-T-002')['answer'], 'ask')
        self.assertEqual(verdict('push', *events, run='run-2')['answer'], 'ask')
        self.assertIn('another factory run', verdict('push', *events, run='run-2')['reason'])
        self.assertNotIn('another factory run', verdict('push', *events, ticket='DEM-T-002')['reason'])
        self.assertEqual(verdict('push', *events, run=None)['answer'], 'ask')

    def test_a_ticket_limit_holds_against_the_project_until_a_ticket_grant_lifts_it(self):
        limited = [grant(ALL), withdrawal(['push', 'merge'], tickets=[TICKET])]
        self.assertEqual(verdict('push', *limited)['answer'], 'ask')
        self.assertEqual(verdict('push', *limited, ticket='DEM-T-002')['answer'], 'allowed')
        again = [*limited, grant(ALL, key='b')]
        carried = view(ALL, approval='b')
        self.assertEqual(verdict('push', *again, committed=carried, current=carried)['answer'], 'ask')
        lifted = [*limited, grant(['push'], tickets=[TICKET])]
        self.assertEqual(verdict('push', *lifted)['answer'], 'allowed')
        self.assertEqual(verdict('merge', *lifted)['answer'], 'ask')
        taken = [grant(['push', 'commit'], tickets=[TICKET]), withdrawal(['push'], tickets=[TICKET])]
        self.assertEqual([verdict(name, *taken)['answer'] for name in ('push', 'commit')], ['ask', 'allowed'])
        # What the project alone would answer: the ticket's own grant left out, and nothing else.
        state = planning.permission_state([*taken, grant(['decide'], tickets=[TICKET])])
        self.assertEqual(planning.without_ticket_grant(state, 'DEM-T-002', 'commit'), state)
        kept = planning.without_ticket_grant(state, TICKET, 'commit')['tickets'][TICKET]
        self.assertEqual((list(kept['grants']), kept['limits']), (['decide'], ['push']))

    def test_a_project_event_ends_earlier_ticket_grants_of_the_names_it_takes_away(self):
        events = [grant(['push', 'commit'], tickets=[TICKET]), withdrawal(['push'])]
        self.assertEqual(verdict('push', *events)['answer'], 'ask')
        self.assertEqual(verdict('commit', *events)['answer'], 'allowed')
        self.assertEqual(verdict('push', *events, grant(['push'], tickets=[TICKET]))['answer'], 'allowed')
        whole = [grant(ALL), withdrawal(['push'])]
        self.assertEqual([verdict(name, *whole)['answer'] for name in ('push', 'commit')], ['ask', 'allowed'])
        # A project grant replaces the set, and ends the ticket grants outside it.
        events = [grant(['push', 'commit'], tickets=[TICKET]), grant(['commit', 'decide'])]
        self.assertEqual(verdict('push', *events)['answer'], 'ask')
        self.assertEqual(verdict('commit', *events)['scope'], 'ticket')

    def test_a_merge_needs_the_checks_of_both_grants(self):
        events = [grant(['merge'], tickets=[TICKET], checks=['CI/build']), grant(['merge'], checks=['CI/test'])]
        self.assertEqual(verdict('merge', *events)['checks'], ['CI/build', 'CI/test'])
        self.assertEqual(verdict('merge', *events, ticket='DEM-T-002')['checks'], ['CI/test'])
        self.assertEqual(verdict('merge', *events[:1])['checks'], ['CI/build'])
        self.assertEqual(verdict('merge', *events, run='run-2')['checks'], ['CI/test'])

    def test_merge_cannot_be_granted_without_a_check(self):
        self.refused('merge_without_checks', planning.merge_checks, ['merge'], [])
        for names, checks in ((['merge'], ['test']), (['merge'], ['CI/test', 'CI/test']), (['merge'], ['CI/te\nst']), (['push'], ['CI/test'])):
            self.refused('invalid_check', planning.merge_checks, names, checks)
        self.assertEqual(planning.merge_checks(['push'], []), [])
        self.assertEqual(planning.merge_checks(['merge'], ['CI/CD/test']), ['CI/CD/test'])

    def test_a_branch_may_carry_a_published_record_or_one_with_only_names_removed(self):
        published = [None, view(ALL)]
        for changed, carried in ((view(ALL), True), (view(['push']), True), (view(ALL, approval='b'), False),
                                 (view(ALL, checks=()), False), (None, False)):
            self.assertEqual(planning.narrowed_record(changed, published), carried)
        self.assertFalse(planning.narrowed_record(view(ALL), [view(['push'])]))
        # A rewritten record keeps what the owner removed by hand from the one in force, and only from that one.
        state, fewer = planning.permission_state([grant(['commit', 'push'])]), view(['commit'])
        for written, names in ((None, ['commit', 'push']), (dict(fewer, approval='older'), ['commit', 'push']), (fewer, ['commit'])):
            self.assertEqual(planning.kept_permissions(state, written), names)

    def test_a_damaged_ledger_puts_no_permission_in_force(self):
        whole = planning.grant_event(request(['commit', 'merge'], checks=['CI/test']), 1, 'k', 'yes')
        ticket = planning.grant_event(request(['push'], tickets=[TICKET]), 1, 'k', 'yes')
        taken = planning.withdrawal_event(1, [], ['push'], ' No longer ', '', None)
        self.assertEqual(taken['reason'], 'No longer')
        declined = dict(schema=1, sequence=1, kind='declined')
        for event in (whole, ticket, taken, declined):
            self.assertEqual(planning.parse_permission_event(json.dumps(event), 1), event)
        for damaged in (
                dict(whole, schema=2), dict(whole, sequence=2), dict(declined, sequence=2), dict(whole, kind='other'), None, {},
                dict(whole, permissions=['merge', 'commit']), dict(taken, permissions=['deploy']), dict(ticket, tickets=TICKET),
                dict(ticket, tickets=['']), dict(ticket, tickets=[5]), dict(whole, checks=[]),
                dict(whole, checks=['CI/test', 'CI/build']), dict(whole, request=''), dict(whole, approval=None), dict(ticket, run=None)):
            with self.subTest(damaged=damaged):
                self.refused('invalid_permissions', planning.parse_permission_event, json.dumps(damaged), 1)
        self.refused('invalid_reason', planning.withdrawal_event, 1, [], ['push'], ' ', '', None)
        self.assertEqual(planning.permission_state([whole, taken])['sequence'], 2)
        self.assertIs(planning.applied_grant([taken, whole], 'k'), whole)
        self.assertIsNone(planning.applied_grant([taken, whole], 'other'))

    def test_a_form_is_answered_only_while_what_it_showed_holds(self):
        planning.require_fresh_request(dict(sequence=1, record='r'), dict(sequence=1, record='r'))
        self.refused('permission_stale', planning.require_fresh_request, dict(sequence=1, record='r'), dict(sequence=2, record='r'))

    def test_a_record_reads_back_as_it_was_written_and_nothing_else_is_one(self):
        written = planning.permissions_record(['push', 'merge'], ['CI/test'], 'a')
        self.assertEqual(planning.permissions_view(written), view(['push', 'merge']))
        self.assertIn('- `push`: push its own branches.', written)
        self.assertIn('needs these checks green:\n\n- `CI/test`\n', written)
        self.assertNotIn('Nothing', written)
        empty = planning.permissions_record([], [], 'a')
        self.assertIn('- Nothing: the factory asks each time.', empty)
        self.assertNotIn('checks green', empty)
        fields = dict(entity='standing-permissions', version=1, approval='a', permissions=['push'], checks=[])
        note = lambda value: f'---\n{json.dumps(value)}\n---\n'
        self.assertEqual(planning.permissions_view(note(fields)), view(['push'], checks=()))
        for changed in (dict(entity='ticket'), dict(version=2), dict(approval=None), dict(permissions=['deploy']), dict(checks='CI'),
                        dict(checks=[5]), dict(extra=1)):
            self.assertIsNone(planning.permissions_view(note({**fields, **changed})), changed)
        for text in (None, 'No frontmatter\n'):
            self.assertIsNone(planning.permissions_view(text))

    def test_the_record_is_written_only_over_what_the_factory_left(self):
        write = planning.record_write
        facts = dict(tracked=True, held=False)
        self.assertEqual(write('new', 'new', set(), **facts), 'present')
        self.assertEqual(write('old', 'new', {'old'}, **facts), 'write')
        self.assertEqual(write(None, 'new', set(), tracked=False, held=False), 'write')
        self.assertEqual(write(None, 'new', {None}, **facts), 'write')
        self.refused('record_edited', write, 'edited', 'new', {'old'}, tracked=False, held=False)
        self.refused('record_edited', write, None, 'new', {'old'}, **facts)
        # A reverted commit leaves the older text again: that is an edit, not an interrupted write.
        self.refused('record_edited', write, 'old', 'new', {'old'}, tracked=True, held=True)

    def test_the_form_states_the_result_it_would_leave(self):
        state = planning.permission_state([grant(['push']), withdrawal(['push', 'commit'], tickets=[TICKET]),
                                           grant(['decide'], tickets=['DEM-T-002'])])
        (heading, lines), = planning.form_facts(state, grant(['push'], tickets=[TICKET]))
        self.assertIn(TICKET, heading)
        self.assertTrue(lines[0].startswith('Without asking: push'))
        self.assertIn('Limits you had set on this ticket that end: push', lines)
        self.assertIn('Limits you had set on this ticket that stay: commit', lines)
        asked = ', '.join(name for name in ALL if name != 'push')
        self.assertIn(f'It keeps asking you for: {asked}', lines)
        everything = str(planning.form_facts(state, dict(grant(ALL), repository=dict(repository='github.com/o/r', public=False))))
        self.assertNotIn('keeps asking', everything)
        self.assertIn('The issues go to github.com/o/r, which is private now', everything)
        # What the project's record really allows counts, not only what the ledger says.
        project = planning.permission_state([grant(['push', 'commit'])])
        for written, expected in ((view(['push', 'commit'], checks=()), {'push', 'commit', 'decide'}),
                                  (view(['push'], checks=()), {'push', 'decide'}), (None, {'decide'})):
            (_, lines), = planning.form_facts(project, dict(grant(['decide'], tickets=[TICKET]), views=(written, written)))
            granted = {name for name in ALL if any(line.startswith(f'Without asking: {name} ') for line in lines)}
            self.assertEqual(granted, expected)
        # An earlier grant to start the ticket shows only while the intake is the one it named.
        started = planning.permission_state([grant(['next-ticket'], tickets=[TICKET])])
        for launch, shown in (([TICKET], True), ([], False)):
            (_, lines), = planning.form_facts(started, dict(grant(['commit'], tickets=[TICKET]), launch=launch))
            self.assertEqual(any(line.startswith('Without asking: next-ticket ') for line in lines), shown)
        named = dict(grant(['next-ticket'], tickets=[TICKET]), intakes={TICKET: dict(id='DEM-R-001', title='Login')})
        (_, lines), = planning.form_facts(planning.permission_state([]), named)
        self.assertTrue(lines[0].startswith('Without asking: next-ticket '))
        self.assertIn('It starts from the intake DEM-R-001 (Login), once you have confirmed its text', lines)
        whole = planning.form_facts(state, grant(['merge']))
        self.assertIn('which nobody else reviews', ' '.join(whole[0][1]))
        self.assertIn('A merge needs these checks green: CI/test', whole[0][1])
        self.assertIn('Any other check must be green too', ' '.join(whole[0][1]))
        self.assertEqual(whole[1][1], ['DEM-T-002 (decide)'])
