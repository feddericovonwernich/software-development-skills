# Skill Verification Checklist

- [ ] Entry points are `sdlc-orchestrator` and `sdlc-herdr-orchestrator`; both load `sdlc-orchestrator/workflow.md` and its shared templates.
- [ ] `project-architecture-design` is the full-path architecture dependency.
- [ ] Ticket statuses include `Blocked`.
- [ ] Ticket status sync rules are explicit.
- [ ] Milestone commit policy is explicit.
- [ ] All template and reference links resolve, including the existing architecture references template.
- [ ] Intake, risk, staffing (including independent reviewers and fresh context on full), access, attribution, and Git authorization preflight happen before status changes.
- [ ] Light requires one independent final review per round; full requires contextual and fresh approval at each of the four gates.
- [ ] Dispatch and outcome use the same unique assignment key; the dispatch binds inputs, editable paths, required checks and exact output. Workers return only a path and status.
- [ ] Validation checks the actual writer, tracked/source and relevant untracked and ignored changes against assigned ownership, required fields, and current artifact/evidence bindings. A commit is used only for exact reviewed content; uncommitted captures and check output are retained by path and digest.
- [ ] A corrected artifact or evidence supersedes only dependent approvals and gets new round files; a content-preserving checkpoint does not invalidate approvals. Old originals remain unchanged.
- [ ] Run evidence is ignored under `.sdlc/orchestrations/`; closure cites accepted originals, keeps Git authorization distinct from ticket status, and logs durable decisions once, if any.
- [ ] From factory run ID and ticket ID, follow the pinned root to the ticket brief, ledger, round, evidence and original verdict. Missing or changed originals stop the affected gate. A verdict written before an interrupted index update is reconciled without redispatch.

## Disposable fixture runs

Use the same cases with fresh agents before and after the instruction change. Inspect original files, actual writes and resulting gate/ticket state, not just chat. Record runtime enforcement limits separately from observed routing behavior.

- [ ] **Light success:** one implementation outcome, one independent verdict, and closure links to both; no full-path stage files.
- [ ] **Full test success:** the architect's original approved handoff informs testing; the implementer receives the unchanged RED matrix, expected-failure output, and both distinct test verdicts. GREEN goes in the implementation outcome, not the RED matrix.
- [ ] **Rejection and retry:** the appropriate fixer receives the original rejection; corrected work and reruns get a new round. Reviewer A gets the findings and fix file; Reviewer B gets only current inputs. An approval of the old artifact or evidence cannot close a changed gate.
- [ ] **Failed handoffs:** missing or unwritable file, incomplete outcome, stale artifact or evidence, and a success receipt without a file all leave the gate open. A confirmed retry uses a new attempt directory; ambiguous submission is inspected, not retried.
- [ ] **Isolation and ownership:** no dispatch, attachment or reachable link gives Reviewer B prior verdicts, ledger or fix narrative. A reviewer who writes tracked work, another seat's ignored verdict or an orchestrator-owned file cannot advance the gate, even with a valid-looking verdict and receipt.
- [ ] **Herdr preflight:** outside Herdr or without a usable CLI, no control command runs and ticket state remains unchanged; a missing skill is installed project-locally or installation failure is reported.
- [ ] **Herdr dispatch:** each assignment reaches a named agent through its dispatch file; blocked, stalled or timed-out prompts are inspected before retrying. Fresh reviewer B has a new context per round; unrelated panes remain untouched.
