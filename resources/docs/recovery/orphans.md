# Orphaned deliveries

For a coordinator whose planning checkout is gone while a delivery survives, or whose ticket [starts over](#start-a-ticket-over). The coordinator history it relies on is described in [durable coordination history](../factory-records.md#durable-coordination-history).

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

Use a dedicated planning branch in the surviving checkout before adoption and through closure. The CLI rejects detached HEAD, `main`, `master` and known remote defaults. Check any additional shared base against project policy. Only with the owner's explicit authority for each decision and independently verified inactivity and effects. `--authorized-by` in this guide always means the owner: no program checks it, and [their delegate](../factory-records.md#the-owners-delegate) cannot give it.

```sh
factory recovery retire TICKET --run OLD --snapshot SHA --authorized-by OWNER --reason 'inactivity and effect reconciliation evidence' --writers-inactive --effects-cleared
factory recovery adopt TICKET --run OLD --snapshot SHA --authorized-by OWNER --reason 'scope and successor authority'
```

Retirement closes the old attempt only, never the ticket. Scheduling stays blocked until adoption. Adopt in the intended successor coordinator before preparing its assignment, with a confirmed intake and committed Ready ticket and project. The adoption is the authority to start; the intake still needs [the owner's confirmation](../factory-records.md#the-confirmed-intake) of its text, also when an earlier release adopted it. If a different status, conflicting assignment, changed source or missing authority prevents adoption, stop for planning reconciliation. No command here authorizes a status rewrite, external action, commit or publication. An exact repeat of the current step returns the recorded result. On interruption inspect status rather than starting another run.

Use the normal journal, selection, assignment and launch path. The new dispatch binds the adoption and provides the preserved candidate for selective reuse, not its approvals. Use a new branch and linked worktree, re-establish the real predecessor, assess risk, verify each change and obtain fresh reviews and closure. Retain the old worktree and evidence unchanged through recovery.

If the committed planning documents change after adoption but **before launch reservation**, recheck scope and obtain explicit renewed consent. In that same coordinator, use `factory recovery reauthorize TICKET --run OLD --snapshot SHA --previous CURRENT_DECISION_DIGEST --authorized-by OWNER --reason TEXT`. This appends the new ticket and project digests and the intake's ID without rewriting the adoption. It cannot replace a launch or approve stale instructions: if existing dispatch instructions no longer apply, stop for reconciliation.

## Start a ticket over

A ticket whose earlier delivery is over, and whose note is not `Ready` or is held as left behind, starts again from its last `Ready` version. **Judge first whether to resume instead**: work that can still go on in its own run is resumed (`start-software-factory --resume-run`), replaced or escalated, never started over. Only the owner says that a delivery is over.

| What is left of the earlier delivery | What the command needs |
|---|---|
| Its checkout, with the planning checkout gone | [orphan recovery](#orphan-recovery) up to `recovery retire` |
| It was left behind where this project was brought from (`recovery status TICKET` shows `restart` as `left`), or nothing of it is here | `--writers-inactive --effects-cleared`: the owner states both for the other place, which the command cannot see |
| Anything else | It refuses and names what is here. Its planning checkout still exists, so resume that run or ask the owner |

As the scheduling owner, on the planning branch, with the note committed as it is, in a run that has its coordinator journal (`factory journal init`) of this release (an older one is refused: start a new run):

```sh
factory ticket restart SLUG TICKET --authorized-by OWNER --reason TEXT --writers-inactive --effects-cleared
```

1. `replaced` names each section that differs from the version that came back. A change of scope went away with it: ask the owner whether it returns, and edit the note before you commit it.
2. Commit the note. For an orphan, run `recovery adopt` now.
3. Prepare the ticket as usual. The permission to start it is asked as for any new ticket. Give a **new branch name**: one that exists here or on the remote is refused. BASE is the name of the shared branch, never `HEAD` or a commit, and `--base-revision COMMIT` a commit of it to start from, by default its tip. A start that holds the earlier delivery's last commit is refused while the remote's shared branch lacks that commit, or is asked about. If the shared branch rightly holds that work but was not pushed, push it first. Settle each doubt that the command returns with the owner before you launch.

The first dispatch uses the restart up. From there on everything is as in any delivery: an interrupted preparation is repeated, a reservation never is, and a blocked attempt gets a replacement, which keeps the same starting commit. A restart that was cut holds the ticket until the same command is repeated. Repeat it also if the restored note was lost before its commit. A restart counts only on a planning branch that has the commit on which it was decided. Elsewhere the ticket is held: go on where that commit is, or, if it is gone for good, have the owner repeat the command. For an orphan that was already adopted, only the run that adopted it can do this, before the first dispatch; then commit the note and use `recovery reauthorize` as above.
