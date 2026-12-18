# factorylib map

Where things are in `src/bin/factorylib/`, the `factory` CLI's command modules, installed as `.software-factory/bin/factorylib/`. Use `./src/bin/factory --root CHECKOUT …` in source or `./.software-factory/bin/factory --root CHECKOUT …` after installation. Keep `src/bin/factory-run-layout` authoritative for pinned run paths.

- `commands.py` maps each `factory` command to its module. A public module in a domain package is a command named after it; `_`-prefixed modules are shared internals.
- Packages follow the [domain model](architecture.md): `planning/` (vault records), `delivery/<aggregate>/` (records and pure decisions of assignment, retry, gate and ticket) and `cli/` (one module per command, with `_` modules for the application code commands share).
- `runtime/` holds the adapters: Herdr, Git, telemetry, and the native-session harness port (`_harness.py`) with its OMP and Claude Code adapters (`_omp.py`, `_claude.py`, [ADR-027](../../../../decisions/ADR-027-native-sessions-run-behind-a-harness-port.md)).
- The top level holds only shared foundations: `core.py` (results, failures, `HOME`, `resource`), `_layout.py` and `_records.py`. Resolve code from `core.HOME`, not `__file__` depth, and shipped resources with `core.resource('skills/…')`, which finds them in an installation and in a checkout. The bash scripts use `$resources` and `$models`, the extension `resources` and `models`. Installed updaters require `factorylib/core.py` to stay at this path.

`factory runtime lane` and `factory runtime harnesses` (`cli/_lanes.py`) own seat routing from the model map, `resources/factory-models.json`; `retry` (`cli/retry.py`) also reads its `retryUpgradeModel` for escalations ([ADR-030](../../../../decisions/ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)).
