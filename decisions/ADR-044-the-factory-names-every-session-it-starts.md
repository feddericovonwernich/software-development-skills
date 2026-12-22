# ADR-044: The factory names every session it starts

## Status

Accepted

## Date

2026-12-22

## Context

Every session the factory starts has a name. It is both the session's Herdr agent name and its writer identity in the records: the review series continues a contextual Reviewer A by its name, independence compares writers by name, and a ticket owner proves itself by `SOFTWARE_FACTORY_WORKER_NAME`. Until now a model chose each one. The coordinator passed `--writer` and `--orchestrator` to `assignment prepare-ticket`, and the ticket owner passed `--writer` to `dispatch prepare`. The native launcher then appended a 12-character hash of the writer and its pane to make the Herdr name unique.

Two factories running side by side named the same kinds of session differently: one owner wrote `p002s1testa`, `p002planb3` and `p002test1c`, another `proj-tests-a16`, `proj-testsize3` and `proj-tracefix2`, and Herdr showed each with a hash, such as `p002s1testa-217c5749f859`. The coordinators had no Herdr name at all, and every coordinator workspace was labelled `Software Factory`. An operator could not tell from a name which ticket, decision or seat a session served, and a model spent judgment, and sometimes a retry, on a mechanical choice. Agent names are mechanics: the constitution puts them in tooling.

Options considered:

- **A: Keep the chosen identities, and have the factory compute only the Herdr display names.** The records would keep invented names, models would keep inventing them, and a display name derived from an identity's position could disagree with the records it labels.
- **B: The factory names every session from its ticket and its work, and the name is both its identity and its Herdr name.** The variants weighed were ticket first in words (`dem-t-002-code-s01-a-1`), short codes (`dem-2-cs1-a1`) and role first (`review-a1-code-s01-dem-t-002`).

## Decision

**B, ticket first in words.**

- **The Assignment's naming (`delivery/assignment/model/naming.py`) builds every name.** A name is at most 32 characters of `[a-z0-9_-]` and starts with a letter, as Herdr requires:
  - the coordinator is `<key>-factory` for its project key. It is also the writer of the project's ticket dispatches;
  - a ticket owner is `<ticket>-owner-<attempt>`, and that is also the ticket assignment's ID. When an earlier release gave that name to another session of the delivery (an earlier owner, assignment or factory writer of the ticket, or a worker), the owner takes `<ticket>-owner-<attempt>-2` (then `-3`, ...), so `run handover` never refuses the replacement it is given;
  - a worker is `<ticket>-<decision>-<lane>-<n>`. The decision is the gate and scope: `arch`, `plan` for the tests plan, `tests-s01`, `code-s01`, `code-all`, `docs`, `final`. The lane is `author`, `fixer`, `verifier`, `a`, `b` or `review` (an independent reviewer). n counts the lane's sessions in that decision, so a replacement or the next fresh reviewer takes the next number. A name the delivery's records already hold is skipped: a registered assignment's writer, a dispatch an interrupted preparation published at its lane's attempt path in a registered round but never registered, a ticket owner, or a ticket dispatch's assignment, owner or factory writer. Nothing else under the delivery, such as a worker's scratch, is read.
  - A name longer than 32 characters shortens the project key in its ticket part. One that cannot fit even with a one-letter key is refused (`name_unavailable`); that needs ticket or slice numbers far beyond any project's. A standalone delivery's ID, which no planning record names, is lowercased and kept from its start, with a `t` before one that starts with a digit. Two long standalone IDs that share their start therefore share names (`implement-auth-flow-part-one` and `-part-two`); like two factories' names, the later launch is refused.
- **`dispatch prepare` names the session it prepares, and returns it as `writer`.** `--writer` is gone. A contextual Reviewer A keeps the name of the original it continues, by the route that `retry reserve` and `objective inspect` already ask for the series (`continuing_writer`, the walk `continuing_assignment` makes). Any other dispatch gets the lane's next name. An interrupted preparation replays with the writer its published dispatch names, so a route that changed in between cannot change it; review resolve then holds the dispatch as before (ADR-019).
- **`assignment prepare-ticket` and `prepare-replacement` name the owner and the factory writer.** `--writer` and `--orchestrator` are gone. A replacement keeps the original dispatch's factory writer. An interrupted preparation, an earlier release's included, is published again under the names its dispatch records. `question bind-answer` publishes a replacement under the owner `prepare-replacement` would name (both ask `replacement_owner`), and refuses a draft that names another.
- **The launch tools take the name the dispatch records.** `herdr_spawn` and `herdr_review_continue` start a structured dispatch under its `writer`, so the ticket owner passes no name; one that passes a different name is refused. Only an unstructured dispatch, which no round registered, is still named by its caller.
- **A session's Herdr name is its name, with no suffix.** The launcher refuses a name another live Herdr agent holds before it claims or starts anything (`requireUnusedName`); it never renames a session to make room. The name holds the ticket ID, so the sessions of one delivery never share one. Sessions of different deliveries can, in one factory or two: two projects whose keys shorten alike (`ABCDEX-T-002` and `ABCDEY-T-002` both start `abcde-t-002` in a long name), coordinator names cut at 24 characters, or two checkouts of one project. Herdr's live names then refuse the later launch; it never shares one.
- **Workspaces are labelled from the same facts.** A ticket's workspace is its ticket ID. `start-software-factory` asks `factory runtime coordinator` for the coordinator's name and label, `Software Factory - <KEY>` when the planning checkout has one project, and renames the coordinator once Herdr sees it.
- **Records from earlier releases keep their names.** A contextual original keeps its recorded name while it continues; only sessions started from now on take the new form.
- **Whether an original continues is GateRound's ledger first.** `continuing_writer`, `continuing_assignment` and `original_continues` (retry reservation and review status) all answer no for a retired or never-started original, even while its runtime still shows it working, so preparation and reservation agree that its next dispatch is a fresh session. A runtime the factory cannot reconcile still holds reservation (`review_held`), as review resolve holds the dispatch, until it is reconciled.

## Consequences

- Every session's name says which ticket, decision and seat it serves, the same way in every factory, and no prompt asks a model to choose one.
- Writer independence becomes structural: each new session has a name no other session of the delivery used, so a reviewer can no longer share a producer's name, nor an implementer a test fixer's. The independence checks stay, for records written by earlier releases, and their tests reproduce a conflict by editing a record.
- A stale session that still holds a name, for example from an earlier run of the same ticket, now stops a launch under that name until the operator stops it. Before, the hash let both run. The same holds for two factories whose names collide: the second cannot start that session while the first holds it.
- The coordinator still passes `--writer` to `question answer` and `handoff accept`, where it asserts the writer it observed rather than choosing one.
- Assignment IDs other than the ticket owner's are still chosen by the coordinator and the ticket owner.
- A guard (`commands-take-no-session-name`) refuses a `factory` command option that would let a caller name a session again, except the listed ones that only check a name the factory gave. Another (`documented-commands-take-real-options`) refuses a shipped guide that still shows an option a command dropped.
