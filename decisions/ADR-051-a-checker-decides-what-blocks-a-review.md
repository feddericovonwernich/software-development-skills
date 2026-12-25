# ADR-051: A checker decides what blocks a review

## Status

Accepted

Changes [ADR-011](ADR-011-a-gate-round-has-one-approval.md) for the rounds named below: approval still has one owner, but there it no longer means that both reviewers approve.

Changed by [ADR-052](ADR-052-what-a-ticket-leaves-open-gets-a-last-look-and-becomes-issues.md): in a delivery created since, one last look at the finished product takes the place of an end for each item at closure, and the factory files the issues. What this record says about leftovers holds for older deliveries, and where the owner lets a ticket close without that look.

## Date

2026-12-24. Changed on 2026-12-25: a gap holds a tests decision once, not once after each approval or renewal, unless private data, security or lost data is at stake.

## Context

A full gate advanced only when two reviewers approved the same work (issue #199). Reviewers look for problems, and a fresh one always finds something. One rejection, of any weight, sent the work back, and the next fresh reviewer found something else. Tickets went round after round on findings that were wrong, not proven, or real but small. The coordinator could dispute a rejection, but it judged its own work's reviewers, and only once.

The owner decided four things before the design:

- A third agent, the checker, may approve a round although a reviewer asks for changes.
- After five rounds without approval, the owner is asked.
- Nothing real is dismissed. What is not taken care of becomes a GitHub issue with its context and proof.
- Pull requests merge only on the owner's word, as before.

## Options

**Who decides what blocks**

- **A: Tell the reviewers to reject less.** A reviewer that is told so also misses more, and still nobody compares two lists.
- **B: The coordinator sorts the findings.** It wants the ticket to advance, and it dispatched the work it would judge.
- **C: A majority of three reviewers.** It counts opinions. A real problem that one reviewer found would lose.
- **D: A separate checker that sees both lists, the work and what is still open, and must give every finding a state with its reason.** It costs one more session in each round.

**Where the rule applies**

- **E: Every gate.** Architecture has no test that catches a wrong approval later. The cumulative review and the documentation review are the last look before closure.
- **F: Test plans, tests and code, before the cumulative review.** What the checker lets pass there is seen again.

**What happens with work already started**

- **G: Judge every open round by the new rule.** Old verdicts have no findings with ids, and a round would change its meaning after it was reviewed.
- **H: Write the rule in the round when it is created.** Two rules live side by side for as long as old deliveries do.

**What happens with what is left**

- **I: List it in the final report.** Nobody reads it again.
- **J: Refuse to close the ticket until each item has an end.** It adds a step to closure.

## Decision

**D, F, H and J.**

### One answer, one owner

"May this round advance, and if not, who acts next?" belongs to GateRound, inside `check_round`. It gives one of `approve`, `staff`, `check`, `outdated`, `operational`, `correct`, `ask` and `limit` (`delivery/gate/model/checked.py`). The review status, corrections, retained verification, blockage, `round create`, dispatch and closure take that answer.

Checked decisions are `tests/plan`, `tests/slice-NN`, `tests/ticket`, `code/slice-NN` and `code/ticket` on the full path of a factory run. The round carries `ruling_rule: 2` (`1` before the change of 2026-12-25). A standalone delivery stays as it was, since it has no journal and so no verified answer of its owner.

### The checker

- It has a lane of its own in the round's ledger, outside the reviewer seats, with its own prerequisite and budget, and its own entry in the model map (`reviewChecker`). It is always a fresh session, and never one that wrote, fixed, verified or reviewed that decision.
- It starts only when both verdicts are accepted and no other review of the decision is unfinished. From then on nothing more is reviewed on that round or an earlier one, so an accepted ruling can never be missing a verdict.
- **A round's checker finishes first.** While a checker is prepared and neither accepted nor settled, or the owner has answered every question of a ruling and the next ruling is missing, the decision gets no new review round and no producer work, at its limit too. This holds only while the round still binds the current approvals of the decisions before it. After a change of the architecture, for example, no lane can be prepared on it any more: a round that waits for a reviewer or its checker has then ended without approval. A new round is due, or the owner decides when none is left. The answer to a question goes to the next ruling. What the ended round's own ruling asked for besides the question still stands: the producer's task lists it, and gaps need a fixer. A checker rules only on the latest round of its decision: it is not prepared, launched or accepted on an older one. A lost checker is settled and prepared again, and so is one whose ruling can never be accepted, because its round is no longer the latest or the files it was given changed.
- It gives each finding and each item still known a state: `BLOCK`, `GAP` (a missing test), `LATER`, `WRONG`, `UNPROVEN`, `OWNER` or `CLOSED`. The factory lists what a ruling owes in its dispatch and refuses one that leaves something out, calls something wrong or closed without a place that shows it, calls it unproven without naming the check that would settle it, or puts off a problem with private data, security or lost data.
- Verdicts, rulings, the diff and the open items reach only the lanes that may see them, with digests, outside what the round binds. Reviewer B's dispatch refuses them. The reasons a fixer gave for the gaps it left go to Reviewer A and the checker in the same way, from the accepted outcome. These files are compared with their digests at the lane's launch, and when its outcome is published and accepted. After that they are not read again: a later loss cannot change what the lane had read, the outcome and the dispatch keep their own digests, and an accepted ruling cannot be retired, so a lost file would have stopped the ticket for good.

### What blocks

- A `BLOCK` and an `OWNER` item block. A `GAP` blocks once, in the first ruling a tests decision ever gets, so that all missing tests are written in one batch. An approval or a renewal starts the count of the rounds again, but makes no new first ruling. Only a gap about private data, security or lost data blocks in the first ruling after each of them too. A gap does not block when no test could show the problem, and never in a plan. A fixer then changes the tests or gives a reason for each gap it leaves, and the next ruling judges the reasons. Only a fixer takes that correction.
- A gap that an earlier gate left has two ends in a code ruling: `CLOSED` under its own id, or a `BLOCK` item that names it in `from`. A tests ruling states a plan's gap under its own id, or in the `from` of a `BLOCK` or a `GAP` item. An item that asks for nothing now would let the gap disappear.
- The review of one slice is given every gap of the plan. One that the plan puts in another slice stays a `GAP` that no test of this slice can show: it does not hold this slice, the review of its own slice is given it again, and closure names it if none covers it.
- A reviewer that reports `BLOCKED` could not review. The coordinator's disposition routes that as before.
- Five review rounds may end without approval since the decision's last approval or renewal. The owner can grant more, or answer an `OWNER` item, on the factory's native form. An `OWNER` item about how to build the confirmed scope can be answered by a decision the factory may take itself, recorded after that ruling was accepted ([ADR-045](ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md)). An answer never approves: the next ruling judges the work against it.
- The checker's claims file says in plain words which gaps hold its round. Before, its instructions tied this to the number of the round, which says nothing about earlier rulings.

### Leftovers

TicketDelivery owns that nothing is lost (`delivery/ticket/model/leftovers.py`). Closure is refused while a checked round has a finding without a ruling, a `BLOCK` or an `OWNER` item, or a `GAP`, `LATER` or `UNPROVEN` item without an end. An end is an issue read back from GitHub, a Tech Debt ticket where there is no such repository, or a question that waits for the owner. With such a question the ticket can be Done, but the factory run cannot end. Only a later ruling can say that an item is fixed or untrue. The factory writes the issue's text, with a marker that finds it again.

### Where the code asked for a choice

- **The limit counts old rounds.** Rejected rounds from before the rule count for a decision that goes on under it. Not counting them would give a decision that already failed four times five more. When five of them stand before the first checked round, the decision is at its limit, although that last round itself has no rule: status, blockage, admission and the owner's grant all say so.
- **A gap holds once in the whole life of a tests decision (changed on 2026-12-25).** At first a renewal also started the first ruling again. In two live deliveries a late finding reopened a plan or an earlier slice, and every renewed tests decision that builds on it was held again by gaps that were ruled on before or were small and new. This happened four times in two tickets. Each cost a correction and a full review of 10 to 25 minutes, and one of these corrections brought in a `BLOCK` that had not been there. The price: a gap that is found only after a renewal, also a new one that the renewed tests brought in, is written later or becomes an issue. The second consequence: a slice whose plan was rewritten gets no new first ruling, even if all its tests are new. Its missing tests get no batch, and only a `BLOCK` makes the factory write them before the code. A `BLOCK` still holds every time, the code review gets the open gap, and so does the last look.
- **A gap about private data, security or lost data is not part of this.** It holds in the first ruling after every approval and renewal, as before. There the saved round is not worth the risk. After a renewal the `data_risk` mark alone decides whether a gap holds, so a gap that wrongly lacks the mark passes there.
- **Gaps that no fixer answered before a renewal are still answered.** The next review round waits for a fixer's answer, and until the next ruling every fixer's task lists the gaps that have no reason yet. One decision says both. At first the demand and the task had rules of their own, and a round that ended without a ruling in between left a demand that no fixer could meet. A reason counts until a later accepted fixer was handed that same gap again. After one accepted answer an author may go on too.
- **Only a ruling uses up the first one.** A round that ended without one, or one from before the checker, does not. One that ended as outdated after its ruling does, and a fixer still answers its gaps.
- **Rounds of rule 1 keep their rule.** Every gap holds again after a renewal, and a renewal ends what the gaps of such a round ask for. An ordinary gap of such a round that nobody answered before the renewal does not hold the next round: it stays open for the code review and the last look. A running delivery can have opened a later round without that answer. And judged by the new rule, a round that a gap sent back would count as approved afterwards, and the factory would then refuse the corrected tests that followed, since nobody recorded a renewal of that approval. A delivery that runs takes the new rule with its next review round.
- **A new round is refused while the owner is asked**, not only at the limit. A new round would throw away the question.
- **What a ruling owes is fixed when the checker's dispatch is prepared.** A finding cannot arrive later, since the snapshot is closed. An owner's answer can, and the next ruling takes it.
- **A decision that left the route asks for no work.** An attempt of it that is still open is settled first; then nobody is asked for a correction, a ruling or an answer there, and no retry is offered. It hands its open items to the next ruling of the same gate. Without such a ruling, closure still names them.
- **A ruling remembers how many decisions the ticket had when it was accepted**, and the factory's own answer must be a later one. Counting from the opening of the round would let a decision answer a question that nobody had asked yet. A ruling without that number is answered by the owner.
- **Item ids keep the digits of the slice** (`T01-1`, `T001-1`), since `slice-01` and `slice-001` are different slices.
- **The marker of an issue names the ticket and the item, not the ruling.** So an item stated again by a later ruling finds its issue again. The end itself is bound to the ruling and has to be recorded again, which makes someone look at the issue after the change.
- **A closed issue is no end.** Someone may have closed it as fixed, and only a ruling says that.
- **A search that stopped at its page limit does not say that there is no issue.** It gives the marker to search for instead of the advice to create one.
- **The checker's retry keeps its model.** The shipped `retryUpgradeModel` for Claude Code is `claude-opus-5-6`, the checker's own model. With the older one, a stalled checker would have continued on a weaker model. As a side effect, a retry of Architecture Reviewer A now moves from Opus 5.5 to 5.6 ([ADR-034](ADR-034-reviewers-have-their-own-seats-and-each-pair-spans-two-model-families.md)).
- **`schedule release` is the end of a factory run**, and it is also how a coordinator stops before an update. `--unfinished` says that the run goes on later.
- **The owner's word for an ordinary issue is not checked by the factory yet.** The coordinator is told to ask. The standing permission for it, creation by the factory itself and the search for an equal issue come in a later change, together with a check of each leftover on the finished product.

## Results

Measured before the change with made-up cases and with copies of real reviews, on the models of the seats: 12 loops of 24 rounds in which Reviewer B stayed fresh. The gate passed in all of them. In every round that was approved, Reviewer B still asked for changes, so without the checker none would have ended there. Not measured: Reviewer A continuing one session across rounds, which the factory does and the tests did not, and the states `OWNER` and `CLOSED` in a long series. The texts that ship are the measured ones with three changes: the names of the files a dispatch really has, no next step for the code checker, since the factory names it, and one sentence that keeps `OWNER` for a question the decision cannot advance without. The sentence about a plan's gap of another slice, the one about the fixer's reasons and the closing text of a checked review were added after these measurements. So was, on 2026-12-25, what the checker of tests is told about when a gap holds. The first real ticket is to be read by a person, every `WRONG` and `UNPROVEN` item included.

## Who writes the fixes

With the shipped texts, different models wrote the fixes, all from the same first rounds of made-up projects. The result of every loop was proven by running the products and broken versions of them:

| Fixer | Loops | Rounds | Problems its fixes brought in | Fixer's output |
|---|---|---|---|---|
| gpt-6-luna, texts as they were | 12 | 36 | 15 | 120K tokens |
| gpt-6-luna, with the paragraph below | 9 | 24 (without it 29) | 9 | 83K tokens |
| gpt-6.1-terra, with it | 12 | 24 | 0 | 33K tokens |
| claude-sonnet-5-6, with it | 12 | 24 | 0 | 232K tokens |

The problems were tests that refuse a correct product: wrong counts or order, fixtures that ran out of answers, a missing import. They cost more review rounds.

- **The `worker` seat becomes `openai-codex/gpt-6.1-terra`.** It brought in no problem and wrote the least.
- **A fixer who corrects a tests or code ruling is told to go through its tests once more with a correct product in mind** (`references/checked-review/fixer-check.md`). A plan has no tests, so its fixer does not get the paragraph.
- **Reviewer B stays on Terra, so the writer and Reviewer B share a model**, and may miss the same things. Accepted, because Reviewer B is always a fresh session, Reviewer A is from another family, the checker runs on Opus, and the measured loops ended with correct results. It is to be decided again if real tickets show problems in the workers' output that Reviewer B passes and Reviewer A, the checker or a later gate finds, or if another model writes fixes as good for a similar price.

The 9 loops of gpt-6-luna with the paragraph leave out the plan cases, so their rounds compare only with the 29 of the same loops without it.

Not known: the projects were small and made up, and each loop ran once. Only fixes were measured, while the seat also writes first versions and verifies. The measured fixers could not run anything, and were also told to read their changed files in full before the paragraph, which the shipped task does not say.

## Consequences

- One agent can let a real problem pass. What stands against it: it must name a place for every "wrong", it cannot put off a data risk, the cumulative review looks at the whole ticket with two approvals, and every item it leaves is kept until it has an end.
- Every checked round costs one more session, of a strong model.
- Rounds created before the update are judged by their two verdicts forever. The code keeps both rules, and since 2026-12-25 also the two about when a gap holds.
- The model map has a new required entry. An update brings it; a map changed by hand is refused until the entry is added, as with every new seat.
- Reviewers must give findings as entries with ids. A verdict that rejects without one is refused at publication.
- A ticket with leftovers takes more steps to close, and a factory run can wait for its owner.
- Two rulings can disagree about one item. The last one of its own decision counts.
- The issue text removes the run's files, any user's home and temporary paths, and addresses of private or local hosts, from every field, also where a path is attached to an option or stands in quotes. It refuses what looks like a credential, and a path whose end is not clear, since a folder can have a space in its name and a part of the path would stay. A path outside quotes that ends in no file name is therefore often refused. Such an item stays with the owner, who writes its issue. There is no text for an item whose place the owner decides until they choose an issue. It cannot know every private detail, so a person or the coordinator reads it before it is published.
