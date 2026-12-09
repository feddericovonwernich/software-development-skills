# Software Factory: round-first artifacts and reviewer continuity

Status: proposed implementation plan. Scope: Software Factory runtime, orchestration skills, and telemetry documentation. Reference run: `CCS-T-004`, `cdea843c25f99aa582e883ffd66ff7ea`. No changes to active runs, ticket state, or historical evidence are part of this plan.

## 1. Make the folder tree follow the workflow

Keep two physical roots. The planning checkout owns scheduling and factory-to-ticket handoffs. The delivery worktree owns worker dispatches, original outcomes, and evidence. The factory's run brief is the navigation entry point and links to each ticket's actual delivery root, brief, ledger, and verification report. The delivery brief links back. Keep both roots local and Git-ignored.

```text
planning-checkout/.sdlc/orchestrations/<run-id>/
├── factory/
│   ├── factory-run.md                     # run index, including delivery links
│   └── CCS-T-004/
│       ├── ticket-dispatch.md             # factory → ticket orchestrator
│       ├── question-NN.md / answer-NN.md
│       └── outcome-NN.md                  # references originals in delivery tree
└── feedback/                              # shared participant feedback; not evidence

delivery-worktree/.sdlc/orchestrations/<run-id>/
├── ticket-run.md                          # ticket state and gate index
├── review-ledger.md                       # index of round records and accepted verdicts
├── final-verification-report*.md
├── architecture/
│   ├── round-01/
│   └── round-02/
│       ├── round.md                       # why this round exists, binding, status, links
│       ├── artifact/                      # immutable artifact or source-bound reference
│       ├── evidence/                      # checks, captured results and packet references
│       ├── fixer/
│       │   └── attempt-01/
│       │       ├── dispatch.md
│       │       └── outcome.md
│       └── review/
│           ├── contextual-a/
│           │   └── attempt-01/
│           │       ├── dispatch.md
│           │       └── verdict.md
│           └── fresh-b/
│               └── attempt-01/
│                   ├── dispatch.md
│                   └── verdict.md
├── tests/
│   ├── plan/round-01/
│   └── slice-02/round-01/
├── code/…
└── documentation/…
```

Use the canonical gate identifier in metadata; directory labels are not join keys. Use a plan or slice segment only when the workflow distinguishes those scopes. Directory round numbers reflect the existing gate round recorded in the dispatch and ledger; do not reset numbering inside a slice. Add a role directory when that role actually runs (e.g. `author`, `fixer`, `review/independent` on the light path). Use an attempt directory from the first attempt onward; a retry never moves or overwrites originals. Keep existing assignment keys and bindings independent of paths. A correction round links to the previous round and original findings; an unchanged artifact or evidence file can be referenced by digest instead of copied.

`ticket-run.md` links to gate rounds and verification. Each `round.md` links to the prior round, current artifact/evidence binding, original worker outputs, and accepted assignment/attempt per seat. The ledger indexes those round records instead of duplicating their contents. Update the workflow, dispatch and outcome templates, factory handoffs, and resume readers together. Use the new layout only for new runs; continue reading existing flat runs without migrating or rewriting them. Pin the layout and delivery root at run creation. Treat an existing unversioned flat run as legacy; resume from its recorded delivery root, not the current checkout. Evidence links identify retained originals and an expected digest. Stop the affected gate for inspection if a required root or original is missing or its digest differs.

## 2. Dispatch and resume without duplicate work

Write the assignment, attempt, expected binding and verdict destination to the local run record before submitting the dispatch. Original dispatches and validated verdicts are authoritative; the round index, ledger and factory index are navigation aids, not separate approval state. On resume, reconcile the recorded attempt against its original verdict and the worker's state before sending another prompt. If a valid verdict already exists, repair the missing index entry. If acceptance of a prompt is ambiguous, stop for inspection rather than resubmit. Advance only on validated originals for the expected seats and attempts on the current binding. Apply the same principle when the factory consumes a ticket outcome. No cross-file transaction or automatic recovery protocol.

## 3. Preserve A's context and give B a clean review packet

- Reviewer A starts once per review series (run, ticket, gate, and scope such as a staged slice). Continue only on the recorded host session for that series and predecessor, with one unsettled assignment at a time. Issue a new assignment, binding and verdict path in the existing session. Give A explicit versioned references to the original findings and fix. If continuity is lost or cannot be verified, pause the contextual seat and leave the gate open. An owner-approved replacement is recorded as a restart, never as a continuation.
- Reviewer B starts a new session every round. The dispatch lists the only permitted inputs: the current scoped artifact, current requirements, current technical evidence, and the applicable lifecycle policy, all bound to the current round. Check the packet and its reachable links for embedded review history before dispatch; use clean, source-bound excerpts or stop for inspection if the packet cannot be cleaned. B may write only its assigned verdict.
- **B must never read** other rounds or their `dispatch/`, `outcomes/`, `evidence/`, or role directories; the review ledger, ticket run brief, factory records, participant feedback, prior verdicts, fixer dispatches or outcomes, fix narratives, or A's dispatch and verdict. For flat runs, the run-wide `dispatch/`, `outcomes/`, and `evidence/` trees are off limits except for any exact current input explicitly listed in B's dispatch. Do not list, glob, search, or use shell commands to explore off-list locations. Apply the same rule to linked files, attachments, and any other tool-mediated inputs. Neither reviewer receives the other seat's current verdict.
- **Boundary for this version: instructions only.** The role is directed not to access off-list content, but the runtime does not enforce isolation on the shared worktree. Record this limitation in the run and telemetry; report observed delivery or exposure separately from unknown coverage. Do not claim that the clean packet and the instructions prove absence of prior context. Filesystem and tool enforcement are outside this change.
- Both seats issue a new verdict on the same current binding. A resumed conversation does not carry forward approval. Light-path independent review remains separate.

Implementation touchpoints: `extensions/factory-trace/index.ts` (fresh launch and verified continuation), `access.ts` (assignment-scoped access policy), the installed `sdlc-herdr-orchestrator` skill (dispatch and retirement), the shared `sdlc-orchestrator` workflow and templates, and the `software-factory-orchestrator` skill (factory index and resume navigation). Apply the change in the maintained Software Factory source and regenerate the installed copy through its installer.

## 4. Make Langfuse and host transcripts joinable

- Record stable review series, pair and binding IDs; run, ticket, assignment and attempt; verified `new` or `resumed` mode and preceding assignment; and the native agent observation reference, host session ID, and assignment's dispatch-turn ID. Attribute activity using verified turn or observation links, not timestamps; leave unlinked or conflicting events unknown. Scope the worker spans and audit manifest per assignment, and finish assignment spans when execution settles. Keep execution separate from validated handoff.
- Distinguish intended inputs, observed deliveries, actual denials where available, and unknown or uncovered channels. Label B’s policy `instructions_only`; a policy classification is not an enforced denial. Join delivery events to tool/turn observations; record source kind and bound digest without exporting raw paths or content. Include unknown delivery counts and channel coverage in the comparison report.
- Update `analyzing-factory-telemetry/SKILL.md` and `sdlc-orchestrator/references/telemetry.md`: project top-level `sessionId` from the in-scope native `AGENT` observation; resolve `session://<sessionId>` locally only if authorized; validate run, ticket, assignment and attempt, and isolate the assignment's turns in reused sessions. Document missing transcripts, partial coverage, and approved targeted I/O without exposing raw responses, credentials or sensitive fields.

## 5. Acceptance checks

1. Starting with the factory run ID and ticket ID, reach the delivery root, round record, evidence and original verdict without filename search. Verify the recorded root and digest checks, and resume one flat-layout run without migrating it.
2. Run two correction rounds: A keeps the same verified session and receives the bound original findings and fix; B gets distinct new sessions. Both verdicts bind to the same current inputs within each round. Simulate an interruption after the verdict is written but before indexing; resume restores the index without dispatching again. Simulate a lost A session; acceptance pauses rather than being labeled continuous.
3. Seed a prior verdict or fix narrative in B’s packet, directly or through a link. Verify packet assembly rejects or cleans it, and verify the dispatched instructions name the permitted inputs and prohibited locations. This checks the packet and the policy, not runtime isolation.
4. From projected observations, locate the exact host turns for each assignment when both sources are available and links are unambiguous. Missing transcripts or turn links report unknown; they do not imply isolation or merge A’s assignments.
