# ADR-002: The kernel stays at the top of factorylib

## Status

Accepted

## Date

2026-12-16

## Context

The design put the shared kernel (`core.py`, `_layout.py`, `_records.py`) in a `kernel/` package. Installed factories update themselves with the installer they already have. `snapshot()` in that installer refuses a source that lacks `.software-factory/bin/factorylib/core.py`. So if `core.py` moved, every existing installation would refuse every later update.

## Options

- **Move the kernel to `kernel/` and publish a bridge release** that relaxes the check, as #78 did for the `src/` layout.
  - Pros: a uniform tree.
  - Cons: every installation must update twice, in order. The verifier needs a second bridge hop. All of this buys a cosmetic gain.
- **Move the kernel and leave a `core.py` shim** that re-exports `kernel.core`.
  - Pros: updates keep working.
  - Cons: two modules named core. The shim exists only to satisfy an old check, and new code would import either one.
- **Keep the kernel modules at the top of factorylib.**
  - Pros: no compatibility work. The boundary rules already treat the top level as the kernel.
  - Cons: the kernel has no folder of its own. Only `layout`'s FOUNDATIONS list says which top-level modules are kernel.

## Decision

Keep the kernel at the top of factorylib: `core.py`, `_layout.py` and `_records.py`, with `commands.py` beside them as the CLI registry. The rank order in `guards/rules/code/boundaries.py` treats the top level as the kernel, and `factorylib-foundations` keeps anything else from landing there.

## Consequences

- Positive: installations keep updating directly.
- Negative: the tree is slightly less uniform than the design drew it.
- Follow-up: if a future release relaxes the installer's required-file check, a later bridge could move the kernel. That would need a new ADR.
