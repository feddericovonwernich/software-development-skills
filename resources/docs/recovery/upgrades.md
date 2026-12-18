# After an upgrade

For a fresh scheduling owner resuming work that an earlier factory build started. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Resume an unfinished ticket after an upgrade

When a ticket execution has no published outcome, preserve the journal dispatch, worktree, retry ledger and all accepted work. A fresh scheduling owner uses `factory --root PLANNING_ROOT upgrade inspect DISPATCH`. For `stop_required`, have the operator confirm the exact idle original and stop only that session. Never close a workspace or assume a missing pane proves exit. Recheck after the update. On `resume` or `prompt` use `factory_resume_ticket` with just `dispatch`. On `reconcile_prompt` or a native `submitted` result observe the original operation; do not replay it. For `wait` or `hold` follow the reported reason. This is not permission to take over a live writer, alter history or start another implementation round.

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
