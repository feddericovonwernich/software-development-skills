"""Must a producer whose halted budget admitted a success work again? (ADR-049)

Dispatch admission, objective inspect and retry inspect ask one answer. GateRound says whether the review asks for a
change (corrections), TicketDelivery whether that makes this attempt's work necessary again (corrected, authored), and
RetryBudget whether its success admits one dispatch (review_resolution). Before ADR-049 nobody asked: a worker that proved
tests on its last reservation was refused the proof of their correction (retry_halted), while its objective waited for a
review that could not open. The losing inputs are attempts that only look like work: a proof of unchanged tests, a stale
capture, a file another worker wrote, and a budget whose reservations never ran.
"""
import sys
import unittest

from support.cli import FACTORY
from support.ticket import never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery.gate import corrections
from factorylib.delivery.retry import budget, check_resolution, review_resolution
from factorylib.delivery.ticket import (
    UNKNOWN, added, admit_recovery, authored, check_blockable, corrected, delivery_next, exhaustion_demonstrated,
    objective_decision,
)

TESTS = 'tests/test_counts.py'


def record(began='old', changed=None, captured=None, unread=False):
    return dict(began=lambda name: began, changed={} if changed is None else {TESTS: changed},
                captured={TESTS: set(captured)} if captured else {}, unread=unread)


def item(disposition, attempt, **fields):
    return dict(disposition=disposition, assignment=f'proof-{attempt}', attempt=attempt, objective_history=True, **fields)


def reserved(kind, attempt):
    details = dict(model='openai/upgrade') if kind == 'upgraded' else dict(reason='Another way', expected='A proof')
    return [item(kind, attempt, **details), item('prepared', attempt, dispatch=f'd{attempt}')]


def attempt(number, disposition='COMPLETE', **fields):
    return dict(assignment=f'proof-{number}', attempt=number, dispatch=f'd{number}', prerequisite='proof', gate='tests',
                scope='ticket', role='fixer', disposition=disposition, outcome_sha256=f'o{number}', **fields)


STALLS = [item('stalled', 1), item('stalled', 2)]
SPENT = [*STALLS, *reserved('strategy', 3), item('resolved', 3), *reserved('upgraded', 4),
         item('resolved', 4, actual_model='openai/upgrade')]
STALLED = [attempt(1, 'NO_PROGRESS'), attempt(2, 'NO_PROGRESS')]
ATTEMPTS = [*STALLED, attempt(3), attempt(4)]
LATEST = frozenset({('proof-4', 4, 'd4')})
PREPARED = item('prepared', 5, dispatch='d5', seat='tester', verified_progress=True,
                resolution=dict(assignment='proof-4', attempt=4, dispatch='d4'))


def replay(records):
    return dict(budget(records, lambda model: None), records=records)


def decide(records=SPENT, attempts=ATTEMPTS, *, earned=LATEST, reopened=True, retired=(), holds=(), renewable=True):
    return objective_decision(
        attempts, replay(records), holds=lambda: list(holds), current_children=never, current_partial=never,
        rejection=never, renewable=lambda: renewable, earned=lambda: earned, reopened=lambda: reopened,
        retired=lambda: frozenset((f'proof-{n}', n) for n in retired))


class ReworkFactsTest(unittest.TestCase):
    def test_a_recorded_correction_of_a_reviewed_path_is_new_work(self):
        proof, bound = record(began='v1'), {TESTS: 'v1'}

        def found(present, *later, paths=bound, latest=proof):
            return corrected(paths, latest, later, lambda name: present)

        writer = record(began='v1', changed='v2')
        self.assertTrue(found('v2', writer))
        self.assertTrue(found('v2', record(began='v1', captured=['v2'])))
        self.assertTrue(found('v2', record(began='v1', captured=['v1', 'v2'])), 'captured before and after the edit')
        self.assertTrue(found(None, dict(record(began='v1'), changed={TESTS: None})), 'a deletion is a correction')
        self.assertFalse(found('v1', writer), 'reverted')
        self.assertFalse(found('v3', writer), 'edited again, and nobody recorded it')
        self.assertFalse(found('v2'), 'no completed attempt left it')
        self.assertFalse(found(UNKNOWN, writer))
        self.assertFalse(found('v2', writer, paths={}), 'the change is not in what the review bound')

    def test_a_patch_is_compared_with_what_the_attempt_left(self):
        writer = record(began='v1', captured=['v2'])

        def found(latest, present='v2', later=writer):
            return corrected({TESTS: UNKNOWN}, latest, [later], lambda name: present)

        self.assertTrue(found(record(began='v1')))
        self.assertTrue(found(record(began='v1', captured=['v1'])))
        self.assertTrue(found(record(began='v0', changed='v1')))
        self.assertFalse(found(record(began='v2', captured=['v0'])), 'an old capture is not what the attempt left')
        self.assertFalse(found(record(began='v1', unread=True)))
        self.assertFalse(found(record(began=UNKNOWN)))

    def test_only_a_new_file_of_the_same_kind_joins_what_the_review_bound(self):
        beside = 'tests/test_more.py'
        reviewed = {TESTS: UNKNOWN}
        self.assertEqual(added(reviewed, [{TESTS, beside, 'tests/notes.md', 'counts.py'}, {'tests/test_other.py'}]), {beside})
        self.assertEqual(added({**reviewed, 'tests/test_first.py': UNKNOWN}, [{TESTS, beside}]), set(), 'not the same tests')
        self.assertEqual(added({}, [{beside}]), set())
        writer = dict(record(began=None), changed={beside: 'v1'})

        def found(began):
            latest = dict(record(), began=lambda name: began if name == beside else 'same')
            return corrected(reviewed, latest, [writer], lambda name: 'v1' if name == beside else 'same', [beside])

        self.assertTrue(found(None))
        self.assertFalse(found('v0'), 'the file was there: the patch only carries it')

    def test_only_the_worker_that_wrote_the_rejected_bytes_is_their_author(self):
        def wrote(latest, *others, reviewed='v1', present='v1'):
            return authored({TESTS: reviewed}, latest, others, lambda name: present)

        author = record(began='v0', changed='v1')
        for reviewed in ('v1', UNKNOWN):
            self.assertTrue(wrote(author, reviewed=reviewed))
            self.assertTrue(wrote(author, record(began='v1', captured=['v1']), reviewed=reviewed),
                            'a proof worker that attaches the tests it ran is no second author')
            self.assertTrue(wrote(author, record(began='v0', changed='v0.5'), reviewed=reviewed))
            self.assertFalse(wrote(record(began='v1'), reviewed=reviewed))
            self.assertFalse(wrote(record(began='v1', captured=['v1']), reviewed=reviewed))
            self.assertFalse(wrote(author, record(began='v0', changed='v1'), reviewed=reviewed),
                             'two workers at once: the checkout does not show which one wrote it')
            self.assertFalse(wrote(author, record(began='v0', unread=True), reviewed=reviewed),
                             'an interrupted writer can have left it')
            self.assertFalse(wrote(record(began=UNKNOWN, changed='v1'), reviewed=reviewed))
        self.assertTrue(wrote(record(began='v0', captured=['v1'])))
        self.assertTrue(wrote(record(began='v0', captured=['v1']), reviewed=UNKNOWN), 'the checkout still holds it')
        self.assertFalse(wrote(record(began='v0', captured=['draft']), reviewed=UNKNOWN), 'a draft it took back')
        self.assertFalse(wrote(record(began='v0', captured=['draft'])), 'it captured a draft that no review bound')

    def test_only_a_standing_request_for_changes_authorizes_the_correction(self):
        def asked(action, *rejections):
            return corrections(dict(action=action), [dict(sha256=str(n), verdict=verdict, disposition=disposition)
                                                     for n, (verdict, disposition) in enumerate(rejections)])

        self.assertEqual(asked('correct', ('REQUEST_CHANGES', 'artifact_defect')), ['0'])
        self.assertEqual(asked('correct', ('BLOCKED', 'artifact_defect'), ('REQUEST_CHANGES', 'disputed_scope')), ['0'])
        self.assertEqual(asked('triage', ('REQUEST_CHANGES', None), ('BLOCKED', None)), ['0'])
        self.assertEqual(asked('adjudicate', ('REQUEST_CHANGES', None)), [])
        for disposition in ('disputed_timing', 'disputed_scope', 'incomplete_binding', 'missing_publication', 'external_hold'):
            self.assertEqual(asked('other', ('REQUEST_CHANGES', disposition)), [])
        self.assertEqual(corrections(None, []), [])


class CompletedObjectiveTest(unittest.TestCase):
    def test_one_success_admits_one_dispatch(self):
        found = decide()
        self.assertEqual((found['actions'], found['resolvedProgress'], found['canBlock'], found['dispatches'],
                          found['resetAvailable']), (['repair'], True, False, True, False))
        self.assertTrue(review_resolution(replay(SPENT), LATEST))
        held = [*SPENT, PREPARED]
        self.assertIsNone(review_resolution(replay(held), LATEST))
        self.assertEqual(decide(held)['actions'], ['continue', 'hold'])
        # Its own success is the next one that can count, and a stall leaves none.
        again = replay([*held, item('resolved', 5)])
        self.assertIsNone(review_resolution(again, LATEST))
        self.assertTrue(review_resolution(again, {('proof-5', 5, 'd5')}))
        stalled = [*held, item('stalled', 5)]
        self.assertIsNone(review_resolution(replay(stalled), LATEST | {('proof-5', 5, 'd5')}))
        found = decide(stalled, [*ATTEMPTS, attempt(5, 'NO_PROGRESS')], earned=never)
        self.assertEqual((found['actions'], found['canBlock'], found['resetAction']), (['exhausted'], True, 'request_reset'))

    def test_a_success_from_before_the_halt_admits_nothing(self):
        early = [item('stalled', 1), item('resolved', 2), item('stalled', 3)]
        accepted = {('proof-2', 2, 'd2')}
        self.assertIsNone(review_resolution(replay(early), accepted))
        late = [item('stalled', 1), item('stalled', 3), item('resolved', 2)]
        self.assertIsNone(review_resolution(replay(late), accepted), 'dispatched before the halt, settled after it')

    def test_the_success_must_be_accepted_and_its_work_required_again(self):
        found = decide(earned=frozenset(), reopened=False)
        self.assertEqual((found['actions'], found['resetAvailable'], 'resetAction' in found), (['review'], False, False))

    def test_the_owner_can_renew_a_completed_objective_that_nothing_admits(self):
        found = decide(earned=frozenset())
        self.assertEqual((found['actions'], found['canBlock'], found['resetAvailable'], 'resetAction' in found),
                         (['review'], False, True, False))
        self.assertFalse(decide(earned=frozenset(), renewable=False)['resetAvailable'])
        lapsed = [*SPENT, PREPARED, item('stalled', 5)]
        self.assertFalse(decide(lapsed)['resetAvailable'])
        self.assertTrue(decide(lapsed, retired=[5])['resetAvailable'])

    def test_an_unlaunched_reservation_is_no_stall_and_no_excuse(self):
        def shown(records, attempts, *retired):
            return exhaustion_demonstrated(records, attempts, lambda: {(f'proof-{n}', n) for n in retired})

        unlaunched = [*STALLS, *reserved('strategy', 3), item('stalled', 3)]
        failed = [*unlaunched, *reserved('upgraded', 4), item('stalled', 4)]
        self.assertTrue(shown(failed, [*STALLED, attempt(4, 'NO_PROGRESS')], 3))
        self.assertFalse(shown(failed, [*STALLED, attempt(4, 'NO_PROGRESS')]), 'nobody verified that it never ran')
        self.assertFalse(shown(failed, STALLED, 3, 4), 'neither reservation was tried')
        self.assertFalse(shown(failed, [STALLED[1], attempt(4, 'NO_PROGRESS')], 1, 3), 'the halt needs its two real stalls')

    def test_a_preparation_lapses_with_the_work_it_was_prepared_for(self):
        held = replay([*SPENT, PREPARED])
        check_resolution(held, LATEST)
        refuses(self, 'dispatch_stale', check_resolution, held, frozenset())
        check_resolution(replay(SPENT), frozenset())

    def test_an_interrupted_preparation_resumes_on_its_own_route(self):
        state = replay([*SPENT, PREPARED])
        decision = decide(state['records'])
        latest = attempt(4, approved_tests='before')
        self.assertEqual(admit_recovery(latest, [latest], state, decision, dict(approved_tests='after'),
                                        restart_step=None, role='fixer'), {})
        nameless = {key: value for key, value in PREPARED.items() if key != 'resolution'}
        refuses(self, 'objective_held', admit_recovery, latest, [latest], replay([*SPENT, nameless]), decision, {},
                restart_step=None, role='fixer')

    def test_offered_work_is_the_next_action_and_holds_no_ticket(self):
        offered = dict(decide(), prerequisite='proof', gate='tests', scope='ticket', retry={})
        self.assertEqual(delivery_next([offered], [])['action'], 'repair')
        check_blockable([offered], [], lambda: [])


if __name__ == '__main__':
    unittest.main()
