# Architecture decision records

Decisions about how the factory is built (its [domain model](../.agent/skills/domain-model/references/architecture.md), harnesses, lanes, verification and recovery), one file each, numbered in order. Write one when you choose between options that a reviewer could reasonably have chosen differently: settling a divergence between two surfaces, placing a rule, or bending the design to a constraint.

Each record gives its status, the date, the context, the options with their tradeoffs, the decision, and its consequences. Records are append-only: to change a decision, write a new record that supersedes the old one and mark the old one `Superseded by ADR-NNN`.

- [ADR-001](ADR-001-incremental-domain-model.md): Move to the domain model incrementally behind ratchets
- [ADR-002](ADR-002-kernel-stays-at-the-top.md): The kernel stays at the top of factorylib
- [ADR-003](ADR-003-unqualified-completion-is-refused.md): An unqualified completion is refused before publication
- [ADR-004](ADR-004-one-contextual-review-route.md): The contextual review route is decided once
- [ADR-005](ADR-005-unknown-effects-are-a-safe-stop.md): An unknown-effect hold is a safe stop
- [ADR-006](ADR-006-legacy-retry-records-replay-under-their-rules.md): Legacy retry records replay under their own rules
- [ADR-007](ADR-007-native-vocabulary-is-generated.md): Native code gets workflow vocabulary from its owners
- [ADR-008](ADR-008-a-closed-ticket-has-nothing-left-to-do.md): A closed ticket has nothing left to do
- [ADR-009](ADR-009-process-improvement-is-one-planning-rule.md): Process improvement is one planning rule
- [ADR-010](ADR-010-planning-identifiers-are-canonical.md): Planning identifiers are canonical
- [ADR-011](ADR-011-a-gate-round-has-one-approval.md): A gate round has one approval
- [ADR-012](ADR-012-verifying-and-producing-ask-different-questions.md): Verifying a gate sequence and producing in it ask different questions
- [ADR-013](ADR-013-a-record-is-valid-by-one-check.md): A record is valid by one check
- [ADR-014](ADR-014-one-ticket-owner-identity-and-one-note-body.md): One ticket owner identity and one note body
- [ADR-015](ADR-015-files-own-one-concept.md): Files own one concept, under 500 lines
- [ADR-020](ADR-020-the-cli-leads-every-dispatch-with-its-assigned-unit.md): The CLI leads every dispatch with its assigned unit
- [ADR-019](ADR-019-an-impossible-contextual-dispatch-is-refused-at-preparation.md): An impossible contextual dispatch is refused at preparation
- [ADR-018](ADR-018-staged-proof-is-checked-once.md): Staged proof is checked once, before and after verdicts
- [ADR-021](ADR-021-a-dispatch-has-one-completion-requirement.md): A dispatch has one completion requirement
- [ADR-023](ADR-023-a-check-counts-only-when-the-factory-observed-it-run.md): A check counts only when the factory observed it run
- [ADR-016](ADR-016-a-gate-decision-has-one-review-status.md): A gate decision has one review status
- [ADR-017](ADR-017-a-rejecting-verdict-has-one-recorded-disposition.md): A rejecting verdict has one recorded disposition
- [ADR-022](ADR-022-verifying-a-retained-candidate-is-bound-at-preparation.md): Verifying a retained candidate is bound by the objective at preparation
- [ADR-024](ADR-024-a-retained-verification-follows-the-retry-budget-routes.md): A retained verification follows the retry budget's existing routes
- [ADR-025](ADR-025-proof-evidence-is-execution-output-never-authored-text.md): Proof evidence is execution output, never authored text
- [ADR-026](ADR-026-closure-accepts-the-approved-tests-committed-over-the-reviewed-revision.md): Closure accepts the approved tests committed over the reviewed revision
- [ADR-027](ADR-027-native-sessions-run-behind-a-harness-port.md): Native sessions run behind a harness port
- [ADR-028](ADR-028-native-tools-and-hooks-are-a-harness-neutral-core.md): Native tools and hooks are a harness-neutral core with one registration per harness
- [ADR-029](ADR-029-claude-code-lanes-run-the-core-in-their-mcp-server.md): A Claude Code lane runs the native core in its MCP server, and its hooks are clients of it
- [ADR-030](ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md): Each seat names its harness, and every lane starts through one entry point
- [ADR-031](ADR-031-claude-code-lanes-trace-through-claude-code-s-spans-and-their-lane-host.md): Claude Code lanes trace through Claude Code's own spans and their lane host
- [ADR-032](ADR-032-live-verification-puts-any-seat-on-either-harness.md): Live verification puts any seat on either harness
- [ADR-033](ADR-033-the-dispatching-coordinator-retires-its-own-writers.md): The dispatching coordinator retires its own writers
- [ADR-034](ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md): Reviewers have their own seats, and each pair spans two model families
- [ADR-035](ADR-035-each-review-seat-has-its-own-retry-budget.md): Each review seat has its own retry budget, and a capability reservation starts a fresh session
- [ADR-036](ADR-036-a-blocked-handoff-pairs-with-its-planning-status.md): A BLOCKED handoff pairs with its planning status, and the coordinator reconciles a released owner's stranded ticket
- [ADR-037](ADR-037-one-check-of-a-delivery-history-reads-and-verifies-each-earlier-round-once.md): One check of a delivery history reads and verifies each earlier round once
- [ADR-038](ADR-038-project-formatters-leave-the-factory-s-files-alone.md): Project formatters leave the factory's files alone
- [ADR-039](ADR-039-a-ticket-cannot-be-blocked-or-finished-with-patch-text-in-its-body.md): A ticket cannot be blocked or finished with patch text in its body
- [ADR-040](ADR-040-a-ticket-stops-where-the-review-its-work-waits-on-stops.md): A ticket stops where the review its work waits on stops, and the owner can renew that review lane
- [ADR-041](ADR-041-a-review-lane-whose-strategy-worked-takes-its-next-review-as-verified-progress.md): A review lane whose strategy worked takes its next review as verified progress
- [ADR-042](ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md): Each factory runs in its own container with its own Docker, and all of them share one Langfuse
- [ADR-043](ADR-043-an-accepted-verdict-stands-without-its-turn-settlement-once-its-reviewer-is-gone.md): An accepted verdict stands without its turn settlement once its reviewer is proven gone
- [ADR-044](ADR-044-the-factory-names-every-session-it-starts.md): The factory names every session it starts
- [ADR-045](ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md): The owner's standing permissions are a project record, and the factory asks it before it acts
- [ADR-046](ADR-046-the-owner-confirms-an-intake-once-and-the-factory-keeps-the-exact-text.md): The owner confirms an intake once, on a form, and the factory keeps the exact text they confirmed
- [ADR-047](ADR-047-a-project-enters-its-container-with-one-command-and-a-ticket-brought-there-can-start-over.md): A project enters its container with one command, and a ticket brought there can start over
- [ADR-048](ADR-048-the-owner-can-renew-any-exhausted-producer-objective.md): The owner can renew any exhausted producer objective
- [ADR-049](ADR-049-a-producer-whose-last-attempt-succeeded-takes-the-work-its-review-asks-for.md): A producer whose last attempt succeeded takes the work its review asks for
- [ADR-050](ADR-050-agents-read-a-short-view-and-the-record-keeps-everything.md): Agents read a short view, and the record keeps everything
- [ADR-051](ADR-051-a-checker-decides-what-blocks-a-review.md): A checker decides what blocks a review
- [ADR-052](ADR-052-what-a-ticket-leaves-open-gets-a-last-look-and-becomes-issues.md): What a ticket leaves open gets a last look and becomes issues
- [ADR-053](ADR-053-the-owner-can-name-a-delegate-who-answers-for-them.md): The owner can name a delegate who answers for them
- [ADR-054](ADR-054-a-ticket-session-survives-more-than-one-factory-update.md): A ticket session survives more than one factory update
