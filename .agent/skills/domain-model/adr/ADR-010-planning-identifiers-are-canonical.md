# ADR-010: Planning identifiers are canonical

## Status

Accepted

## Date

2026-12-17

## Context

Extracting the Planning decisions into `planning/model.py` showed four places where two surfaces read the same planning input differently.

- **Intake IDs.** `intake_violations` (asked by `intake validate` and by ticket readiness through the source intake) accepted `KEY-R-0*[1-9]\d*`, so `DEM-R-1` was a valid intake. Allocation's inventory, `filename_id` and `source_intake_id` require `\d{3,}`. They do not recognize `DEM-R-1`, so an intake that validates cannot be found by its filename or counted when the next number is allocated.
- **Non-ASCII digits.** Python's `\d` and `int()` accept any Unicode digit. The ticket ID check required `int(number) > 0`, so `DEM-T-٠٠١` passed readiness. The epic parent check required `isascii()` and refused the same number. The replay owner filtered with `strip('0')`, which ignores the script.
- **Reading the governing policies.** Allocation reads `TICKETS-CONSTITUTION.md` and `REQUIREMENTS-CONSTITUTION.md` and catches `OSError` and `UnicodeError`. Bootstrap reads those two and `OBSIDIAN-USAGE.md` but catches only `OSError`, so a policy that is not UTF-8 escaped bootstrap as a crash instead of a refusal.
- **Symlinks in docs validation.** `docs validate` checks every directory from a link target up to `/`, except the checkout root. For an implementation reference it checks everything up to `/`, except the checkout root's parent, so the reference's own root was counted.

## Options

- **Keep each surface's reading and document the differences.**
  - Pros: no behaviour change; no stored note is newly refused.
  - Cons: an ID one command accepts is invisible to another. The vault then holds notes that validate but are never inventoried, and the next allocation can reissue their number.
- **Accept the most lenient form everywhere (unpadded, any digit script, a symlinked root).**
  - Pros: nothing that passes today starts failing.
  - Cons: the vault's constitutions require padded positive numbers, and filenames, counters and links are built from the padded form. Inventory and lookups would have to normalize every ID, and `DEM-R-1` and `DEM-R-001` would become two spellings of one intake. Accepting any script makes IDs that look alike compare unequal.
- **One canonical form, one reader and one symlink rule, asked by every surface.**
  - Pros: an ID that validates is the ID that inventory, filenames and source intakes find. The answer has one owner, so it cannot drift again.
  - Cons: notes whose IDs are unpadded or use non-ASCII digits are now refused by intake validation and ticket readiness. They were already invisible to allocation, so they had to be renumbered anyway.

## Decision

One canonical form, owned by Planning.

- **IDs.** `planning_id(key, code)` in `planning/model.py` is the one pattern: `KEY-TYPE-NNN`, where the number is ASCII `[0-9]`, at least three digits and not all zeros. `TICKET_ID`, `intake_violations`, `filename_id`, `source_intake_id`, `IssuedIds`, the inventory readers and `require_unnumbered_intake` all use it. `ticket_type(identifier)` returns the type of a canonical ID. The ticket ID's `int() > 0` check, the epic parent's `isascii()` and `strip('0')` checks and the replay owner's `strip('0')` filter are gone, because the pattern already decides them. Inventory still flags a filename that looks like an ID but is not canonical (`\d+`) as malformed.
- **Policies.** `read_policies(folder, names, code)` in `planning/records.py` reads the governing policy files, catches `OSError` and `UnicodeError`, and fails with `code` and the message `Cannot read governing policies: …`. Allocation reads the two constitutions with `allocation_failed`. Bootstrap reads them and `OBSIDIAN-USAGE.md` with `bootstrap_invalid`. Bootstrap keeps the third file because it admits a vault for new projects: the project-workspace-bootstrap skill holds the scaffold to all three policies, and `OBSIDIAN-USAGE.md` governs the links its notes will carry. Allocation runs inside a project that bootstrap already admitted, and only the two constitutions' content decides numbering.
- **Docs symlinks.** `symlinked_below(path, root)` in `cli/docs.py` asks whether the path or a directory between it and its root is a symlink. The root itself and what lies above it are not checked: where a root sits is the environment's choice, and only links inside it can redirect a target. Document discovery and link targets use the checkout root. Implementation references use their own root, the named root or the checkout. It stays in `cli/` because it observes the file system; `strictly_inside` from Planning decides what is below.

## Consequences

- Positive: an intake or ticket ID that validates is found by inventory, by its filename and as a source intake, and every surface refuses the same malformed IDs. `tests/decisions/test_planning_identifier_decision.py` feeds `DEM-R-1`, `DEM-R-01`, `DEM-R-000` and Arabic-Indic digits to every surface and requires one answer. It also pins the policy reader and the symlink rule. `tests/planning/test_bootstrap.py` checks that a non-UTF-8 or missing `OBSIDIAN-USAGE.md` is a `bootstrap_invalid` refusal.
- Negative: a vault note with an unpadded intake ID now fails `intake validate` until it is renumbered. Bootstrap's message for a missing policy changes from `Required ticket-system policies are unavailable` to the shared one. Allocation refuses a zero-numbered filename as malformed (`Invalid filename ID`) rather than as an invalid issued ID; both are `allocation_failed`.
- Neutral: through the CLI, every root `docs validate` checks is canonical (`factory` resolves `--root`, and named roots must equal their resolved path), so dropping the root from the implementation-reference check changes no answer today. The helper makes the rule explicit for both.
