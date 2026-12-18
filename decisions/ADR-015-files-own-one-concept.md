# ADR-015: Files own one concept, under 500 lines

## Status

Accepted

## Date

2026-12-17

## Context

The domain-model migration (#82, #107–#118) gave each decision one owner, but placed all of an aggregate's decisions in a single `model.py`. In issue #119, fifteen files were over 500 lines:
- the ticket, assignment and gate models had 1,991, 1,452 and 1,382 lines;
- `tests/delivery/test_closure.py` had 1,871 lines, with 85 tests in one class.

Across 258 Python and TypeScript files the median was 126 lines and the 90th percentile 374.

The model only helps if the next change finds the existing owner of a rule. Agents read files whole and search instead of reading. In a 2,000-line module they miss the owner and write a second copy, which is the drift behind #71 and #63. During #107–#115, every merge conflict came from several branches appending to the same model file.

## Options

- **Leave sizes to review.**
  - Pros: no rule to maintain, and no arbitrary number.
  - Cons: the oversized files were made under review, by agents following the model. Nothing deterministic stops the next one, and this repository's practice is to encode what review keeps missing ([deterministic-guards](../.agent/skills/deterministic-guards/SKILL.md)).
- **A function count or a complexity metric instead of lines.**
  - Pros: closer to what makes a file hard to own.
  - Cons: harder to explain and to game-proof. Function count rewards merging functions. Lines are what an agent pays for in context, and they track the problem here: the long files are exactly the ones that mix concepts.
- **A hard 500-line limit with a shrinking baseline. Models become packages of concept modules.**
  - Pros: no new file can grow past the limit. Existing files shrink one split at a time, as the boundary baselines did (ADR-001). A `model/` package keeps the aggregate's public API, so callers do not change.
  - Cons: the number is a proxy. A cohesive file could legitimately need more, and the rule cannot tell a good split from a bad one.

## Decision

The `file-size` rule (`guards/rules/code/size.py`) refuses any Python, TypeScript or `src/bin` script in `src/`, `tests/` or `guards/` over **500 lines**. That is about four times the median, and well above the 90th percentile.
- Files over the limit when the rule was added are listed in its baseline at their size then.
- An entry may only shrink. The rule asks for the entry to be lowered after a split, and deleted once the file is under the limit.
- New files never enter the baseline.

An aggregate's model may be a `model/` package of modules named for its concepts. Its `__init__.py` re-exports the model API, so `delivery.<aggregate>` and its callers are unchanged. The boundary rules treat the package as part of the aggregate:
- `package()` maps it to the aggregate;
- `aggregate-privacy` makes its modules, including its `__init__`, internal;
- `pure-models` holds every module in it.

A split is by concept, never by line count (`part1`) or into `utils`. Review judges that; the domain-model skill teaches it.

## Consequences

- Positive:
  - A rule's owner is a module named for its concept.
  - Agents load less context.
  - Parallel work touches different files.
- Negative:
  - A file that grows past the limit must be split before the change can land, even under time pressure.
  - Very small concept modules are possible. Review decides whether two of them are one concept.
