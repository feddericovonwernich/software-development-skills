"""May a halted review lane dispatch its next review? (#187, ADR-041)

Preparation (admit_dispatch, from dispatch prepare) and the review status (lane_stop and the budget step, from
objective inspect) ask RetryBudget's review_resolution over the same ledger and the lane's accepted verdicts. Before
#187 neither asked. A lane whose strategy attempt resolved with an accepted verdict was refused its next required
review as another equivalent stalled launch (retry_halted), and the status sent it to the owner. The losing input:
two stalls, the strategy, its attempt resolved and accepted, then a new binding of the same decision. Only the attempt
the halted budget admitted resolves it, at the exact dispatch it was prepared for: an older accepted verdict recorded
as resolved after the stalls, or the same identity accepted on another round, is no progress.
"""
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure
from factorylib.delivery.gate import review_status
from factorylib.delivery.retry import admit_dispatch, budget, check_ledger_record, review_resolution


def item(disposition, assignment, attempt, **fields):
    return dict(disposition=disposition, assignment=assignment, attempt=attempt, objective_history=True, **fields)


def unexpected(prior=None):
    raise AssertionError('the configured model is not needed')


FIRST = dict(assignment='review-first', attempt=1, dispatch='round-07/a.md')
ACCEPTED = {('review-first', 1, 'round-07/a.md')}
# A's verdict accepted on an ordinary dispatch before the stalls, recorded as resolved after them.
STALE = [*[item('stalled', f'earlier-{n}', n) for n in (1, 2)], item('resolved', 'review-old', 1)]
STALLS = [item('stalled', 'earlier-1', 1), item('stalled', 'earlier-2', 2)]
STRATEGY = [item('strategy', 'review-first', 1, reason='Serialize the first reads', expected='A verdict'),
            item('prepared', 'review-first', 1, dispatch='round-07/a.md', seat='reviewerA', continuation=False)]
RESOLVED = [*STALLS, *STRATEGY, item('resolved', 'review-first', 1)]
LANE = dict(gate='code', scope='slice-01', role='contextual-a')


def progress(resolution=FIRST, **fields):
    return item('prepared', 'review-again', 1, dispatch='round-08/a.md', seat='reviewerA', continuation=True,
                verified_progress=True, resolution=resolution, **fields)


class ReviewResolutionTest(unittest.TestCase):
    def admit(self, records, assignment='review-again', attempt=1, dispatch='round-08/a.md', accepted=ACCEPTED,
              preparing=True, registered=None):
        state = budget(records, unexpected)
        return admit_dispatch('review', records, state, assignment, attempt, dispatch, preparing=preparing,
                              progress=False, seat='reviewerA', continuation=True,
                              resolution=review_resolution(state, accepted), registered=registered)

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_a_resolution_admits_the_lanes_next_review_once(self):
        state = budget(RESOLVED, unexpected)
        self.assertEqual((state['haltEquivalent'], state['strategiesUsed'], state['resolvedAttempt']), (True, 1, FIRST))
        self.assertEqual(review_resolution(state, ACCEPTED), FIRST)
        fields = self.admit(RESOLVED)
        self.assertEqual((fields['disposition'], fields['verified_progress'], fields['resolution'],
                          fields['continuation']), ('prepared', True, FIRST, True))
        # The prepared attempt holds the slot: its reservation is admitted, another preparation is not.
        # Like a reservation, it takes an identity no round registered.
        self.refused('assignment_reused', self.admit, RESOLVED, registered=lambda: True)
        self.assertEqual(self.admit(RESOLVED, registered=lambda: False)['resolution'], FIRST)
        prepared = [*RESOLVED, fields]
        self.assertIsNone(self.admit(prepared, preparing=False))
        self.refused('retry_held', self.admit, prepared, 'review-other', 2, 'round-08/other.md')
        # Its resolution keeps the round's counts and history: nothing was renewed.
        state = budget([*prepared, item('resolved', 'review-again', 1)], unexpected)
        self.assertEqual((state['roundStalls'], state['strategiesUsed'], state['haltEquivalent'], state['resolvedAttempt']),
                         (2, 1, True, dict(assignment='review-again', attempt=1, dispatch='round-08/a.md')))

    def test_without_an_accepted_resolution_the_lane_stays_halted(self):
        stalled = [*RESOLVED, progress(), item('stalled', 'review-again', 1)]
        unknown = [*RESOLVED, item('unknown', 'review-again', 1)]
        for name, records, accepted in (('a later stall', stalled, ACCEPTED), ('an unaccepted verdict', RESOLVED, set()),
                                        ("another lane's verdict", RESOLVED, {('fresh-b-2', 2, 'round-07/b.md')}),
                                        ('the identity accepted on another round', RESOLVED,
                                         {('review-first', 1, 'round-03/a.md')}),
                                        ('a verdict accepted before the halt', STALE, {('review-old', 1, 'round-03/a.md')}),
                                        ('an ambiguous attempt', unknown, ACCEPTED)):
            with self.subTest(name):
                self.assertIsNone(review_resolution(budget(records, unexpected), accepted))
                self.refused('retry_held' if records is unknown else 'retry_halted', self.admit, records,
                             'review-third', 3, accepted=accepted)
        # A lane that is not halted needs none.
        self.assertIsNone(review_resolution(budget([item('resolved', 'review-first', 1)], unexpected), ACCEPTED))
        # The owner's reset starts a round with no resolution.
        reset = item('reset', 'review-first', 1, round=2, capability='unreachable', lane=LANE)
        state = budget([*stalled, reset], unexpected)
        self.assertEqual((state['haltEquivalent'], state['resolvedAttempt']), (False, None))

    def test_replay_checks_the_resolution_a_preparation_names(self):
        budget([*RESOLVED, progress()], unexpected)
        for name, records in (('another attempt', [*RESOLVED, progress({**FIRST, 'attempt': 2})]),
                              ('another dispatch', [*RESOLVED, progress({**FIRST, 'dispatch': 'round-03/a.md'})]),
                              ('no dispatch', [*RESOLVED, progress(dict(assignment='review-first', attempt=1))]),
                              ('a boolean attempt', [*RESOLVED, progress({**FIRST, 'attempt': True})]),
                              ('none', [*STALE, progress(None)]),
                              ('no resolution', [*RESOLVED, {key: value for key, value in progress().items()
                                                             if key != 'resolution'}]),
                              ('after a stall', [*STALLS, *STRATEGY, item('stalled', 'review-first', 1), progress()])):
            with self.subTest(name):
                self.refused('retry_invalid', budget, records, unexpected)

    def test_a_malformed_seat_is_an_invalid_record(self):
        # The ledger refuses a seat that is not a name before replay asks whether it is a reviewer's.
        fields = {**progress(), 'sequence': 1, 'prerequisite': 'review', 'seat': ['reviewerA']}
        self.refused('retry_invalid', check_ledger_record, fields, 'review', 1)
        check_ledger_record({**fields, 'seat': 'reviewerA'}, 'review', 1)

    def test_an_objectives_progress_names_no_resolution(self):
        # An implementation objective's verified progress follows its accepted outcome (progress_from), not a review
        # resolution: its preparation replays without one, on its producer's seat.
        records = [*STALLS, item('prepared', 'fixer-3', 3, dispatch='round-05/fixer.md', seat='worker', continuation=False,
                                 verified_progress=True)]
        self.assertEqual(budget(records, unexpected)['pending']['assignment'], 'fixer-3')

    def test_inspection_and_admission_agree(self):
        # objective inspect's review status and dispatch prepare's admission, on the same ledgers and verdicts.
        stalled = [*RESOLVED, progress(), item('stalled', 'review-again', 1)]
        # Without the progress, a lane with its strategy spent is the owner's, and one with its strategy left retries.
        for name, records, accepted, stop in (('resolved', RESOLVED, ACCEPTED, None),
                                              ('unaccepted', RESOLVED, set(), 'exhausted'),
                                              ('stale', STALE, {('review-old', 1, 'round-03/a.md')}, 'retry'),
                                              ('stalled', stalled, ACCEPTED, 'exhausted')):
            with self.subTest(name):
                state = budget(records, unexpected)
                try:
                    self.admit(records, 'review-third', 3, accepted=accepted)
                    admitted = True
                except Failure:
                    admitted = False
                step = review_status(self.facts(state, accepted))['next']
                self.assertEqual(step['action'] == 'prepare', admitted)
                self.assertEqual(step['action'], stop or 'prepare')

    def facts(self, state, accepted):
        retry = {key: state[key] for key in ('round', 'roundStalls', 'haltEquivalent', 'exhausted', 'held', 'unknown',
                                             'actions')}
        retry.update(reservable=False, strategiesUsed=state['strategiesUsed'],
                     resolvedProgress=bool(review_resolution(state, accepted)))
        route = dict(round='round-08.md', action='prepare', canBlock=False, attempt=3, writer='context',
                     excludeWriters=[], reason='Verified the settled contextual session.')
        seats = {'fresh-b': dict(state='accepted', verdict='APPROVED', assignment='b-2', attempt=2)}
        return dict(record='layout.json', round='round-08.md', number=8, gate='code', scope='slice-01', mode='full',
                    binding='b' * 64, seats=seats, approval=dict(approved=False, failure=None),
                    preflight=dict(ready=True, findings=[]), prerequisite='review', retry=retry,
                    budgets={'contextual-a': dict(prerequisite='review', retry=retry),
                             'fresh-b': dict(prerequisite='review-b', retry=None)},
                    route=route, effects_unknown=False, onRoute=True)


if __name__ == '__main__':
    unittest.main()
