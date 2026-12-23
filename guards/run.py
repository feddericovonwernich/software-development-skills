#!/usr/bin/env python3
"""Check the guard rules, then run every test in parallel, one test at a time per worker.

    python3 guards/run.py                 # everything, one worker per CPU
    python3 guards/run.py -j 8 closure    # tests whose id contains "closure"

Suites: tests/ (the factory's functionality) and guards/tests/ (the guards).
The first runs exactly what `python3 -m unittest discover -s tests -p 'test_*.py'`
finds. Before any test starts, the static rules in guards/rules/ check the test
and factory sources. While a test runs, the runtime rules in
guards/rules/tests/process_policy.py check the processes it starts. Every rule
and why it exists is recorded in guards/HISTORY.md. Tests start slowest first,
using durations recorded by earlier runs in guards/.durations.json (local, not
committed). Exits 0 only if every rule held and every test passed.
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

KIT = Path(__file__).resolve().parent
ROOT = KIT.parent
SUITES = (ROOT / 'tests', KIT / 'tests')
DURATIONS = KIT / '.durations.json'


def import_paths(suites):
    # Tests import `guards` from the source root and `verification` from src/. The runner itself imports
    # tests/support/factory_process.py.
    return list(dict.fromkeys([*(str(suite) for suite in suites), str(ROOT / 'tests'), str(ROOT / 'src'), str(ROOT)]))


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def discover(suites):
    tests = []
    for suite in suites:
        loader = unittest.TestLoader()
        tests += flatten(loader.discover(str(suite), pattern='test_*.py', top_level_dir=str(suite)))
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


_counts = {}


def _account():
    """Count what each test starts: real factory processes, real external tools and CLI calls."""
    import subprocess

    from support import factory_process
    from guards.rules.tests import process_policy

    start = subprocess.Popen.__init__

    def popen(self, args, *rest, **options):
        argv = list(args) if isinstance(args, (list, tuple)) else [args]
        environment = options.get('env') if options.get('env') is not None else os.environ
        kind = process_policy.classify(argv, environment.get('PATH'))
        if kind == ('factory',):
            _counts['factory'] = _counts.get('factory', 0) + 1
        elif kind:
            _counts.setdefault('tools', {})[kind[1]] = kind[2]
        start(self, args, *rest, **options)

    execute = factory_process._execute

    def counted(*args, **options):
        _counts['cli'] = _counts.get('cli', 0) + 1
        return execute(*args, **options)

    subprocess.Popen.__init__ = popen
    factory_process._execute = counted


def run_one(test_id):
    from support import factory_process
    from guards.rules.tests import process_policy

    result = Collect()
    _counts.clear()
    started = time.perf_counter()
    suite = unittest.defaultTestLoader.loadTestsFromName(test_id)
    test = next(flatten(suite), None)  # before running: a suite drops its tests once run
    suite.run(result)
    seconds = time.perf_counter() - started
    broken = process_policy.violations(_counts, process_policy.policy_of(test) if test else {},
                                       real_cli=factory_process.forced_subprocess())
    if broken:
        result.outcome = 'error' if result.outcome == 'error' else 'fail'
        result.details.append(f'{test_id}\nGuard rules broken while running (guards/rules/tests/process_policy.py): this test\n'
                              + '\n'.join(f'  - {item}' for item in broken))
    return test_id, result.outcome, seconds, result.details


def worker_init(paths):
    sys.dont_write_bytecode = True
    sys.path[:0] = paths
    from guards.rules.tests import process_policy

    # Silence stray test output; results travel back through the pool.
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)
    os.environ['XDG_STATE_HOME'] = os.environ['CLAUDE_CONFIG_DIR'] = process_policy.NO_STATE
    _account()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-j', '--jobs', type=int, default=os.cpu_count() or 1)
    parser.add_argument('--slowest', type=int, default=5, metavar='N', help='report the N slowest tests')
    parser.add_argument('filters', nargs='*', help='run only tests whose id contains one of these')
    # The tooling's own tests run it on a fixture suite.
    parser.add_argument('--suite', type=Path, action='append', help=argparse.SUPPRESS)
    args = parser.parse_args()

    sys.dont_write_bytecode = True
    suites = tuple(path.resolve() for path in args.suite) if args.suite else SUITES
    paths = import_paths(suites)
    sys.path[:0] = paths

    from guards import rules
    problems = rules.check(rules.Context(suites=suites))
    if problems:
        print('Guard rules broken (guards/rules/; why each exists: guards/HISTORY.md):')
        for problem in problems:
            print(f'  - {problem}')
        return 1

    tests, broken = discover(suites)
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
    with ProcessPoolExecutor(max_workers=args.jobs, mp_context=context, initializer=worker_init,
                             initargs=(paths,)) as pool:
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

    if suites == SUITES:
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
