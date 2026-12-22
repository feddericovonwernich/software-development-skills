# Tests

The tests of the factory itself, in one package per factorylib domain (`tests/delivery/test_dispatch.py` tests `factorylib/delivery`'s `dispatch` command), plus `cli/` for entry points and the installer, `harness/` for the test harness, `sandbox/` for a factory's container image and `verify/` for `factory-verify`. Shared fixtures and helpers live in `support/`; test modules import from there, never from each other, and resolve repository paths from `support.ROOT`. Extension tests live beside their modules in `src/extensions/factory-trace/`.

## Running them

From the source root with Python 3.11+ and PyYAML, run the checks relevant to the changed files. `guards/run.py` checks the guard rules, then runs the Python tests in parallel, slowest first; pass words to run only tests whose id contains one (a file, class or test name):

```sh
python3 guards/run.py
python3 guards/run.py delivery.test_closure planning
bash -n src/bin/start-software-factory
bash -n src/bin/software-factory-langfuse
bash -n src/bin/software-factory-omp
bash -n src/bin/software-factory-claude
bash -n src/bin/software-factory-lane
bash -n src/sandbox/factory-start
(cd src/extensions/factory-trace && bun test)
```

CI (`.github/workflows/tests.yml`) runs the same checks on every pull request and every push to `main`, on Python 3.11 and 3.12.

`PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py'` still runs them serially, without the guards.

## Rules tests most often meet

`guards/` holds every deterministic rule: the runner, the rules (`guards/rules/tests/` for how tests are written, `guards/rules/code/` for factory code), their tests and [their history](../guards/HISTORY.md). A breach fails the run, names the rule and says how to comply.

- No real `src/bin/factory` processes. Call the CLI through `tests/support/factory_process.py`: `factory_process.run` behaves like `subprocess.run` but runs `src/bin/factory` (or an installed copy) inside the test process, several times faster, and `factory_process.routed(module)` sends a helper module's calls through it. Calls from other threads already use real processes. Where the process is the subject, declare it with `@process_policy.real_processes(reason)`, for `entry-point`, `concurrency`, `crash-injection` or `equivalence`.
- No installed `herdr`, `omp`, `docker`, `gh` or `curl`: put a stub first on `PATH` in a temporary directory, or declare `@process_policy.external_tools(name, reason=...)`.
- No state of the machine's own factory: give the program under test an `XDG_STATE_HOME` in a temporary directory. The runner sets it to a path that cannot exist.
- At most 200 CLI calls per test, or a declared `@process_policy.cli_budget(calls, reason=...)`.

Declarations go on the test method or its class (`from guards.rules.tests import process_policy`). `FACTORY_TESTS_SUBPROCESS=1 python3 guards/run.py` runs every call as a real process to cross-check both modes.

The installer test for native skill discovery uses OMP when available. The extension tests require its Bun dependencies; install them with `bun install --cwd src/extensions/factory-trace --frozen-lockfile --ignore-scripts` if needed.
