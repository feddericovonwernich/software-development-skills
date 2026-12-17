# ADR-007: Native code gets workflow vocabulary from its owners

## Status

Accepted

## Date

2026-12-16

## Context

The factory-trace extension hard-codes 64 pieces of workflow vocabulary that `thin-native-clients` counts:
- review lanes and writer roles, and how a review mode maps to a lane;
- verdicts and dispositions;
- record file names: launch claims, hosts, receipts, settlements, outcomes and verdicts;
- the process components.

Python had no single owner for most of these either. `cli/dispatch.py`, the layout helper, `cli/handoff.py`, `cli/binding.py` and `cli/artifact.py` each list lanes or verdicts. When a name changes in one place the others keep the old one, the same drift that #71 and #63 came from.

The native code uses these names in two kinds of places:
- **Hot paths that do not call the CLI:** the write guard, the continuity watcher and retirement.
- **Launches that already ask the CLI:** `dispatch inspect`.

## Options

- **Ask the CLI every time.** One source, but it adds a process spawn to hot paths that run on every tool call. Some of them run while the CLI is the thing being guarded.
- **A hand-written TypeScript constants module, exempt from the rule.** Cheap, but it is a second copy of the Python names with nothing keeping the two equal.
- **Generate the extension's vocabulary from the Python owners, and check it.**
  - Each word gets one owner in its aggregate. `factory vocabulary` prints them, and the extension ships the output as `vocabulary.json`.
  - A guard fails when the committed file differs from the CLI's answer.
  - Where the CLI is already asked (`dispatch inspect`), it also returns the derived value, such as the model seat. Native code no longer computes it from the gate.

## Decision

The third option.
- The owners are:
  - `delivery.assignment` for lanes, roles, components, dispositions and record names;
  - `delivery.gate` for verdicts.
- Python callers use the owners' constants.
- `vocabulary.ts` is the only native module that reads the generated file.
- `thin-native-clients` keeps counting literals in every other module, and turns strict when its baseline is empty.

## Consequences

- Positive: one source for each name. A rename in Python fails the guard until `vocabulary.json` is regenerated.
- Negative: one more generated file to commit. The guard names the command that regenerates it.
