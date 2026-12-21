# After an upgrade

For a fresh scheduling owner resuming work that an earlier factory build started. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Resume an unfinished ticket after an upgrade

When a ticket execution has no published outcome, preserve the journal dispatch, worktree, retry ledger and all accepted work. A fresh scheduling owner uses `factory --root PLANNING_ROOT upgrade inspect DISPATCH`. For `stop_required`, have the operator confirm the exact idle original and stop only that session. Never close a workspace or assume a missing pane proves exit. Recheck after the update. On `resume` or `prompt` use `factory_resume_ticket` with just `dispatch`. On `reconcile_prompt` or a native `submitted` result observe the original operation; do not replay it. For `wait` or `hold` follow the reported reason. This is not permission to take over a live writer, alter history or start another implementation round.

## Reconcile a BLOCKED handoff left In Progress

An earlier build could leave a started ticket `In Progress` with a published, released BLOCKED handoff (#178). The ticket needs no new run, rewritten history, regenerated tests or recreated delivery, and no manual status edit. In order:

1. Stop the factory: let the coordinator finish recording state, then `schedule release` in its owning pane. The released ticket owner is already closed; send it nothing.
2. Update the installation in the planning checkout (`install-software-factory update`). Every command below runs the updated `$F` with `--root` set to the planning checkout or to the pinned delivery worktree, as shown. The delivery worktree, its uncommitted files and its commits stay as they are.
3. Start a fresh coordinator session for the same run, the `SOFTWARE_FACTORY_RUN_ID` whose journal pins the ticket, and run `schedule acquire`. On `schedule_locked`, stop and inspect. Never create or edit the lock; removing a stale one needs separate authorization after reconciling the old pane and outstanding launches.
4. Accept the handoff, unless the journal already has. Run `journal inspect ID --attempt N` and check what it reports, then `journal accept` it, then `journal reconcile ID --attempt N > RECONCILIATION` ([coordinator journal](../factory/scheduling.md#coordinator-journal)). Then run `$F --root "$WORKTREE" execution reconcile RECORD` and continue only on `proceed`.
5. Make sure the blocker is recorded in the ticket's Implementation Handoff or Notes. Then run `$F --root "$PLANNING" ticket reconcile-blocked SLUG ID --authorize --reason TEXT` ([ticket handoffs](../factory/tickets.md#reconcile-a-handoff-an-earlier-build-left-in-progress)). Resolve every `drift` entry it reports, then commit the planning change as the workflow requires.
6. `schedule check MANIFEST --ticket ID --resume-journal ID` with the selected ticket `Blocked`. An applied reset stays applied: `retry reset-apply` with its request returns the same record. If the objective still needs the owner's reset, request it now ([renew an exhausted objective](budget.md#renew-an-exhausted-objective)).
7. `assignment prepare-replacement`, `journal pin` and one launch of the new attempt on the same pin and worktree ([blocked replacement](../factory/tickets.md#blocked-replacement)). The new owner runs `run handover`, repeats preflight and only then runs `ticket transition SLUG ID --to 'In Progress' --authorize --preflight --reason TEXT`.

Provenance survives as it was. Originals keep their `factoryBuild` and `factorySourceRevision`. The repair adds only the status change and its coordination-history event. The new attempt records the updated build.

## Recover a stalled ticket whose behavior was already retained

Factory builds before #71 could record an author that found the behavior already present, changed nothing and asked for `COMPLETE` as `NO_PROGRESS`, settled as a stall. Recovery is the same as for a genuine stall: nothing detects or reclassifies the old outcome, no counter is reset and no original is edited. Use one new, correctly bound verification with a fresh run. In order:

1. Install the new factory build.
2. A fresh scheduling owner resumes the unfinished ticket on the same pin, worktree and attempt: `upgrade inspect DISPATCH`, then the action it returns ([resume an unfinished ticket after an upgrade](#resume-an-unfinished-ticket-after-an-upgrade)), the [writer reconciliation](writers.md#reconcile-writer-authority) and the schedule checks. Never start another ticket attempt for this.
3. In the ticket session: `run resume-check RECORD`, then `objective inspect RECORD PREREQUISITE` and read `verifyRetained`.
4. Follow its route: prepare the verification, after a recorded strategy when `requires` is `strategy`. On `reset_decision`, stop: block the ticket naming the owner's reset decision, and prepare only after the owner renews the budget. On any other cause, act on it as in the [verification table](../ticket/objectives.md#verifying-a-retained-candidate).
5. The worker runs `factory_run_check` (`assignment run-check DISPATCH`) and completes (`assignment complete`).
6. `handoff accept`, then `retry record RECORD PREREQUISITE --assignment A --attempt N --disposition resolved`.
7. Independent reviews of the code slice, whose reviewers exclude the verifier and the writers of the retained candidate, then `gate check` and closure.

Recovery does not answer a pending owner question. Answer it through `question answer`; the verification neither requires nor closes it.
