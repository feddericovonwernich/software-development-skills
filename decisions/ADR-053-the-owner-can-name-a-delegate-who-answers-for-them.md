# ADR-053: The owner can name a delegate who answers for them

## Status

Accepted

Adds to [ADR-045](ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md), [ADR-046](ADR-046-the-owner-confirms-an-intake-once-and-the-factory-keeps-the-exact-text.md), [ADR-048](ADR-048-the-owner-can-renew-any-exhausted-producer-objective.md), [ADR-051](ADR-051-a-checker-decides-what-blocks-a-review.md) and [ADR-052](ADR-052-what-a-ticket-leaves-open-gets-a-last-look-and-becomes-issues.md): on their forms, a person or an assistant whom the owner named can answer too.

## Date

2026-12-25

## Context

The factory asks its owner on forms: what it may do, what gets built, how a review goes on. The factory waits until somebody answers. An owner who is away for a week, or who works through an assistant, has two bad choices: let the work stand still, or let somebody pick "I approve" in their place. The second makes the record false, and the coordinator is right to refuse it.

Every form has the owner's choice and a refusal. There was no way to say "I am not the owner, and the owner lets me answer this".

## Options

**Who can answer**

- **A: Only the owner, as before.** The work waits, or the record becomes false.
- **B: Anybody at the terminal, with the name they give.** The owner decides nothing about it.
- **C: One delegate per project, whom the owner names on a form of their own.** One more ledger, and one more choice on the forms.

**What a delegate can answer**

- **D: Everything the forms ask.** Then they could also change what outlasts them, and undo what the owner took back.
- **E: Kinds that the owner lists, with some forms never among them.** More to read on the naming form.

**How the answer is given**

- **F: The delegate picks the owner's choice, and a command says afterwards who it was.** The transcript then says something else than the record.
- **G: A choice of their own, which names them.** The forms get longer while a delegation is in force.

## Decision

**C, E and G.**

- **One question has one owner.** Delegation, in Planning (`planning/model/delegation.py`), says whether an answer counts for the owner. `cli/_approval.py` asks it for every form, with one function for single forms and one for the pages of an intake. The aggregate that owns a request says only of what kind it is, or why it is the owner's alone. The guard rule `one-door-for-answers` keeps it so.
- **The owner names the delegate** on the form of `factory delegate request`: a name, the kinds of answer and an end, 7 days by default and 30 at most. It holds for the project, in every run until then. `factory delegate withdraw` ends it at once.
- **The kinds:** `ticket-permissions`, `intakes`, `review-rounds`, `items`, `leftovers`, `data-risk`, `budgets`. The naming form says each in words.
- **The forms of these kinds get a third choice**, "I am NAME, the owner's delegate: ...". The owner's choice stays as it is. Without a delegation in force the forms are as before. Some messages changed their words: where they said "the owner" and a delegate could be meant, they are neutral now.
- **An answer counts when it is recorded.** `apply` reads the delegation under the project's lock. After the end, a withdrawal or another naming it is refused (`delegation_ended`), also when the choice was picked before.
- **A naming form holds for one state of the ledger.** After a withdrawal or another naming it is stale. Without this, an old form could bring back what the owner had ended.
- **The ledger names the delegate** and the delegation. Every other text says "the owner's delegate", without the name.
- **An answer that the owner gave themselves stays** until they change it: a permission for a ticket, an item, the place of an open problem.

### What stays the owner's

- Naming a delegate, and the permissions of the whole project: both would outlast the delegation.
- What was taken back: a withdrawn permission, one that a project form ended, a limit of a ticket, a name removed from `standing-permissions.md` by hand, a withdrawn intake.
- Which checks a merge needs. A delegate can allow `merge` for a ticket only with every check that the owner approved before. They can add some.
- More than 5 more review rounds in one answer, and closing a ticket without its last look.
- That an old writer is inactive or an old delivery is over: the two inactivity forms, `recovery refresh`, `retire`, `adopt` and `reauthorize`, and `ticket restart`. The last five take the name as free text (`--authorized-by`), and no program checks it.
- New accounts, keys and live services, deletions that cannot be undone, and weaker gates. No form asks for them, but the free text of an intake or an answer can mention them. The forms, the brief and the checker's view say that a delegate's answer does not approve them.

### Where the code asked for a choice

- **`decide` needs `ticket-permissions` and `items`.** With `decide` the factory answers some review questions itself, so it would be a way around `items`.
- **An item about private data, security or lost data needs `data-risk`,** also when the delegation has `items` or `leftovers`.
- **One of them answers all pages of an intake.** Half an approval by each is an approval by nobody.
- **The owner is never refused because of a delegation.** When its ledger is damaged or the project cannot be found, the form comes without the third choice, and the result says why.
- **The name stays out of what agents read.** A checker's words can end in a public issue, and no program can find a name in them.
- **A delivery belongs to the project it was started in.** When its note is in another project, no delegate can answer for it.
- **The event that names a delegate must agree with its request.** When it does not, the ledger is damaged and no delegate's answer counts.
- **An item that a later ruling asks again is still the owner's,** once they answered it. More review rounds are not: they only add up, so a delegate may grant the next ones after the owner granted some, at most 5 in one answer.
- **A form keeps its words across releases.** An owner can have one on the screen during an update, and an answer counts only for exactly that text. So a limit of a ticket reads "you had set" also when a delegate asked for it: the record does not say who did.
- **A withdrawal does not say who made it.** So a delegate cannot restore what they withdrew themselves either.
- **On Claude Code the coordinator writes the options,** so the factory compares them with the form's. Otherwise the delegate's choice could be missing without anybody noticing.

## Consequences

- **The factory does not know who types.** It sees which choice was picked in the coordinator's session. This was so for the owner, and it is so for the delegate and for the naming form. The record says who somebody said they were.
- It cannot check that the delegate is outside the factory. It refuses the names of its own sessions, and only the coordinator's session can ask.
- It cannot read what a free text means. The people and agents who read it must see a new service or key in it.
- On Claude Code it reads the label that the tool returned for the question. That is not proof that somebody clicked it.
- A ledger is private to its clone. In another clone, or a container, the owner names the delegate again.
- An older release ignores the new fields and would show a delegate's answer as the owner's. Do not go back to one after a delegate answered.
- A form is two or three rows longer while a delegation is in force, and an intake's list of changes above the choices has less room.
- An answer has no time of its own, so nobody can check afterwards that the delegation was in force at that moment. The verifier checks that it existed, for that name and that kind.
