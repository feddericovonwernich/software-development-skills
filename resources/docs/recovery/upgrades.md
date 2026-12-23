# After an upgrade

For a fresh scheduling owner resuming work that an earlier factory build started. Start it on the run's existing journal with `./.software-factory/bin/start-software-factory --resume-run RUN` from the planning checkout, never as a new run. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Resume an unfinished ticket after an upgrade

When a ticket execution has no published outcome, preserve the journal dispatch, worktree, retry ledger and all accepted work. A fresh scheduling owner uses `factory --root PLANNING_ROOT upgrade inspect DISPATCH`. For `stop_required`, have the operator confirm the exact idle original and stop only that session. Never close a workspace or assume a missing pane proves exit. Recheck after the update. On `resume` or `prompt` use `factory_resume_ticket` with just `dispatch`. On `reconcile_prompt` or a native `submitted` result observe the original operation; do not replay it. For `wait` or `hold` follow the reported reason. This is not permission to take over a live writer, alter history or start another implementation round.

## Reconcile a BLOCKED handoff left In Progress

An earlier build could leave a started ticket `In Progress` with a published, released BLOCKED handoff (#178). Recovering it needs no new run, rewritten history, regenerated tests, recreated delivery or manual status edit. `RUN` is the run whose journal pins the ticket: the directory under `.sdlc/orchestrations/` of the planning checkout that holds `factory/factory-run.md` with the ticket. In order:

1. Stop the factory. Before the coordinator stops, have it apply any owner-approved reset (`retry reset-apply`): a reset request is bound to the coordinator session that made it, so in a new session it is stale (`reset_stale`) and needs a new approval. An applied reset survives. Then run `schedule release` in the coordinator's pane and end its session. The released ticket owner is already closed; send it nothing.
2. Update the installation of the planning checkout: `./.software-factory/bin/install-software-factory update`. The planning checkout's installation runs every command below. The pinned delivery worktree, its uncommitted files and its commits stay as they are.
3. Start a fresh coordinator session on the same run, from the planning checkout: `./.software-factory/bin/start-software-factory --resume-run RUN`. The launcher asks `factory journal resumable RUN` first, which refuses a run ID no lane launcher accepts and a run without its journal, and tells the session never to run `journal init`. In the new session run `schedule acquire`. It takes the lock an ended coordinator of this run left, once its recorded process has ended and its session is in no pane, and keeps the old lock in `factory/ended-owners/`. Otherwise it answers `schedule_locked` with the cause and the next step: continue in the session that still runs or have it ended, have the owner close its pane, or ask the owner when nothing here can prove that it ended. A lock written before this rule records no process, so it always needs the owner. Never create, edit or move a lock yourself. The lock gives scheduling only: reconcile outstanding launches as usual.
4. Accept the handoff, unless the journal already has. Run `journal inspect ID --attempt N` and check what it reports, then `journal accept` it, then `journal reconcile ID --attempt N > RECONCILIATION` ([coordinator journal](../factory/scheduling.md#coordinator-journal)). Then run `$F --root "$WORKTREE" execution reconcile RECORD` and continue only on `proceed`.
5. Make sure the blocker is recorded in the ticket's Implementation Handoff or Notes. Then run `$F --root "$PLANNING" ticket reconcile-blocked SLUG ID --authorize --reason TEXT` ([ticket handoffs](../factory/tickets.md#reconcile-a-handoff-an-earlier-build-left-in-progress)). Resolve every `drift` entry it reports, then commit the planning change as the workflow requires.
6. `schedule check MANIFEST --ticket ID --resume-journal ID` with the selected ticket `Blocked`. If the objective still needs the owner's reset, request it now in this session ([renew an exhausted objective](budget.md#renew-an-exhausted-objective)).
7. `assignment prepare-replacement`, `journal pin` and one launch of the new attempt on the same pin and worktree ([blocked replacement](../factory/tickets.md#blocked-replacement)). `herdr_ticket_spawn` hands the ticket over before it starts the new owner, so the new owner only checks `run resume-check RECORD`. Run `run handover` by hand only for an interrupted transfer ([ticket ownership](../factory/tickets.md#ticket-ownership)). The new owner repeats preflight and only then runs `ticket transition SLUG ID --to 'In Progress' --authorize --preflight --reason TEXT`.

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
