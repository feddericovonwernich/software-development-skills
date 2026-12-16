#!/usr/bin/env python3
"""Run the Python test suite in parallel, one test at a time per worker.

    python3 tests/run.py                 # everything, one worker per CPU
    python3 tests/run.py -j 8 closure    # tests whose id contains "closure"

Runs exactly the tests `python3 -m unittest discover -s tests -p 'test_*.py'`
finds. Tests start slowest first, using durations recorded by earlier runs in
tests/.durations.json (local, not committed). Exits 0 only if every test passed.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import multiprocessing
import os
from pathlib import Path
import sys
import time
import unittest

TESTS = Path(__file__).resolve().parent
# `python3 -m unittest` from the source root puts it on sys.path; the
# verification tests import the top-level `verification` package from there.
PATHS = [str(TESTS), str(TESTS.parent)]
DURATIONS = TESTS / '.durations.json'


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def discover():
    loader = unittest.TestLoader()
    tests = list(flatten(loader.discover(str(TESTS), pattern='test_*.py', top_level_dir=str(TESTS))))
    broken = [test for test in tests if isinstance(test, unittest.loader._FailedTest)]
    return [test.id() for test in tests], broken


class Collect(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.outcome = 'ok'
        self.details = []

    def _record(self, outcome, test, err):
        if self.outcome == 'ok' or outcome in ('error', 'fail'):
            self.outcome = outcome
        if err is not None:
            self.details.append(f'{test}\n{self._exc_info_to_string(err, test)}')

    def addError(self, test, err):
        self._record('error', test, err)

    def addFailure(self, test, err):
        self._record('fail', test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self._record('fail' if issubclass(err[0], test.failureException) else 'error', subtest, err)

    def addSkip(self, test, reason):
        self._record('skip', test, None)

    def addUnexpectedSuccess(self, test):
        self._record('fail', test, None)
        self.details.append(f'{test}\nUnexpected success')


def run_one(test_id):
    result = Collect()
    started = time.perf_counter()
    unittest.defaultTestLoader.loadTestsFromName(test_id).run(result)
    return test_id, result.outcome, time.perf_counter() - started, result.details


def worker_init():
    sys.dont_write_bytecode = True
    sys.path[:0] = PATHS
    # Silence stray test output; results travel back through the pool.
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-j', '--jobs', type=int, default=os.cpu_count() or 1)
    parser.add_argument('--slowest', type=int, default=5, metavar='N', help='report the N slowest tests')
    parser.add_argument('filters', nargs='*', help='run only tests whose id contains one of these')
    args = parser.parse_args()

    sys.dont_write_bytecode = True
    sys.path[:0] = PATHS
    tests, broken = discover()
    if broken:
        for test in broken:
            print(f'Could not load {test.id()}', file=sys.stderr)
        return 1
    if args.filters:
        tests = [t for t in tests if any(f in t for f in args.filters)]
    try:
        known = json.loads(DURATIONS.read_text())
    except (OSError, ValueError):
        known = {}
    # Unknown tests go first: they may be slow, and their duration is learned.
    tests.sort(key=lambda t: -known.get(t, float('inf')))

    started = time.perf_counter()
    counts = {'ok': 0, 'fail': 0, 'error': 0, 'skip': 0}
    failures, timings = [], {}
    context = multiprocessing.get_context('forkserver')
    with ProcessPoolExecutor(max_workers=args.jobs, mp_context=context, initializer=worker_init) as pool:
        futures = [pool.submit(run_one, t) for t in tests]
        try:
            for done, future in enumerate(as_completed(futures), 1):
                test_id, outcome, seconds, details = future.result()
                counts[outcome] += 1
                timings[test_id] = seconds
                failures.extend(details)
                mark = {'ok': '.', 'skip': 's', 'fail': 'F', 'error': 'E'}[outcome]
                print(mark, end='\n' if done % 80 == 0 else '', flush=True)
        except KeyboardInterrupt:
            pool.shutdown(cancel_futures=True)
            raise
    print()
    elapsed = time.perf_counter() - started

    DURATIONS.write_text(json.dumps({**known, **{t: round(s, 2) for t, s in timings.items()}},
                                    indent=0, sort_keys=True))
    for detail in failures:
        print('=' * 70, detail, sep='\n')
    if args.slowest and timings:
        print(f'Slowest {args.slowest}:')
        for test_id, seconds in sorted(timings.items(), key=lambda item: -item[1])[:args.slowest]:
            print(f'  {seconds:6.1f}s  {test_id}')
    total = sum(counts.values())
    summary = ', '.join(f'{n} {k}' for k, n in counts.items() if n)
    print(f'Ran {total} tests in {elapsed:.1f}s with {args.jobs} workers: {summary or "nothing"}')
    return 0 if total and not counts['fail'] and not counts['error'] else 1


if __name__ == '__main__':
    sys.exit(main())
