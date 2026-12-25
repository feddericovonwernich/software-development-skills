# Agent Dispatch

Write the body, then let the factory CLI generate the immutable dispatch and register its exact digest in the round:

```sh
factory --root "$WORKTREE" dispatch prepare "$ROUND_FILE" ROLE \
  --prerequisite "$PREREQUISITE" --assignment "$ASSIGNMENT" --attempt N --body "$BODY_FILE"
```

The command derives every frontmatter field from the round and its arguments, names the session (`writer`) and adds its own build. Never hand-write or copy these fields. Use the returned dispatch path and digest; inspect with `factory --root "$WORKTREE" dispatch inspect "$DISPATCH"` before launch.

For managed work, use only the assigned session and generation. If authority is stale, stop and report it; never recreate launch credentials or publish from another session.

## A producer's body

An author, fixer or verifier reads a task sheet built around your body. The CLI writes the rest of it: who the worker is, the worktree and scratch paths, the approved files they must not change, the paths of the approved decisions, how to finish, what to report, the feedback file and, for a checkpoint, the unit, the files it may change, its check and the later units. **Do not write any of that again**, and leave out history, digests and rules that hold for every assignment.

Give one result per assignment. Use this shape, leave out a part that has nothing to say, and put one rule on each line, never several in a paragraph:

```markdown
Result: <the one thing that exists or is proven when this is done>

Behavior:
- <criterion ID>: <one rule that can be tested, with exact names, values and error cases>

Read first:
- `<path>` at <revision>: <what the worker must take from it, or that it is out of date>

May change: <paths, or nothing. Leave it out for a checkpoint>

Effects: <each command, service or target beyond the worktree and scratch that this task may act on, with its bounds, or none>

Limits:
- <a file or effect this task could plausibly touch and must not; the operating limits of the current stage that apply>

Check: `<command>`. <What passing looks like now. For behavior that does not exist yet, the failure you expect.>

Not now: <nearby work that a later assignment owns>
```

- **Give a check that runs in this project**, from its own scripts or the approved plan, not one you expect it to have.
- **Say what counts as finished now.** A test of missing behavior is finished when it fails at that behavior; say which failure you expect. If the code itself is absent by approved staging, say so, and ask for the evidence and the later run plan that the [test matrix](test-matrix.md) requires.
- **A recheck asks for a fresh run**, not for the behavior again.
- **Say what may change**, unless the assignment is a checkpoint. For code or final work without steps, pass the same paths as `--write-scope` too, so that the factory enforces them. The command refuses that option for every other producer, whose limit is only what you write here.
- **Limit only what this task could break.** A test of one function needs no line about deployments, credentials or later tickets.
- **A command is not permission.** Name under `Effects` what the task may act on outside the worktree, and any approved replay it relies on. Otherwise write `none`.
- **Name only what must be read, by a path you have checked.** Summarize the rules you must apply as coordinator instead of passing them on. Always supply the originals and bindings that the workflow requires for this role, and name every one the worker must read, however many they are. The sheet lists the approved decisions, not which ones matter. Point tests to the approved architecture handoff and living docs, code work to those and to the approved test matrix, its baseline proof and both test verdicts, and documentation to the implementation revision.
- **A fixer needs each finding** with its location and the correction required, one per line, under `Behavior`.
- **Name the purpose** in `Result` when it is an operational verification or a harness preflight rather than functional proof.
- **An authored plan, matrix or design** names the template its document follows (see below) and the questions it must settle.
- Read the body once as the worker: can they start, and know when to stop, without asking? If two lines could disagree, fix them now.

A standalone run has no shared feedback root, so its sheet shows none: name `<run root>/feedback/<assignment>.md` in the body if friction should be recorded.

For a checkpoint, `dispatch prepare` selects the unit and returns it as `assignment`. Write the body for that unit; it never widens the unit's scope or credit.

To verify the candidate an earlier slice left, add `--verify-retained --check FILE` ([verifying a retained candidate](../../../../docs/ticket/objectives.md#verifying-a-retained-candidate)). The CLI then writes a `verify` unit that changes nothing. Do not ask the worker to edit or to "confirm" in prose: if the objective refuses the verification, prepare an ordinary implementation dispatch instead. Before preparing, `objective inspect` shows whether the objective may verify it (`verifyRetained`) and what must come first (`requires`: a recorded strategy, or the owner's reset decision).

## A reviewer's body

Ticket and acceptance criteria: `<ticket path + version; criterion IDs and required behavior>`

Objective: `<the one decision this gate and scope must make>`

Expected observation: `<technical evidence that resolves the review decision>`

Purpose: `<functional proof, operational verification, or harness preflight; for a plan or cumulative review, label its checks>`

Milestone this decision or check blocks and why: `<earliest existing milestone and concrete dependency or risk>`

Application lifecycle: `<recorded stage, core outcome, agreed operating boundaries and application lifecycle policy reference>`

Inputs: `<allowed path + exact revision or digest; why needed>`

For a fresh reviewer, include only current requirements, scoped artifact, current technical evidence, and the shared lifecycle policy with the current stage, core outcome and operating boundaries. For scope and ownership review, explicitly allowlist version-bound relevant sibling acceptance criteria and ownership as current requirements and relevant existing implementation evidence; if no siblings apply, record that determination. Use clean excerpts bound to their sources when complete files or links expose review history. Supply clean, version-bound lifecycle context without links to review history. Explicitly allowlist any clean packet files reached through links. Check links and attachments transitively; exclude orchestration indexes, earlier verdicts, findings, old dispatches, and feedback. Fresh reviewers receive identical inputs and technical evidence; omit prior verdicts and history.

Feedback: `<feedback root>/<assignment>.md`, output only, to report concrete friction with a tool or an instruction. Never read another participant's feedback.

Editable work paths: none. Required checks: `<review checks and expected evidence>`. Permitted effects: `<explicitly authorized effects and bounds, or none; a review decision grants no execution authority>`

Stop conditions: `<completion criteria, missing inputs, failed checks or boundary conflicts; record blockers in the assigned verdict>`

## Choosing an outcome template

- Architect: prepend the [common outcome body](agent-outcome.md#outcome-body) to the proposed handoff using the [existing architecture references template](../../project-architecture-design/references/templates/ticket-architecture-references.template.md). Bind the proposal and living docs to exact content; record implementation blockers, not an approved handoff.
- Test author: [test matrix](test-matrix.md).
- Implementer, fixer or documentation author: [agent outcome](agent-outcome.md).
- Checker: none. The factory writes its whole task; the body names the decision.
- Reviewer: [review verdict](review-verdict.md). Independently assess criteria and evidence and choose a verdict explicitly. Never preselect approval, copy identity, paths or hashes, or write a helper script.

If the outcome cannot be written, the handoff fails; chat does not substitute for the file. Authors and reviewers must not self-accept.
