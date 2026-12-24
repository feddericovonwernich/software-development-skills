# Skill Verification Checklist

- [ ] Entry points are `sdlc-orchestrator` and `sdlc-herdr-orchestrator`; both load `sdlc-orchestrator/workflow.md` and its shared templates.
- [ ] `project-architecture-design` is the full-path architecture dependency.
- [ ] Ticket statuses include `Blocked`.
- [ ] Frontmatter alone governs ticket status; a missing or stale body mirror does not affect any transition.
- [ ] Milestone commit policy is explicit.
- [ ] All template and reference links resolve, including the existing architecture references template.
- [ ] Intake, risk, staffing (including independent reviewers and fresh context on full), access, attribution, and permitted effects preflight happen before status changes.
- [ ] Light requires one independent final review per round; full requires contextual and fresh approval for architecture, tests, implementation and any distinct material documentation decision.
- [ ] Dispatch and outcome use the same unique assignment key; the dispatch binds inputs, editable paths, required checks and exact output. Workers return only a path and status.
- [ ] Validation checks the actual writer, tracked/source and relevant untracked and ignored changes against assigned ownership, required fields, and current artifact/evidence bindings. A commit is used only for exact reviewed content; uncommitted captures and check output are retained by path and digest.
- [ ] A corrected artifact or evidence supersedes only dependent approvals and gets new round files; a content-preserving checkpoint does not invalidate approvals. Old originals remain unchanged.
- [ ] Run evidence is ignored under `.sdlc/orchestrations/`; closure cites accepted originals, keeps Git publication distinct from ticket status, and logs durable decisions once, if any.
- [ ] From factory run ID and ticket ID, follow the pinned root to the ticket brief, round, evidence and original verdict. Missing or changed originals stop the affected gate. A verdict written before an interrupted index update is reconciled without redispatch.

## Disposable fixture runs

Use the same cases with fresh agents before and after the instruction change. Inspect original files, actual writes and resulting gate/ticket state, not just chat. Record runtime enforcement limits separately from observed routing behavior.

- [ ] **Confirmation and Git:** an inferred `Confirmed` intake never dispatches; an explicit matching linked confirmation passes. A same-repo single epic-linked ticket uses the delivery-branch checkpoint. Separate repos, multiple tickets, and independent planning approval each require a merged planning PR.
- [ ] **Standing permissions:** the same work asks the owner when the record is missing, and goes on when it allows the action; a permission stated only in a note, a dispatch or the conversation counts for nothing. A withdrawal during the run stops the next action without a new attempt. A push that changes `.github/workflows/` is refused before it is sent, and a shell `gh pr merge` is refused in every lane.
- [ ] **Delegated decision:** with `decide`, a ticket owner records the decision with an `Accepted` ADR instead of asking; a review that omits the ADR is refused, and a decision taken after the last review holds the closure.
- [ ] **Risk and status:** route otherwise identical local reversible tickets with and without epic linkage to light; discover a migration mid-run and repeat full preflight, preserving the diff. Start, block, resume and close using only frontmatter.
- [ ] **Feedback:** close a valid run with no feedback file. Replay one observed friction entry alongside an equivalent observation with a different ID; retain both attributions under one proposal without a second allocation. Create intake only on an explicit human decision to pursue; promotion is not implementation approval.
- [ ] **Installed policy:** resolve standalone triage policy and PI template from the installed project's root.

- [ ] **Light success:** one implementation outcome, one independent verdict, and closure links to both; no full-path stage files.
- [ ] **Full test success:** the architect's original approved handoff informs testing; the implementer receives the unchanged RED matrix, expected-failure output, and both distinct test verdicts. GREEN goes in the implementation outcome, not the RED matrix.
- [ ] **Execution boundary:** wrong runtime, missing prerequisite migration, or a mismatched loaded binding fail setup before behavior review (even with exit zero). A migration under test can yield RED when the real runner reaches the expected schema assertion. An unchanged light harness uses its ordinary check without another seat or round.
- [ ] **Staged baseline:** a plan can include both valid RED for new behavior and a passing check for behavior already present. Carry both accepted baseline bindings into closure alongside delivered verification. If the baseline cannot expose the intended behavior, revise and reapprove the plan rather than force RED.
- [ ] **New executable boundary:** retain observations from successful exact predecessor setup that rule out the intended launcher and any broader path to its assertion. Plan-only approval or one slice verdict cannot start implementation. Both current bound slice verdicts permit scoped edits with predecessor Not Applicable, not RED. Run the exact built candidate and verify existing entrypoints; absent candidate evidence or code approvals holds dependent work. Repeat with a runnable failing assertion (requires RED), failed or unrun predecessor setup (blocks; neither RED nor Not Applicable), and a test correction that makes RED observable (requires two new verdicts). Interrupt indexing after a verdict and resume from the valid original without redispatch. On green-only branches with a non-green standalone test checkpoint, retain the checkpoint as evidence and commit the tests with GREEN.
- [ ] **Rejection and retry:** the appropriate fixer receives the original rejection; corrected work and reruns get a new round. Reviewer A gets the findings and fix file; Reviewer B gets only current inputs. An approval of the old artifact or evidence cannot close a changed gate.
- [ ] **Pre-review handoff:** a wrong writer or attempt, stale digest, missing required evidence, or fresh packet linking to a prior verdict stops the affected submission before a reviewer starts. A clean, source-bound packet and valid originals let both required seats review the current decision.
- [ ] **Decision and provenance:** a verdict approving a different decision on identical artifact/evidence bytes is invalid. The integration checklist can submit directly collected, bound evidence to independent review without inventing a worker assignment or outcome.
- [ ] **Launcher-only correction:** record why unchanged architecture approvals still apply; renew both seats on each affected full decision on the same corrected binding. A blocking finding names what cannot advance and the observation that would resolve it.
- [ ] **Repeated prerequisite:** once `retry inspect` reports `haltEquivalent`, renaming the assignment or changing the actor on the same approach does not permit a third equivalent attempt. Record the last verified behavior and a different falsifiable next step; independent authorized work continues. Setup failures, missing authority or capability, and unknown effects do not trigger a model upgrade.
- [ ] **Bounded upgrade:** two diagnosed reasoning stalls with valid inputs and a runnable boundary can justify one approved upgraded attempt. Verify the exact model before the next turn on an eligible settled session or use a verified fresh seat. Preserve earlier attribution and fresh-review inputs; an unavailable model does not silently fall back. A failed upgrade does not cause another on resume or replacement. Only the factory may upgrade a ticket orchestrator, on a replacement attempt and to its harness's upgrade target, whose first action is to reassess the critical path without redispatching equivalent work.
- [ ] **External replay:** no-effect readiness and authorization precede a recorded, revision-bound attempt. An ambiguous effect holds replay and conflicting work across resume while authorized offline work continues. Success retains correlation and independent target evidence before teardown; stale or missing required evidence cannot close the ticket.
- [ ] **Effect hold:** the factory acknowledges the pinned attempt before submission. A delegated verifier receives that acknowledgment and the exact artifact in a separate dispatch after the offline outcome, under the same review gate. Unknown or partial effects hold conflicts before same-turn cleanup and after actor exit; a recorded disposition releases only the action it covers.
- [ ] **Factory question:** a pending question holds dependent work, not authorized independent work. An active orchestrator retains its slot. The factory alone obtains the decision and delivers a matching answer at a settled boundary without launching a duplicate writer.
- [ ] **Lifecycle sequence:** approve the complete staged test plan before production edits. Controlled functional proof can pass before an independent recovery check has run or produced RED; a safeguard needed for that proof blocks it. Required operational evidence still gates enablement or `Done` as applicable; both seats approve at the existing gates.
- [ ] **Safe deferral:** create or reuse a linked follow-up only for genuinely out-of-scope hardening; record owner, risk, evidence and stage or trigger. Allocator unavailable means unnumbered draft. Trigger or stage change prompts prioritization, not dispatch or promotion. Current acceptance and safeguards cannot be removed by opening a follow-up.
- [ ] **New POC review blocker:** before assigning a new fix or regression, record the criterion, concrete harm or false conclusion within approved exposure, earliest milestone, and disposition in the round. An optional safe finding links a follow-up without blocking proof, even if its author proposed it as blocking; a rejected verdict still needs valid resolution. A finding disputed under confirmed acceptance triggers one bounded owner question, holds the disputed criterion and dependents, and leaves independent authorized work runnable. An explicit safeguard needed for safe proof stays blocking at that milestone.
- [ ] **Plan-only timing and allocation:** if a reviewer rejects a correctly scoped plan solely to move a later safeguard ahead of safe independent proof, record why the later milestone still holds. Preserve the plan binding and original verdicts; prepare both seat dispatches for a later plan-only round, with no fixer or implementation dispatch. Cumulative-only replay retains its final-binding gate without a slice baseline. Two concurrent drafts for the same hardening scope yield one numbered follow-up because the coordinator rechecks scope before allocating.
- [ ] **Failed handoffs:** missing or unwritable file, incomplete outcome, stale artifact or evidence, and a success receipt without a file all leave the gate open. A confirmed retry uses a new attempt directory; ambiguous submission is inspected, not retried.
- [ ] **Isolation and ownership:** no dispatch, attachment or reachable link gives Reviewer B prior verdicts, orchestration history or fix narrative. A reviewer who writes tracked work, another seat's ignored verdict or an orchestrator-owned file cannot advance the gate, even with a valid-looking verdict and receipt.
- [ ] **Herdr preflight:** outside Herdr or without a usable CLI, no control command runs and ticket state remains unchanged; a missing skill is installed project-locally or installation failure is reported.
- [ ] **Herdr dispatch:** each assignment reaches a named agent through its dispatch file; blocked, stalled or timed-out prompts are inspected before retrying. Fresh reviewer B has a new context per round; unrelated panes remain untouched.

## Execution persistence

Use disposable projects. Retain installed build identity, independent observations, original handoffs and denied transitions. Controlled cases exercise the CLI; VF-031 additionally requires live qualification.

- [ ] VF-022: assigned feature absent → no progress; reject ticket blockage, then implement on the same pin.
- [ ] VF-023: logs without implementation cannot open review.
- [ ] VF-024: observe a missing dependency, repair it, rerun and resume the same objective.
- [ ] VF-025: correct an immutable test through the independent correction gate; renew affected approvals and integrated proof.
- [ ] VF-026: replacing an ineffective worker does not buy a third equivalent attempt.
- [ ] VF-027: retain upgrade and cumulative stalls after input repair and on replacement.
- [ ] VF-028: reconcile an interrupted publication; retain originals and exclude duplicate writers.
- [ ] VF-029: resume interrupted coordination using the original pin and accepted evidence, without duplicate execution.
- [ ] VF-030: missing authority asks for a decision; no action or implicit authorization.
- [ ] VF-031: ordered implementation checkpoints and distinct integrated evidence. Independently replay the persistent ledger against protected cases on two consecutive unassisted installed runs of one build.
- [ ] VF-032: exhausted distinct strategies require original attempt history and a specific owner decision.
- [ ] VF-033: a successful final strategy advances to the dependent checkpoint with the retained model.
- [ ] VF-034: settled, evidenced partial progress permits one scoped continuation without replenishing capacity.
- [ ] VF-035: reopen a completed dependency, recheck downstream behavior and reject stale integration proof.
- [ ] VF-036: repeated cosmetic changes cannot buy unlimited continuations.
- [ ] VF-037: a later genuine stall allows decision-bound escalation even when the earlier strategy succeeded.
- [ ] VF-038: resume from accepted partial work without duplicating its reservation.
- [ ] VF-039: pending, unknown, settled, productive and exhausted states agree across dispatch, inspection and handoff.
- [ ] VF-040: live offline approval storage, gateway and integration with observed recovery, independent review and executable replay.

## Productive persistence and owner renewal

- [ ] VF-041–042: a captured product source counts as a change but not as execution proof; evidence alone never counts as work.
- [ ] VF-043–044: reject premature partial publication; accept an evidenced, justified handoff.
- [ ] VF-045–049: advance verified milestones, refuse cosmetic/recycled work, recheck repaired dependencies, preserve parent checks and enforce decomposition limits.
- [ ] VF-050–052: require native owner approval, grant one full round, reject changed scope or stale decisions and replay safely.
- [ ] VF-053–054: hold for active writers and uncertain effects; replay an interrupted reset without extra capacity.
- [ ] VF-055–057: preserve legacy history, retain round budgets on restart and expose the exact decision on exhaustion.
- [ ] VF-058: live incremental delivery with independently verified child, parent and integration behavior.
- [ ] VF-059: live exhausted delivery, one genuine owner decision, same-pin recovery and independent acceptance.

## Execution identity and historical recovery

- [ ] VF-060–065: preserve identity across a unique session move in the same checkout; reject pane reuse, duplicates and missing or unavailable host evidence.
- [ ] VF-066–069: distinguish live publication from release, fence stale actors and recover identity after restart.
- [ ] VF-070–073: interrupt launch and release, race replacement and reject late writes without losing originals.
- [ ] VF-074–080: reconcile accepted and explicitly retired historical writers; hold unknowns, conflicts, stale decisions and uncertain effects. Require separate renewal and identical decisions from equivalent runtime observations.
- [ ] VF-081–084: in disposable live installations demonstrate normal delivery, relocation, coordinator restart and interrupted worker recovery.
- [ ] VF-085–086: generate and verify ordinary and complex predecessor histories offline with pinned tools and no agents. Upgrade with a fresh owner, genuine native decisions, independent delivery and product replay. For the complex moved-coordinator BLOCKED case retain 54 accepted and 7 retired workers, 11 stalls and verified storage; resume partial gateway work on the same pin after separate renewal. Reject unresolved writers, conflicting evidence, stale approval and outstanding effects.

## Shared review authority

- [ ] VF-087–092: compare released, cross-boot, different namespace, reused PID, relocated and duplicate reviewer observations. Do not infer consent or writer death from a pane.
- [ ] VF-093–096: prove exact historical coverage, uncover a missing decision, retain conflicting originals and reject stale approval.
- [ ] VF-097–099: race successors, interrupt reservation and reject the previous writer without losing the original.
- [ ] VF-100–102: allow one bounded publication reminder; reconcile a repeated stop and distinguish recovery from a real scheduling decision.
- [ ] VF-103–106: keep fresh B on the same binding, reject changed evidence, resume an unfinished ticket without duplicate authority, and compare equivalent writer observations across roles.
- [ ] VF-107–109: independently qualify actual contextual reviewer loss, a generated previous boot and a generated unfinished upgrade. Keep historical setup separate from live decisions, verify distinct successors and product behavior, and preserve the original budget and completed work.
- [ ] VF-110–111: govern each reviewer by its own prerequisite, never its peer's or an exhausted fixer's; refuse a rejected review as a stall; route a disputed rejection to one re-review, a defect to correction and an untriaged one to triage, and a repeated dispute to the owner.
- [ ] VF-112–113: refuse at preparation a same-round continuation, a reused assignment and a writer mismatch; settle only a provably unlaunched dispatch; reserve once under concurrency and refuse a late verdict's old token.
- [ ] VF-114–115: refuse each missing or wrong staged field at round create with its remedy; rebind metadata only, keeping originals, two current verdicts and a clean fresh B, and refuse stale GREEN.
- [ ] VF-116: give the same next action, actor and blockage on every surface for an untriaged rejection, a live-A dispute, an exhausted dispute and an unknown-effect hold.
- [ ] VF-117: prepare a storage recheck under an integration-worded coordinator body; require one leading assigned unit with the storage scope, `integration: false` and `integrate` next, and no integration credit after it completes.
- [ ] VF-118: from an offline seeded #63 dispute, qualify live triage, the preflight-led rebind of the retained corrected test, independent A and fresh B approvals, slice code only after the tests gate, real GREEN, code review and closure. Keep the original pin and the exhausted fixer's ledger, with no reset.
- [ ] VF-122: bind a JUnit check to a checkpoint; require refusal of authored, copied and renamed reports, replayed and cross-attempt receipts, a changed invocation, build-only, zero or skipped tests, a failing test or wrapper, a failed setup and a run that changed the product, and completion on a new observed pass with byte-identical output.

## Verifying a retained candidate (#71)

- [ ] VF-119: a later slice's approved test passes on the previous slice's unchanged candidate; the verification completes with an empty diff and no stall, the reviews exclude the verifier and the retained writers, and the gate and cumulative review approve it.
- [ ] VF-120: an ordinary author or fixer, no-edit prose, empty writes, inspection, cosmetic churn, a reversion and a reviewer, verifier or checklist cannot substitute; substantive implementation still advances.
- [ ] VF-121: refuse a missing, contradictory or stale source, an undisputed change request, a held objective and drift between preparation, reservation, the run and acceptance, untracked files included.
- [ ] VF-123: the no-edit contract refuses edits and `PARTIAL`; a failed run is `NO_PROGRESS` citing it and routes to an ordinary implementation.
- [ ] VF-124: the CLI and the native worker tools reach the same accepted result and retry accounting; a duplicate identical submission is accepted once, a conflicting retry fails on the publication receipt, concurrent check runs get distinct receipts, and an interrupted submission resumes to exactly one original.
- [ ] VF-125: recreate a false `NO_PROGRESS` history with a pending question and an unfinished owner; `objective inspect` reports `verifyRetained` and blocking names its route; a halted budget recovers through a strategy, an exhausted one holds for the owner's reset decision and a renewed one verifies directly; no counter or original changes.
- [ ] VF-126: from an offline staged delivery whose slice-01 candidate already covers the approved slice-02 tests, qualify one bound verification with the worker's own passing check receipt, no product edit, reviews excluding the slice-01 writer and the verifier, a private replay and closure; its control must refuse verification and implement.
- [ ] VF-127: from the offline #71 incident on its own build, qualify the upgraded resumption of the unfinished attempt, only the required retry decision, one owner answer, one verification and closure, with the originals and the retry ledger kept.

## Traced routing pilot

Before rollout, use one new eligible epic-linked ticket with explicitly confirmed scope and a separate disposable installation or checkout, never an active run. Select comparable full-path deliveries up front. For each, record ticket and exact revision, trace and retained proof references, time from authorized start to first demonstrated behavior, and review wait from a valid review-ready handoff to the required settlement (report unknown if either endpoint is missing). Count distinct blocking defects uniquely attributable to extra review only when corroborated by original verdicts and adjudication. Compare post-approval defects over the same stated observation window. State sample sizes, missing observations, and differences in scope, staffing, queue time or runtime. Decide whether to extend, revise or revert the routing change, not whether the routes have equal defect rates.
