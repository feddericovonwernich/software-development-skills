"""A long tests-review history checks each earlier round once, so launch preflight stays far inside its deadline (#180).

When a tests slice's reviewers reject round after round, each time followed by a fixer with changed tests, every
later review asks whether each earlier one was approved, and checking each of those asks the same of the reviews
before it. Checked once per path through that history, preflight doubled with every rejected review and passed the
launcher's 60-second deadline at round 16. Checked once per round (ADR-037), round 16 is prepared, inspected,
reserved, decided and gated in seconds, and nothing verified outlives the command that verified it.
"""
import cProfile
import json
from pathlib import Path
import pstats
import time

from support import factory_process
from support.closure import ClosureFixture
from support.handoff import digest
from support.rounds import default_prerequisite

DEADLINE = 60  # seconds: the launcher's deadline for dispatch inspect and reserve (worker-spawn.ts)
REJECTED = 7  # reviews that requested changes before round 16, the depth #180 reported


class ReviewHistoryDepthTest(ClosureFixture):
    def timed(self, *args, **kwargs):
        """The CLI's data and how many review rounds it checked, in a quarter of the launcher's deadline."""
        profile = cProfile.Profile()
        start = time.perf_counter()
        profile.enable()
        try:
            data = self.factory(*args, **kwargs)
        finally:
            profile.disable()
        self.assertLess(time.perf_counter() - start, DEADLINE / 4, args)
        checks = sum(row[1] for (path, _, name), row in pstats.Stats(profile).stats.items()
                     if name == 'check_round' and path.endswith('cli/review.py'))
        if not factory_process.forced_subprocess():  # A separate process is not profiled here.
            # A command runs a few separate checks of the history, contextual A's reservation the most (four),
            # and each check verifies an earlier review once. Before ADR-037 one inspection made 2**(REJECTED+1).
            self.assertLessEqual(checks, 4 * (REJECTED + 2), args)
        return data

    def test_round_16_preflight_checks_each_earlier_review_once(self):
        self.review('architecture')
        self.review('tests', 'plan')
        for number in range(1, REJECTED + 2):
            red = self.bind(f'slice-01-red-{number}', self.base, f'{self.base} setup passed; count missing ({number})\n')
            test = self.retain(f'slice-01-test-{number}.py', f'assert count([1]) == 1  # matrix {number}\n')
            red[0].update(artifact=[test], technical_artifact=test['path'])
            role = 'author' if number == 1 else 'fixer'
            # Each review requests changes; each fix brings a new fixer, changed tests and a fresh baseline.
            entry = self.review('tests', 'slice-01', inputs=red, number=number, role=role,
                                writer=f'tests-{role}-{number}', approve=number <= REJECTED, verdict='REQUEST_CHANGES')
        path = Path(entry['path'])
        self.assertEqual(path.parent.name, 'round-16')
        evidence = self.root / 'verdict-evidence.json'
        evidence.write_text(json.dumps([red[1]]))
        body = self.root / 'verdict.md'
        body.write_text('The changed matrix covers AC1.\n')
        fixed = path.parents[1] / 'round-03/fixer/attempt-01/outcome.md'
        retained = fixed.read_bytes()
        for seat in ('contextual-a', 'fresh-b'):
            prepared = self.timed('dispatch', 'prepare', path, seat, '--assignment', f'{seat}-1', '--attempt', '1',
                                  '--writer', f'worker-{seat}', '--body', body,
                                  '--prerequisite', default_prerequisite(path, seat))
            dispatch = Path(prepared['dispatch'])
            self.timed('dispatch', 'inspect', dispatch)
            # The next command verifies every original again: an earlier one changed since is refused.
            fixed.write_bytes(retained + b'\n')
            self.timed('dispatch', 'inspect', dispatch, status=1, violation='digest_mismatch')
            fixed.write_bytes(retained)
            self.timed('dispatch', 'reserve', dispatch, '--digest', prepared['sha256'])
            self.timed('artifact', 'verdict', dispatch, '--verdict', 'APPROVED', '--body', body, '--evidence', evidence)
            self.timed('handoff', 'accept', path, f'{seat}-1', '1', '--digest', digest(Path(prepared['outcome'])),
                       '--writer', f'worker-{seat}')
        self.timed('gate', 'check', path, '--binding', entry['binding'])
