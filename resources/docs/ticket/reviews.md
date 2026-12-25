# Reviews

For the ticket orchestrator: act on a review that has not approved. Examples write `$F` for the factory CLI: `.software-factory/bin/factory` in an installation, `src/bin/factory` in a source checkout ([CLI](../factory-records.md#cli)).

## Pending reviews

`objective inspect RECORD` lists under `reviews` one entry for each gate decision whose latest review round is not approved. Each entry carries the seats and their verdicts, the approval, the staged proof `preflight`, each reviewer's own `budgets` (`prerequisite` and `retry` state; the top-level `prerequisite` and `retry` are the latest reviewer's), the `disposition` of a rejection, the contextual `route` and `next = {action, actor, canBlock, reason, command}`. Act on `next`; its `command` is the CLI call, with placeholders for what you decide, such as the assignment. `continuity delivery RECORD` reports the same `next` when the delivery is idle. `block-ticket` refuses while a review's or an objective's next action does not permit blocking, and names each one.

Each review lane, one reviewer role of one gate decision, has its own prerequisite: dispatch Reviewer A and Reviewer B under different ones, and each lane's later attempts in the decision under its own. `dispatch prepare` refuses a prerequisite another lane uses (`prerequisite_shared`) and a lane that changes prerequisite (`prerequisite_switched`). An exhausted lane is the owner's decision, a corrected artifact included. A retry reservation names a new assignment or attempt (`assignment_reused` otherwise); a strategy for a continuing contextual original names a new assignment, since its continuation cannot reuse one. An attempt whose dispatch is already settled or accepted is recorded with `retry record` before the lane is prepared again. An attempt prepared in an earlier round and still held is settled first: `next` is `reconcile` with `assignment reconcile` on that round; settle its dispatch where eligible, then `retry record` its outcome. A preparation its round never registered never launched: `retry record --disposition stalled` retires it, with `--actual-model` naming the model its preparation bound, if any (ADR-034). Only a stall retires it; a strategy or capability reservation never prepared on a key no lane runs any more retires the same way. `round create` refuses to supersede a round whose retry preparation never registered (`retry_unregistered`): replay that `dispatch prepare`, or retire it, first. A prerequisite shared before this rule keeps the lanes it has. A step is held only by the budget of the reviewer it dispatches. A lane whose halted round's strategy, capability reservation or verified progress resolved with an accepted verdict takes its next review as verified progress (`resolvedProgress` in its budget, ADR-041): `next` is its ordinary dispatching step, though its strategy is spent. Prepare it under a new assignment or attempt (`assignment_reused` otherwise). An earlier verdict recorded `resolved` after the stalls is no progress. The round's counts stay spent, so a stall after it returns the lane to the rules below. Otherwise, when a contextual Reviewer A's budget has spent its strategy and its original continues, the capability slot cannot reach it, and `next` is the owner's (`exhausted`); while its series is held, `next` is `reconcile`, and while its series cannot be walked, a strategy no other lane of its prerequisite could spend is refused (`review_held`; `retry inspect` reports `strategyHeld`). A producer's exhausted or halted budget does not hold the review, and the review's budgets do not hold the producer. Use `retry inspect RECORD PREREQUISITE` to see what a budget governs.

When `next` is the owner's `exhausted`, it names the lane (`lane = {role, prerequisite, stop}`) and `resetAction: request_reset`, unless the active route no longer has the decision or the lane's prerequisite, shared before ADR-035, governs another lane. Another seat's attempt still to settle comes first: `next` is its `reconcile`, and the owner's stop follows once its outcome is recorded. Block the ticket with the owner's decision, then the owner may renew that lane's budget as for an exhausted objective ([renew an exhausted budget](../recovery/budget.md#renew-an-exhausted-objective)). The live original reviewer is not stopped: once the ticket resumes, it continues on the same binding, and the other lane's accepted verdict stands. An objective whose next dispatch needs this decision approved first waits on it (`waitsFor`, [objectives](objectives.md)), so it does not hold the block.

A reviewer's packet ends with the obligations of its gate: what the decision weighs now and what belongs to a later gate. The designated technical artifact is labelled by its role and digest. The same bytes retained by an earlier round are the same artifact.

## Checked rounds

In a factory run, the test plan, the tests and the code of a slice or of the whole ticket are judged by a **checker** (ADR-051). Two reviewers report, the checker gives every finding a state, and its ruling alone decides whether the round advances. `round create` writes `ruling_rule: 2` in such a round. Architecture, `code/cumulative`, documentation, final and light rounds, every standalone delivery and every round without that line are judged by their verdicts, as the rest of this guide says.

`objective inspect` shows the round's one `answer` and the `next` step that follows from it:

| `answer` | What happens next |
|---|---|
| `staff` | Prepare both reviewers and accept both verdicts, whatever the first one says |
| `check` | Prepare the lane `checker` on the same round, with its own prerequisite |
| `outdated` | A decision before it changed, so the round ended without approval. Settle a lane that is still prepared on it, get the earlier decision approved, then dispatch a producer (a fixer when a ruling of the round left gaps, `fixer_required`) and open a new round. Its task lists what that ruling asked for |
| `operational` | A reviewer reported `BLOCKED`: record its [disposition](#dispose-of-a-rejecting-verdict), which routes the round |
| `correct` | Dispatch the author or fixer, and only a fixer when the ruling left gaps (`fixer_required`). Its task lists the items; then a new round, both reviews and a ruling |
| `ask` | The owner answers an `OWNER` item |
| `limit` | The decision's review rounds are used up: the owner grants more, or the ticket is blocked with that decision |
| `approve` | The round is approved, also when a reviewer asked for changes |

- **Reviewers** publish every problem, with an id, in `findings` of `factory_submit_verdict` (CLI: `artifact verdict --findings FILE`); `body` holds only the coverage list and what they checked. `REQUEST_CHANGES` needs at least one finding marked `now`, and `BLOCKED` at least one finding.
- **The checker** can be prepared only when both verdicts are accepted and no other review attempt of the decision is unfinished. From then on nothing is reviewed on that round or an earlier one; a new look needs a new round. It is always a fresh session of the seat `reviewChecker`, never someone who wrote, fixed, verified or reviewed this decision. It publishes with `factory_submit_ruling` (CLI: `artifact ruling DISPATCH --items FILE --body FILE`), and you accept the ruling like any handoff. There is one accepted ruling for a round, and one more after the owner answered its questions.
- **The checker finishes first.** No new review round and no producer work of the decision starts while its checker is prepared and neither accepted nor settled (`ruling_unfinished`), or while the owner has answered every question and the next ruling is missing (`ruling_due`), at the limit too. When a decision before it changed since, the round can get no further verdict or ruling: `next` is then `new_round`, or `limit` when no round is left. Get the earlier decision approved, let a producer check the work against it, and open the new round; its ruling takes over the owner's answers. What the round's ruling asked for besides the question still stands. Settle a lost checker and prepare the lane again. A checker of a round that is no longer the decision's latest is refused with `dispatch_stale`, and one whose files changed before its outcome was accepted with `lane_source_changed`: settle that attempt, with `--writer-inactive --digest SHA` if it published, and prepare the checker on the latest round.
- **A decision that left the route** asks for nothing but to settle an attempt that is still open. Its open items go to the next ruling of the same gate, or to closure.
- **You do not judge the findings.** `review dispose` is refused for `REQUEST_CHANGES` in a checked round. If you think a ruling is wrong, say so to the owner; never dispatch work or a review around it.

### What a ruling says

| State | Meaning | Blocks |
|---|---|---|
| `BLOCK` | a real problem that must be fixed now | yes |
| `GAP` | a missing test for an ordinary mistake | once: in the first ruling a tests decision ever gets, unless no test could show it. One about private data, security or lost data also in the first ruling after each approval or renewal |
| `OWNER` | only the owner can say what is wanted | yes, until a ruling after the answer |
| `LATER` | real, and can wait | no |
| `UNPROVEN` | claimed and not shown, with the check that would settle it | no |
| `WRONG`, `CLOSED` | not true, or fixed, with the place that shows it | no |

A ruling is refused while a finding or an item it owes has no state. After a tests ruling that gaps held, a fixer changes the tests or gives a reason for each gap it leaves (`gap_reasons` of `factory_submit_outcome`, CLI `assignment complete --gap-reasons JSON`). The next review round needs that accepted outcome (`gaps_unanswered`), and the next ruling judges the reasons.

An approval or a renewal does not make a new first ruling. A gap that does not hold its round stays open, with its id, for the code review and the last look. The checker's `claims.md` says which gaps hold its round. Until the next ruling, every fixer's task lists the gaps that held the last one and have no reason yet, also after a renewal or a round that ended without a ruling. A reason counts until a later accepted fixer was handed that same gap again. Once one fixer answered, an author may go on too. A round with `ruling_rule: 1`, from an earlier build, keeps its rule: there every gap holds again in the first ruling after each approval or renewal, and a renewal ends what its gaps ask for.

### Ask the owner

Five review rounds of a decision may end without approval since its last approval or renewal. As ticket owner, send the question to the coordinator with `question create`, naming the round and the item or the number of rounds. The coordinator asks in its own session, and presents `data.form` through the [native ask](../factory-records.md#owner-decisions-through-the-native-ask):

```sh
"$F" --root "$PLANNING" review answer-request "$RECORD" "$ROUND" --rounds 2                      # at the limit
"$F" --root "$PLANNING" review answer-request "$RECORD" "$ROUND" --item T3 --answer "$ANSWER"    # an OWNER item, in the owner's words
"$F" --root "$PLANNING" review answer-apply "$RECORD" --request "$REQUEST"
```

While [the owner's delegate](../factory-records.md#the-owners-delegate) may answer it, the form has a choice for them too, unless the owner answered the same before. Never write their name. An answer approves nothing. After every `OWNER` item is answered, prepare the checker once more on the same round. An `OWNER` item about how to build the confirmed scope can also be answered by a [decision the factory may take itself](../../skills/software-development/sdlc-orchestrator/workflow.md#decisions-the-factory-may-take-itself): record it after you accepted the ruling (an earlier one is refused), then `review answer-decide RECORD ROUND --item ID --decision N`. It is refused for an item about private data, security or lost data, and it is never the way to decide what the owner wants built.

### Leftovers

Nothing real is dropped. Closure is refused while a checked round has a finding without a ruling, or a `BLOCK` or an `OWNER` item. A `GAP`, `LATER` or `UNPROVEN` item gets one more look on the finished product, and what is still true becomes an issue. `leftover list RECORD` shows each item with its next step.

**The last look** comes when every gate is approved and such an item is open; `objective inspect` then names it as `next`.

1. `leftover look RECORD` opens a round for one checker. It is no gate, and it counts in no limit. Prepare, launch and accept that checker like the one of a [checked round](#checked-rounds); it gets a budget of its own, which the owner can renew.
2. Its ruling gives every open item a state and writes the issues for those that stay. It cannot block or ask. An item that is serious on the finished product gets `serious: true`.
3. The owner decides about each item that is serious, `UNPROVEN`, or about private data, security or lost data. Closure waits for the answer on a serious one (`invalid_closure`); the others can be answered later. While the owner has not answered, the ticket can be blocked with that question. The coordinator asks, in its own session, through the [native ask](../factory-records.md#owner-decisions-through-the-native-ask):

   ```sh
   "$F" --root "$PLANNING" review answer-request "$RECORD" --leftover T3 --goes issue
   ```

   `--goes` takes `issue`; `fix`, to correct it now; `PLACE`, where the owner keeps an item they decide about, also in another tracker; or the URL of an open issue of this repository that they say covers it. For `fix` before closure, correct the decision that owns the work and renew its gates as for any [test correction](../../skills/software-development/sdlc-orchestrator/workflow.md#test-correction-gate) or drift; after closure, first make a corrective ticket whose text holds the item's `marker` from `leftover list RECORD`, then record it: `leftover end RECORD ID --ticket ID`. It must be another ticket than this, and neither `Done` nor `Cancelled`. The ticket's handoff is refused until it is recorded, so the ticket owner hands over after that. An answer that comes after an item got its end is refused (`leftover_ended`): plan the fix as a ticket of its own.
4. Then `closure prepare` binds that last look. When the product or an open item changed since, it no longer counts, and closure asks for a new one (`leftover look`).

If the checker has no attempt left, the owner renews its budget, or lets the ticket close [item by item](#close-item-by-item): `review answer-request RECORD --without-last-look`.

**Filing** is the coordinator's, after the ticket's pull request is merged:

```sh
"$F" --root "$WORKTREE" leftover file "$RECORD" --check           # the exact texts, what each waits for, and a digest
"$F" --root "$WORKTREE" leftover file "$RECORD" --read "$DIGEST"  # you read them all: file them
```

- Read every text for private detail first: the repository may be public. If the factory refuses one, or you find such a detail, leave it with the owner. They file it in their own words and name that issue with `--goes URL`.
- It needs [`file-issues`](../factory-records.md#the-owners-standing-permissions). Without it, ask once for the ticket; the form shows the titles. The owner's answer `issue` allows exactly that item.
- **`filing_stale`:** an issue holds only a part of its items, or the repository changed. What it holds is recorded. Read what is left with `--check`, and file it in another run.
- **`leftover_issue`:** an issue has an item's marker and another text, for example because somebody edited it. Nothing is filed. Look at it, and ask the owner whether it covers the item (`--goes URL`).
- **`filing_uncertain`:** GitHub's answer was lost, or it lists too many issues to read them all. Look at the repository's newest issues. If the issue is there, run the same command again later. If it is not, add `--send-again`. Never create one by hand: `leftover text`, `find` and `end --issue` are refused for this ticket (`leftover_filed`).
- **Something else was merged** than what was closed: nothing is filed by itself. Ask the owner about each item; the form shows the text and the difference. If their merge already fixed it, record that in their words: `--goes "fixed: HOW"`. Without such a difference this answer is refused.
- **The run ends without the merge:** add `--unmerged` before `schedule release`. The texts then say that the change is not merged yet.
- **No GitHub repository with issues:** make a new Tech Debt ticket of each text, and record it for each of its items with `leftover end RECORD ID --ticket ID`.

The ticket may be `Done` before that, but `schedule release` refuses to end the factory run until each item has its end.

### Close item by item

This holds for a delivery from before the last look (its brief has no `last_look`), and where the owner let the ticket close without one. Closure is then refused until each `GAP`, `LATER` or `UNPROVEN` item has an end:

1. `leftover find RECORD ID` looks for an issue that already holds it. Always run it before you create one: an earlier creation may have worked although its answer was lost. `complete: false` means that the search stopped before the older issues: search the repository for the marker it names before you create anything.
2. `leftover text RECORD ID` returns the title and body. Read them: the issue may be public. Create the issue only with the owner's word, with this exact text, which carries the marker that finds it again. The text is refused where it holds what looks like a credential (`credential_outgoing`) or a path of a machine whose end is not clear (`path_unclear`): leave that item with the owner.
3. `leftover end RECORD ID --issue URL` reads the issue back and records it. A project whose origin is not a GitHub repository with issues records a Tech Debt ticket holding the same text with `--ticket ID`.

Without the owner's word yet, `leftover end RECORD ID --with-owner` keeps the text and the question. The ticket may then be `Done`, but `schedule release` refuses to end the factory run until each has another end. The owner decides where an `UNPROVEN` item, or one about private data, security or lost data, goes: `review answer-request RECORD --leftover ID --goes WHERE`, where `WHERE` is `issue` or the place where they keep it. Until they choose an issue, `leftover text` is refused for such an item. Only a later ruling can say that an item is fixed or not true.

## Dispose of a rejecting verdict

In a [checked round](#checked-rounds) this is only for a `BLOCKED` verdict.

A rejecting verdict stands; you record what it is about, once, beside it:

```bash
factory --root WORKTREE review dispose ROUND --assignment ID --attempt N --disposition DISPOSITION --reason TEXT [--finding REF]... [--question PATH]
```

| Disposition | When | `next` |
|---|---|---|
| `disputed_timing`, `disputed_scope` | the finding belongs to another gate or scope, on unchanged inputs | `rereview` on the same binding; with the original A live, `open_round` with A and a fresh B |
| `artifact_defect` | the artifact needs a real correction | `correct`: route the original findings to the author or fixer, then a new binding and both reviews |
| `incomplete_binding` | the binding lacks retained inputs the decision needs | `rebind` in a new round; never copy or invent evidence |
| `missing_publication` | an original was not published | `reconcile` |
| `external_hold` | an authority or owner decision holds it; `--question` links the recorded question | `ask` or `hold`, for the owner; the ticket may be blocked with the decision |

Without a disposition the rejection's `next` is `triage`, which does not permit blocking. A historical rejection without one shows the same, and closure and `gate check` never require one. Recording the same disposition again returns it; a different one is refused with `original_mismatch`.

A dispute is answered once. When the same artifact and binding are rejected again after a dispute, `next` is `adjudicate`: the owner decides, and you block with that decision. `dispatch prepare`, `dispatch reserve` and `review resolve` refuse another reviewer for it with `dispute_bound`. A corrected artifact, with a new digest, is a new decision.

## Recover a contextual review

For an unclaimed structured A assignment, `factory --root WORKTREE review resolve DISPATCH` reports the next action. `objective inspect RECORD` includes outstanding contextual seats under `reviewRecovery`, even when filtering by a different implementation prerequisite. They are the contextual `route` of the [pending reviews](#pending-reviews). A review hold does not spend implementation retries.

- `prepare`: B already approved this round and A has no pending dispatch. Prepare `contextual-a` on that round at the indicated attempt, then resolve its dispatch. Do not request inactivity confirmation or block the ticket merely because A has not been assigned.
- `open_round`: the original A is live and settled, and it must reassess a round it already reviewed. Create round `nextRound` on the same `binding`. Prepare `contextual-a` there with an assignment that is not in `excludeAssignments`; the factory keeps the original's name. Prepare a fresh `fresh-b` too: both `seats` are required. Never retire a healthy A for this, and never request a higher attempt on its own round.
- `start`, `continue`, `replace`: use the native `herdr_review_continue` tool with `dispatch` only. The installed launcher rechecks the decision when reserving. A continuation keeps the original's name; a replacement starts a new session under the lane's next name. Never modify the original.
- `wait`, `reconcile`, `hold`: wait for ongoing work or reconcile the indicated publication, identity or evidence. A hold on a dispatch names its `cause` and `required_action`. `round_order` and `assignment_reused` mean `open_round`; `writer_mismatch` and `model_mismatch` mean prepare again, which names the writer the route now needs; only `host_invalidated` means `reconcile_host`. Its `settlement.eligible` says whether `dispatch settle DISPATCH --authorized --never-launched` applies. Settle only when it is true. A claim, launch host, outcome or receipt is never eligible. Escalate contradictions to the scheduling owner with the dispatch and reason. Never launch twice, assume that a reboot proves inactivity, or use a blocked handoff to dispose of an active claim.
- `hold` because the original reviewer's *turn is not settled*: its verdict is accepted, but the lane was interrupted before it recorded the end of its turn, or is still about to. Never write the missing record. The `reason` names the next step for what is observed: wait, or have the owner verify and end the reviewer that is still there. Once it is proven gone the route is `replace`, and the accepted verdict stands. A dispatch prepared for a fresh writer then reports it; one prepared for the original writer reports `writer_mismatch`, so settle it as never launched and prepare another. Until then `dispatch prepare` and a strategy reservation for the lane answer `review_held`, since neither continuing nor replacing the reviewer is safe yet.
- `request_decision`: the scheduling owner runs `factory --root PLANNING_ROOT review inactivity-request RECORD DISPATCH`, checks the named predecessor and presents the exact `data.form` through the [native ask](../factory-records.md#owner-decisions-through-the-native-ask). Only after independent human confirmation use `review inactivity-apply RECORD DISPATCH --request SHA` in the same planning session. Resolve again. If confirmation is unavailable, name the pending decision explicitly when blocking. This attestation neither approves a review nor grants a retry. Historical evidence already covered by an applicable decision needs no duplicate approval.

`dispatch prepare` refuses, before anything is created, a contextual dispatch that no route could admit. The violation code is the cause: `round_order`, `assignment_reused`, `writer_mismatch` or `model_mismatch`. A continuation never takes a retry model: `model_mismatch` there means a capability reservation is pending for this attempt, and it starts a fresh session. An interrupted preparation resumes only on the route it was prepared for; `retry_held` names it. It also refuses with `review_held` while the contextual series is unreconciled, for example while an earlier reservation is unsettled or A's execution is open. Follow `objective inspect` or reconcile the series. Do not retry with another attempt number.

An unknown external effect still permits a blocked report, never another review launch. Publishing a ticket outcome invalidates pending inactivity requests. After blockage, reconcile the original handoff and [settle](../recovery/writers.md#reconcile-attempts) any verified never-submitted dispatch before transfer; use historical writer reconciliation on the blocked pin, not a new launch under the previous owner.

Keep Reviewer B's accepted original only for its exact candidate. A changed candidate requires a new binding and new independent reviews. A reminder after a missed publication grants no authority. After a repeated stop, reconcile the claim, release or retirement evidence, and any late publication. Only a verified, explicitly retired unpublished assignment can be replaced without a predecessor verdict. Start a fresh session, never continue the retired host or submit a verdict for a reviewer.
