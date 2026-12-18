# Orphaned deliveries

For a coordinator whose planning checkout is gone while a delivery survives.

## Durable coordination history

`factory --root PLAN archive inspect RUN` verifies a private history of coordinator checkpoints under the planning repository's Git common directory (`software-factory/v1/archive`). This survives loss of a linked planning checkout, not deletion of the whole repository. The result lists original paths, hashes and saved objects, not transferable authority. Back up the common directory privately. Do not commit it. Managed runs retain scheduling ownership, journals, dispatches, launch claims, locators, ticket checkpoints, questions, answers, external holds and handoffs; this is not a backup of the implementation.

If the CLI reports `archive_failed`, the primary operation **already ran**. Inspect the original and archive before deciding whether an exact retry is safe. Do not repeat an uncertain launch, transition or external submission. For pre-archive installations, absence of history is not proof of inactivity.

## Orphan recovery

Use this only when the **planning checkout is missing** and the original delivery checkout and ticket brief survive in a linked worktree of the same Git repository. If planning is still available, reconcile the original journal instead. An absent locator alone is not proof of a lost checkout. Do not remove a checkout to qualify. Never reconstruct historical handoffs from chat, change the ticket to Cancelled, or use a standalone launch to bypass reconciliation.

Operate from a surviving planning checkout with the current installed factory. Use a fresh coordinator identity and `schedule acquire` before any mutation. `OLD` is the lost run ID, not the new coordinator run. Check both `recovery status TICKET` and the retained original independently.

```sh
factory recovery inspect TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY
factory recovery hold TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY
factory recovery preserve TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY
factory recovery status TICKET
```

These commands do not transfer ownership. The hold is shared across linked planning checkouts. Preserve before modifying any source. Save the returned `snapshot` digest and inspect the archive. Protect the Git common directory and backups like the original checkout; they contain private candidate and coordination records. An archive is evidence, not a replacement planning pin. If authorization, prior submissions or writer activity remain uncertain, **stop here**. Inspect Herdr panes, running jobs, outstanding claims and any real external target. A local process check can veto an attestation but cannot prove inactivity. Unknown effects remain held even with a flag.

The snapshot separates tracked and non-ignored untracked candidate files, staged blobs and original delivery evidence. Ignored inputs, installed tooling and credential-like paths are not candidate material. This is not a general backup or a secret scanner: retain the checkout itself, restrict access and do not publish the archive. Symlinks in candidate or evidence, malformed holds and changing originals require investigation, not a bypass.

If work changed after the hold, first stop and reconcile the writer. With explicit authority, `factory recovery refresh TICKET --run OLD --worktree ABSOLUTE_OLD_DELIVERY --previous CURRENT_DECISION_DIGEST --authorized-by OWNER --reason TEXT` appends a new held observation for the same orphan. Use the current `digest` from `status`, not the snapshot hash. Earlier evidence stays intact. Preserve again and obtain fresh decisions for the new snapshot. Refresh cannot override an adopted successor or erase a recorded hold.

Use a dedicated planning branch in the surviving checkout before adoption and through closure. The CLI rejects detached HEAD, `main`, `master` and known remote defaults. Check any additional shared base against project policy. Only with the owner's explicit authority for each decision and independently verified inactivity and effects:

```sh
factory recovery retire TICKET --run OLD --snapshot SHA --authorized-by OWNER --reason 'inactivity and effect reconciliation evidence' --writers-inactive --effects-cleared
factory recovery adopt TICKET --run OLD --snapshot SHA --authorized-by OWNER --reason 'scope and successor authority'
```

Retirement closes the old attempt only, never the ticket. Scheduling stays blocked until adoption. Adopt in the intended successor coordinator before preparing its assignment, with a confirmed intake and committed Ready ticket and project. If a different status, conflicting assignment, changed source or missing authority prevents adoption, stop for planning reconciliation. No command here authorizes a status rewrite, external action, commit or publication. An exact repeat of the current step returns the recorded result. On interruption inspect status rather than starting another run.

Use the normal journal, selection, assignment and launch path. The new dispatch binds the adoption and provides the preserved candidate for selective reuse, not its approvals. Use a new branch and linked worktree, re-establish the real predecessor, assess risk, verify each change and obtain fresh reviews and closure. Retain the old worktree and evidence unchanged through recovery.

If the committed planning documents change after adoption but **before launch reservation**, recheck scope and obtain explicit renewed consent. In that same coordinator, use `factory recovery reauthorize TICKET --run OLD --snapshot SHA --previous CURRENT_DECISION_DIGEST --authorized-by OWNER --reason TEXT`. This appends the new ticket, intake and project digests without rewriting the adoption. It cannot replace a launch or approve stale instructions: if existing dispatch instructions no longer apply, stop for reconciliation.
