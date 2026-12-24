# ADR-046: The owner confirms an intake once, on a form, and the factory keeps the exact text they confirmed

## Status

Proposed

## Date

2026-12-23

## Context

An intake note says what the owner wants built. It becomes `Confirmed` when the coordinator writes that word in it, together with the phrase in which the owner agreed. Nothing ties that word to the text: an agent can confirm an intake the owner never saw, or change a confirmed one, and the note looks the same.

[ADR-045](ADR-045-the-owner-s-standing-permissions-are-a-project-record-the-factory-asks.md) lets the factory merge planning pull requests and start tickets without asking, so nobody may read an intake before it is built. It closed that gap for a while with three rules that lean on the owner's own merge: a pull request with a `Confirmed` intake stays the owner's, a ticket starts from an intake that is on the planning base or whose digest its form named, and a ticket merges while that intake is unchanged there. The owner then decided:

- They confirm an intake once, through the native ask, on a form that shows the scope they are confirming. It replaces the confirmation in the conversation and is not a second question.
- The factory keeps the confirmation with the digest of the confirmed text, where no edit of the note can change it.
- Merging and starting without the owner need a confirmation in force for the text as it is.
- What the factory itself keeps in the note must not end it.

**What a form can hold was measured** on this machine on 2026-12-23, with throwaway sessions:

| Harness | Form | Result |
|---|---|---|
| OMP (GPT-6.3 Astra) | 6,180 characters | copied exactly by the model, shown whole, scrolls |
| OMP (GPT-6.3 Astra) | 17,580 characters, three intakes | copied exactly by the model, shown whole, scrolls |
| Claude Code 2.1.357 | 6,180 characters | refused by the tool: a question takes about 2,000 characters, and the owner is shown nothing |
| Claude Code 2.1.357 | 1,925 characters of plain text, 53 lines | copied exactly, shown whole, scrolls |

The shipped model map runs the coordinator on OMP; an installation can put that seat on Claude Code.

## Decision

### The owner of the decision: Intake

*Does the owner want exactly this built?* belongs to the **Intake** aggregate in Planning. Permissions keeps answering *may the factory do this without asking?*, and neither answers for the other: a confirmed intake grants nothing, and no permission confirms an intake.

### Which text counts

**Everything in the note counts except a closed list,** so that a section nobody thought of is shown and counted instead of slipping by. One pure function, `confirmed_text`, derives the text. The form shows it, the ledger keeps it, and its SHA-256 is what every consumer compares.

| Left out | Where | Why |
|---|---|---|
| `entity`, `version`, `status`, `tags`, `projectKey`, `created`, `updated`, `source` | frontmatter | the factory's status, identity and provenance |
| `Request Intake ID`, `Project Note`, `Interpretation status`, `Decomposition decision` | one line each, and only when the value has the form the vault gives it: an ID, one link, or one of the two states | identity, links, status |
| `Confirmation method`, `Replay owner (…)` | one line each | provenance; the link to a ticket that exists only later |
| `Related Notes`, `Conversation Context`, `Confirmation Evidence`, `Decomposition Proposal`, `Traceability Plan`, `Definition of Ready Checklist` | the label's line and the list under it | links, provenance, and the factory's own breakdown into tickets |

- A list ends at the first line that is neither a list item nor indented. A paragraph written after one of these lists therefore counts.
- Line endings, spaces at the end of a line and repeated blank lines do not count. Nothing else is normalised.
- The conversation's quotes, constraints and non-goals, the assumptions, the open questions, the notes and the demo contract count.
- **What is left out is scope for nobody.** The form says what it leaves out, and the reviewers of a ticket get the confirmed text instead of the note (below). So text hidden in the breakdown reaches neither the owner nor a reviewer as something the owner asked for.

### Where a confirmation is kept

An append-only ledger per project, `.git/software-factory/v1/intakes/SLUG/`, beside that of the permissions and with the same protection: all worktrees of the clone share it, no branch carries it, and the write guard refuses file tools there. It has two events:

- `confirmation`: one or more intakes, each with its ID, title and whole text, and the native approval it was verified against.
- `withdrawal`: one intake and the reason.

**The last event of an intake decides.** Its answer for a text is one of four:

| Answer | When |
|---|---|
| `confirmed` | the last event confirms exactly this text |
| `changed` | the last event confirms another text |
| `withdrawn` | the owner took it back |
| `unconfirmed` | there is no event in this clone |

So going back to an older text does not bring its confirmation back. A damaged ledger confirms nothing. The two ledgers of a project share one lock, so that one effect can hold both answers still.

### How the owner confirms

- **`intake confirm-request SLUG ID [ID ...]`** makes the form, and `--ready` makes it for every intake that a `Ready` ticket comes from and that has no confirmation in force. The note may still be a Draft: the form is how it becomes `Confirmed`. The command refuses a note that lacks what `intake validate` requires, apart from the confirmation itself, so the owner is not asked twice for a half-written scope.
- **The form shows the whole text.** When another text of that intake is in force, it shows instead the lines that change, with their surroundings, and says that the rest is as they confirmed it. The digest always covers the whole text.
- **It fits the coordinator's harness.** On OMP it is one form. On Claude Code it is plain text in pages of at most 1,900 characters, cut between lines; the command returns them in order with the two choices, and the coordinator asks them one by one. The confirmation exists only when every page was approved in that session, after the request was made. A page that is denied, missing, edited or asked twice confirms nothing.
- **Several intakes share one request** while their text stays under 16,000 characters. The command names those it left for the next one. A single intake always fits.
- **`intake confirm-apply SLUG --request SHA`** verifies the answers with the same `owner_approval` as every other form, in the scheduling owner's session, and appends the event. It refuses a request when the text of an intake or the ledger changed since. It returns the line for the note's `Confirmation Evidence`; the coordinator then sets the note to `Confirmed`, as today, which changes nothing that counts. `intake confirm-form` returns the same form again, so that the message-only customer channel admits it as it admits the permission form.
- **`intake withdraw SLUG ID --reason TEXT`** needs no form and counts at once. A mistake only causes a question.
- **A standalone run** has no coordinator and no ledger to ask. Its user confirms in the conversation, as today.

### Who asks, and what for

`intake validate` reports the answer for the note as it is, and no other command, skill or tool reads the ledger. The consumers compose that answer with facts they own:

- **Starting a ticket.** `permission check next-ticket SLUG --ticket ID`, and so `prepare-ticket` and the first reservation, say `allowed` only when the permission allows it **and** the ticket's intake in the planning checkout is `confirmed`. Otherwise the answer is `ask`, and `next` names the intake and the command that makes its form. A ticket's own grant of `next-ticket` no longer names a digest: it says that the owner wants the ticket started, and the confirmation says from which text. This replaces ADR-045's rule about the planning base.
- **The dispatch** names the intake and the digest of the confirmed text. The reservation refuses when that text is no longer the one in force. Every replacement carries it over.
- **Merging a planning pull request.** Every intake that the pull request adds or changes, and that says `Confirmed` at its head, must be `confirmed` as it stands there. Commits in between are not judged: the base keeps only the last one. An intake that goes back to Draft needs nothing, because no ticket starts from it. One that the pull request does not touch is not its concern. Removing a note stays the owner's.
- **Merging a ticket's branch.** The text its dispatches name must be the one in force: when the owner has confirmed another one or withdrawn it since, the delivery does not cover what they want now, and they decide on GitHub. A branch may carry its own source intake, as the first commit of a single ticket in the same repository does: that note is exempt from the comparison with the reviewed content when it is `confirmed` as it stands at the head. Any other `Confirmed` intake on the branch follows the rule for planning pull requests.
- **The reviewers of a ticket** compare its criteria with the confirmed text itself. `intake text RECORD --output FILE` writes the text that the ticket's dispatch names, and `round create` requires exactly that file among the requirements of the plan and final reviews, where it required the note. A criterion that asks for less than the text is a finding, as today; one that asks for something the text does not hold is now a finding too.

Before each effect the command asks again and holds the project's lock while the effect happens, as ADR-045 does for permissions: the reservation, and both merges.

### Intakes confirmed before this

They have no event, in AL and ACS as in any clone where the owner has not confirmed them, a container that a project was brought to included.

- **Tickets already started go on without a question.** Their dispatches name no confirmed text. Their reviews, replacements, recovery and closure do not ask, and their merge keeps ADR-045's rule: the intake as the dispatch names it, unchanged and on the planning base. A ticket whose dispatch names no intake stays the owner's to merge, as today.
- **A new ticket needs a confirmation.** The first refusal names `intake confirm-request SLUG --ready`: one request for all the intakes that waiting tickets come from. Starting a ticket over counts as new.
- **A merge** that changes such an intake needs it too, also when only a link changed. The alternative, trusting the base's text, would need a second answer to the same question.
- An orphan's successor does not ask, as today. When its intake has no confirmation in force, its dispatch names the note's digest, as before this record.

### The criteria remain the factory's

The factory writes the acceptance criteria of a ticket from the intake, and the owner does not confirm them. This record does not change that limit. It gives the reviewers of the ticket the exact text the owner confirmed, and asks them to report what is missing from it and what is beyond it. It cannot tell whether they compared well.

### The same limit on the permission form

A permission request for several tickets can also pass 2,000 characters: one ticket with every permission takes 1,789 and the project's 1,787. On a Claude Code coordinator `permission request` therefore refuses a longer form and says to name fewer tickets, instead of returning one that the tool will not show.

## Options not taken

- **The digest and a path on the form, with the text in a file or in the chat:** the owner would approve a number, and whoever writes the message decides what they read.
- **A short form with only the problem and the scope lines, and a digest of everything:** the requirement atoms are what gets built, and they would be confirmed unseen.
- **A list of the sections that count:** a section with another name would be built without being shown.
- **The digest of the whole file:** each new ticket and each status change would need a new confirmation. ADR-045 had to tell the coordinator to finish the breakdown before the first ticket; that rule goes away.
- **Counting the breakdown into tickets:** the factory writes it, and changes it when it adds or splits a ticket.
- **Four questions in one Claude Code ask:** fewer calls, but `owner_approval` trusts one question with one answer, for every form of the factory. Pages asked one by one leave it as it is.
- **Keeping the confirmation in the note or in a project file:** an edit or an old copy could bring it back. The permission record exists so that people can read what the factory may do; here the note already shows the text.
- **Making it a permission:** Permissions says what the factory may do, never what the owner wants.
- **Trusting what is already on the planning base for old intakes:** no question for AL and ACS, but the owner merged those pull requests without a form that showed the scope, and that is the gap this closes.
- **Letting the command write `Confirmed` in the note:** one more writer of a file the coordinator edits anyway, and no answer depends on that word.

## Decision ownership

Question: has the owner confirmed exactly this text of this intake? Evidence: the ledger, and the note's bytes at the place the effect reads them (checkout, commit or dispatch). Policy owner: Intake (`planning/model/intake.py`).

| Consumer | Before | After |
|---|---|---|
| `permission check next-ticket --ticket`, `prepare-ticket` | the planning base, or the digest a ticket's grant named | asks Intake |
| First reservation | compares the note's bytes with the dispatch | asks Intake about the text the dispatch names |
| `publish merge SLUG` | any `Confirmed` intake is the owner's | asks Intake, for the version at the head |
| `publish merge RECORD` | the note's bytes in planning and on the base | asks Intake about the text the dispatches name; the old rule only for dispatches that name none |
| `round create` | the note's bytes | the digest the dispatch names |
| `intake validate`, `schedule check` | the word `Confirmed` in the note | unchanged: they judge whether the note is ready, not who confirmed it; `validate` also reports Intake's answer |
| Skills and guides | confirm in the conversation | name the form for a factory, the conversation for a standalone run |

Tests feed the same states to every one of these surfaces and require one answer: no event; confirmed; each left-out field changed; each counted part changed, an unknown section and frontmatter key included; changed and then restored after another confirmation; withdrawn; a note that cannot be read; a damaged ledger; a dispatch of each release. Each refusal is checked to name the intake and its next step. The pages are tested on both harnesses with a page denied, missing, out of the session, edited and repeated.

## Consequences

- The owner reads the scope once, on the form, and is not asked again until it changes. A changed scope costs one form that shows the change.
- With the project's `merge` and `next-ticket`, a confirmed intake goes from the form to a merged ticket without another question. What is always the owner's stays so.
- After the update AL and ACS answer one request before their next new ticket. On a Claude Code coordinator a long intake takes several pages, about one for each 1,700 characters of text.
- A ticket can be added to an intake at any time without a new confirmation.
- A better wording of a counted line is a change too. The factory cannot tell it from a change of scope.
- **Known limits.** The content behind a link is not bound: what must hold has to be written in the intake. The factory knows that the owner approved a form that showed the text, not that they read it. A lane that can run a shell could forge the ledger, as any record of the factory. Another clone does not see a confirmation or a withdrawal made in this one. Claude Code's limit is observed behaviour: were it lower one day, its tool would refuse the page, and nothing would be confirmed.
