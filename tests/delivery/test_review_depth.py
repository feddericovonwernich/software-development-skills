"""A long tests-review history is read and checked once per round, so launch preflight stays inside its deadline (#180).

When a tests slice's reviewers reject round after round, each time followed by a fixer with changed tests, every
later review asks whether each earlier one was approved, and checking each of those asks the same of the reviews
before it. Checked once per path through that history, preflight doubled with every rejected review and passed the
launcher's 60-second deadline at round 16. Checked and read once per round in each check (ADR-037), the work grows
with the history, round 16 is prepared, inspected, reserved, decided and gated in seconds, and nothing verified
outlives the command that verified it.
"""
import cProfile
import json
import os
from pathlib import Path
import pstats
import time

import yaml

from support import factory_process
from support.closure import ClosureFixture
from support.handoff import digest
from support.rounds import default_prerequisite

DEADLINE = 60  # seconds: the launcher's deadline for dispatch inspect and reserve (worker-spawn.ts)
REJECTED = 7  # reviews that requested changes before round 16, the depth #180 reported
REVIEW = 'cli/review.py'


def checks(stats):
    """The history checks one command started, and the checks of earlier reviews they asked (by approval)."""
    started = asked = 0
    for (path, _, name), (_, _, _, _, callers) in stats.items():
        if not path.endswith(REVIEW) or name not in ('check_round', 'producers'):
            continue
        for (caller_path, _, caller), (calls, _, _, _) in callers.items():  # all calls, recursive ones too
            inside = caller_path.endswith(REVIEW)
            if name == 'check_round' and inside and caller == '<lambda>':
                asked += calls  # approval's decision
            elif not (inside and (name, caller) == ('producers', 'check_round')):
                started += calls
    return started, asked


def calls(stats, *names):
    return {name: sum(row[1] for (path, _, function), row in stats.items()
                      if function == name and path.endswith(('cli/review.py', 'cli/handoff.py')))
            for name in names}


class ReviewHistoryDepthTest(ClosureFixture):
    profiled = not factory_process.forced_subprocess()  # A separate process is not profiled here.

    def timed(self, *args, **kwargs):
        """The CLI's data and its profile, in a quarter of the launcher's deadline."""
        profile = cProfile.Profile()
        start = time.perf_counter()
        profile.enable()
        try:
            data = self.factory(*args, **kwargs)
        finally:
            profile.disable()
        self.assertLess(time.perf_counter() - start, DEADLINE / 4, args)
        return data, pstats.Stats(profile).stats

    def launch(self, *args, **kwargs):
        """A launch step, which checks each earlier review at most once in every check it starts."""
        data, stats = self.timed(*args, **kwargs)
        if self.profiled:
            started, asked = checks(stats)
            self.assertLessEqual(asked, started * (REJECTED + 2), args)
        return data, stats

    def rejected(self, number, *, pending=False):
        """Tests and their review, which requests changes unless it is left pending for a new review."""
        red = self.bind(f'slice-01-red-{number}', self.base, f'{self.base} setup passed; count missing ({number})\n')
        test = self.retain(f'slice-01-test-{number}.py', f'assert count([1]) == 1  # matrix {number}\n')
        red[0].update(artifact=[test], technical_artifact=test['path'])
        role = 'author' if number == 1 else 'fixer'
        # Each review requests changes; each fix brings a new fixer, changed tests and a fresh baseline.
        return red, self.review('tests', 'slice-01', inputs=red, number=number, role=role,
                                writer=f'tests-{role}-{number}', approve=not pending, verdict='REQUEST_CHANGES')

    def test_round_16_preflight_grows_with_the_history(self):
        self.review('architecture')
        self.review('tests', 'plan')
        work = []
        for number in range(1, REJECTED + 1):
            _, entry = self.rejected(number)
            if number in (3, 5, 7):
                _, stats = self.timed('review', 'check', entry['path'], '--binding', entry['binding'],
                                      status=1, violation='review_not_approved')
                work.append(calls(stats, 'check_round', '_round', 'retained_inputs'))
        if self.profiled:
            # Two more rejected reviews add the same checks and reads, however long the history already is.
            for name in work[0]:
                with self.subTest(name=name):
                    self.assertLessEqual(work[2][name] - work[1][name], work[1][name] - work[0][name], work)
        red, entry = self.rejected(REJECTED + 1, pending=True)
        path = Path(entry['path'])
        self.assertEqual(path.parent.name, 'round-16')
        evidence = self.root / 'verdict-evidence.json'
        evidence.write_text(json.dumps([red[1]]))
        body = self.root / 'verdict.md'
        body.write_text('The changed matrix covers AC1.\n')
        verdict = path.parents[1] / 'round-04/review/contextual-a/attempt-01/verdict.md'
        retained = verdict.read_bytes()
        for seat in ('contextual-a', 'fresh-b'):
            prepared, stats = self.launch('dispatch', 'prepare', path, seat, '--assignment', f'{seat}-1',
                                          '--attempt', '1', '--writer', f'worker-{seat}', '--body', body,
                                          '--prerequisite', default_prerequisite(path, seat))
            if self.profiled:
                self.assertGreater(checks(stats)[1], 0)  # The changed tests ask whether earlier reviews approved.
            dispatch = Path(prepared['dispatch'])
            self.launch('dispatch', 'inspect', dispatch)
            if seat == 'contextual-a':
                # Each command verifies every original again: an earlier verdict changed since is refused, and the
                # inspection before the change is no authority to reserve.
                verdict.write_bytes(retained + b'\n')
                self.timed('dispatch', 'inspect', dispatch, status=1, violation='outcome_digest')
                self.timed('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'],
                           status=1, violation='outcome_digest')
                verdict.write_bytes(retained)
            self.launch('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
            self.launch('artifact', 'verdict', dispatch, '--verdict', 'APPROVED', '--body', body, '--evidence', evidence)
            self.launch('handoff', 'accept', path, f'{seat}-1', '1', '--digest', digest(Path(prepared['outcome'])),
                       '--writer', f'worker-{seat}')
        self.launch('gate', 'check', path, '--binding', entry['binding'])

    def test_a_malformed_earlier_history_is_refused_as_before(self):
        """Malformed history is read and verified as it always was. Another spelling of a round already read is
        read again, and refused; a field no check can be keyed by is refused, never raised as an unhashable key."""
        self.review('architecture')
        self.review('tests', 'plan')
        entries = [self.rejected(number, pending=number == 3)[1] for number in range(1, 4)]
        rejected, path = entries[1], Path(entries[2]['path'])
        body = self.root / 'verdict.md'
        body.write_text('The changed matrix covers AC1.\n')
        prepared = self.factory('dispatch', 'prepare', path, 'contextual-a', '--assignment', 'contextual-a-1',
                                '--attempt', '1', '--writer', 'worker-contextual-a', '--body', body)
        brief = self.delivery / 'ticket-run.md'
        linked = brief.read_text()
        _, front, text = linked.split('---\n', 2)
        fields = yaml.safe_load(front)
        fields['rounds'].insert(1, os.path.relpath(fields['rounds'][0], self.root))  # the CLI runs in self.root
        brief.write_text(f'---\n{yaml.safe_dump(fields, sort_keys=False)}---\n{text}')
        self.factory('review', 'check', rejected['path'], '--binding', rejected['binding'],
                     status=1, violation='invalid_brief')
        brief.write_text(linked)
        earlier = path.parents[1] / 'round-03/round.md'
        _, front, text = earlier.read_text().split('---\n', 2)
        fields = yaml.safe_load(front)
        for item in fields['assignments']:
            if item['role'] == 'fixer':
                item['assignment'] = []
        earlier.write_text(f'---\n{yaml.safe_dump(fields, sort_keys=False)}---\n{text}')
        self.factory('dispatch', 'inspect', prepared['dispatch'], status=1, violation='invalid_component')
