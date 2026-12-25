# ADR-052: What a ticket leaves open gets a last look and becomes issues

## Status

Accepted

Changes [ADR-051](ADR-051-a-checker-decides-what-blocks-a-review.md): for deliveries created from now on, closure asks for a last look instead of an end for each item, and the factory files the issues itself. Adds a permission to [ADR-045](ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md).

## Date

2026-12-25

## Context

Since ADR-051 a real problem that does not block a review stays open until it has an end. In the tests one decision left up to 14 such items. Three things were missing:

- **An item describes an earlier version of the work.** Later corrections may have removed the problem. An issue about it would be wrong.
- **The text was written for the next reviewer.** A stranger who reads it in the repository does not know the ticket.
- **Somebody had to create each issue by hand**, and to look for an earlier one when GitHub's answer was lost.

The owner decided: "Anything not taken care of should be filed as a GitHub issue on the repository we are working on with enough context and proof that it's a real issue." They want few issues, and useful ones.

## Options

**Who checks the items on the finished product**

- **A: Nobody.** File what the rulings say. Some issues would describe problems that no longer exist.
- **B: A separate verifier that runs the product for each item.** It is a new role with its own rules about what may be run, and many items are not worth a run.
- **C: One more checker, who reads the finished product, rules on all open items at once and writes the issues.** It runs nothing, so it can miss what only a run shows.

**What it may do**

- **D: Block, like any ruling.** A ticket whose gates are all approved could go back to work again and again.
- **E: Nothing but give states.** What is serious goes to the owner.

**When the issues are created**

- **F: At closure.** The ticket's change is not on the base branch yet, and the owner may still ask for corrections.
- **G: After the merge.** Issues then speak about what is in the repository. The factory run has to wait for that.

**What happens when GitHub's answer is lost**

- **H: Send again.** The repository can end up with the same issue twice.
- **I: Search for a marker, and send again only on somebody's word.** A person or the coordinator has to look once.

## Decision

**C, E, G and I.**

### The last look

- When every gate is approved and a `GAP`, `LATER` or `UNPROVEN` item is open, `leftover look RECORD` opens a round `last-look/ticket` for one checker: the seat `reviewChecker`, a fresh session, a prerequisite and budget of its own. It is no gate, it counts in no limit and approves nothing.
- It gives every open item a state. `CLOSED` and `WRONG` need the quoted line that makes the problem impossible, and for a gap the quoted test. "I could not show it" is `UNPROVEN`. A gap whose mistake is really in the product becomes `LATER`. The mark for private data, security or lost data stays on an item that stays.
- It cannot give `BLOCK` or `OWNER`. An item that is serious on the finished product gets `serious: true`. The owner then says whether it is fixed now, becomes an issue or goes to a place of their own. Closure waits for that answer, and the ticket can stop with the question. "Fix it now" is the owner's word for an ordinary correction of the decision that owns the work. Once the closure is made it means a corrective ticket, whose ID is the item's end; the handoff waits for that. An answer that was asked for before the item got its end, and is given after it, is refused: it would change nothing, and the owner would think it did.
- It writes the issues for the items that stay. Items with one cause or one fix share an issue, and so do small unrelated ones. An item the owner decides about is alone. The ruling is refused unless every item that stays is in exactly one issue.
- **It counts while the product and the open items are the ones it ruled on.** GateRound owns that question (`delivery/gate/model/last_look.py`). The product is what closure compares: the tests, the code and the documents of the current approvals. After a change it counts for nothing, and a new one is made. Closure binds the last look in its manifest. From then on that one counts, whatever happens to the checkout.
- `open_items` stays the only answer to "what state has this item": it takes the last look that counts as each item's latest statement.

### Filing

TicketDelivery owns which issue may be filed, its text and what it ends (`delivery/ticket/model/filing.py`). `leftover file RECORD` does it after the pull request is merged.

- `--check` prints the exact texts and one digest over the texts, the repository and the merge. The coordinator reads them for private details and files with `--read DIGEST`. The screen of ADR-051 refuses besides. A text it refuses goes to the owner, who files it in their own words and names the issue (`review answer-request --leftover ID --goes URL`).
- **The permission `file-issues`** (ADR-045) allows it, for a project or a ticket. It covers only items the owner need not decide about. The grant keeps the repository and whether it was public. For another repository, or one that has become public, the owner is asked again. An owner's answer `issue` keeps the same two facts and allows exactly that item.
- **One creation at a time**, holding the ticket and the permission: search the issues created since this delivery began for the items' markers; note that a request leaves; create; read the issue back; record the end. An issue ends exactly the items whose whole section, marker included, it holds. When it does not hold all of them, the command stops there: what is left has another text, which is read before it is filed in the next run. An issue that has an item's marker and another text stops it too, and the owner can name that issue. The repository and whether it is public are asked last, after the search. GitHub can still change in the moment between that answer and the request.
- **When the answer is lost**, the factory searches once more. If the issue is not there, the result is `filing_uncertain`, and nothing is sent again by itself. `--send-again` is the word of a coordinator who looked at the repository, and it searches first too. GitHub's own refusal needs no such word.
- **When something else was merged than what was closed**, no issue is filed by itself. The owner sees each text and the difference on the form and confirms it for that merge, or says in their own words that the merge fixed the item (`fixed: HOW`). That word names the merge and ends the item without an issue. An issue for the rest of a group keeps the words written for all of it, so it begins with the titles that are already settled. Without such a difference it is refused: then only a ruling says that something is fixed.
- **What the base brought meanwhile is no such difference.** The merge can hold changes of others that no review of this ticket saw. Asking the owner after each of these would ask nearly always. So the issue names the commit that was reviewed and, apart from it, the one that merged it.
- **When the run ends without the merge**, `--unmerged` files first, and the texts say that the change is not merged yet.
- The ticket can be Done while items have no end. The factory run cannot end before each has one.
- Without a GitHub repository with issues, the same texts become Tech Debt tickets. A ticket that ends an item is never the one that left it, and is neither Done nor Cancelled at that time.
- **It is the only way to file for such a delivery**, also before the last look. Filing by hand would give an issue that the last look does not know.

### Which deliveries

`run init` writes the rule and the time into the brief of a new delivery of a factory run. Deliveries without it close as ADR-051 says, item by item. So does one whose checker has no attempt left, if the owner says so on the form (`review answer-request RECORD --without-last-look`) instead of renewing the budget. That answer holds for the whole delivery.

### Where the code asked for a choice

- **The last look is a round in the ticket's brief, without a review manifest.** So budgets, session names, handover and recovery hold for its checker as they are, and no gate, limit or approval reads it. It binds the inputs of the final decision.
- **A round after closure reopens a ticket**, so `leftover look` is refused once closure has bound one.
- **The marker names the delivery too.** A ticket that starts over ([ADR-047](ADR-047-a-project-enters-its-container-with-one-command-and-a-ticket-brought-there-can-start-over.md)) never takes an issue of its earlier delivery for its own. If it had filed issues before, the same problem can be filed a second time. This is rare, easy to see and easy to close.
- **An issue that somebody closed meanwhile still counts as filed.** The factory files a problem; it does not guard what people do with the issue. An issue that the owner names must be open.
- **A missing test cannot be serious**, since the product does not have the mistake. If it has, the item is `LATER`.
- **Steps, expected and actual are required only for an issue about one `LATER` item.** A list of small ones and a missing test have none in common.
- **For a project, `file-issues` holds for the repository of the planning checkout.** Where the product lives in another one, the owner allows it for the ticket.
- **A last look does not say whether a test could show a gap** (`untestable`). Only a tests round needs that. In the first measurement every checker set it on an unproven item, and each of these good rulings would have been refused.
- **A run outside the factory keeps the old way**, since it has no verified answer of its owner.

## Consequences

- A ticket with leftovers costs one more session of a strong model.
- One checker can misjudge an item, and nobody checks it. What stands against it: it must quote the line that ends an item, it cannot take off the mark for private data, and a doubt stays open.
- It runs nothing. An issue says what the code shows, not what a run showed.
- A factory run waits for the merge of its tickets, or files before it. An owner who merges late has a run that stays open longer.
- The repository's owner sees issues written by the factory under their own GitHub login.
- The factory cannot know every private detail. The coordinator reads the texts, and the digest shows that they were the ones filed, not that they were read well.
- With more than three thousand issues and pull requests since the delivery began, the search cannot reach its start. Then nothing is filed without `--send-again`.
- The text of the last look was measured with one made-up case, on `claude-opus-5-6` (`last_look.py` of the [instruction-evals](../.agent/skills/instruction-evals/SKILL.md)). In six runs every item got the right state and the issues were good. Then the question about `untestable` went away, and one sentence was added: the issue also prints the texts of its items. Six runs with that text were all right too, private details included. One case is little: read the first real issues.
