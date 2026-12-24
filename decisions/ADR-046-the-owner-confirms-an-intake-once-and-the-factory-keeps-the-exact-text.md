# ADR-046: The owner confirms an intake once, on a form, and the factory keeps the exact text they confirmed

## Status

Accepted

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
| `entity`, `version`, `status`, `tags`, `projectKey`, `created`, `updated`, `source`, `factoryBuild`, `factorySourceRevision` | frontmatter | the factory's status, identity and provenance |
| `Request Intake ID`, `Project Note`, `Interpretation status`, `Decomposition decision` | one line each, and only with a value the vault gives it: an ID, one link, one of the two states, or the template's own placeholder | identity, links, status |
| `Confirmation method`; `Replay owner (…)` inside the demo contract | one line each | provenance; the link to a ticket that exists only later |
| `Related Notes`, `Conversation Context`, `Confirmation Evidence`, `Decomposition Proposal`, `Traceability Plan`, `Definition of Ready Checklist` | the label's line and the list under it | links, provenance, and the factory's own breakdown into tickets |

- **A label is left out only as the template writes it:** the exact label, with or without heading marks, with nothing after the colon where a list follows, and only the first time it appears. A second one, one with text after it, or one in another place counts.
- **A list has its place between the same counted sections as in the template,** so the breakdown after the demo contract is left out, and a list with one of these labels among the requirement atoms counts. A section is found as the vault finds it, at every heading level. The form is refused while one of these lists or fields, its label or the shape of the frontmatter is not as the template writes it, because the factory's next edit there would end the confirmation.
- Frontmatter that counts is shown and compared as it is written, because YAML reads several spellings as one value.
- A list ends at the first line that is neither blank, a list item nor indented. A paragraph written after one of these lists therefore counts.
- **What the scope needs has to be in the text that counts.** The form is refused when a required field is empty there, so a scope line placed under `Confirmation Evidence` is reported and not silently lost.
- Line endings, spaces at the end of a line and repeated blank lines do not count. Nothing else is normalised.
- The conversation's quotes, constraints and non-goals, the assumptions, the open questions, the notes and the demo contract count.
- **What is left out is scope for nobody.** The form says what it leaves out, and a ticket's delivery is pinned to the confirmed text, which is what its reviewers judge against (below). So text hidden in the breakdown reaches neither the owner nor a reviewer as something the owner asked for. A deferral belongs under `Scope excluded`, and the intake skill says so.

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

So going back to an older text does not bring its confirmation back. A damaged ledger confirms nothing, and a confirmation counts only with the request that the owner answered, whose text it must repeat, with an approval of each of its pages and at the place of the ledger the request was made for. The command asks this before it records one. The two ledgers of a project share one lock, so that one effect can hold both answers still.

### How the owner confirms

- **`intake confirm-request SLUG ID [ID ...]`** makes the form, and `--ready` makes it for every intake that a `Ready` ticket comes from and that has no confirmation in force. The note may still be a Draft: the form is how it becomes `Confirmed`. The command needs an allocated ID and a complete scope: the title, owner, problem, outcomes, scope included and excluded, conversation evidence, requirement atoms, and a demo contract without its replay owner. It does not ask for the breakdown, the traceability or the readiness decision, which come after the confirmation. `--ready` skips a note that lacks something and names it with what it lacks.
- **The form always shows the whole text.** When another text of that intake was confirmed before, the lines that changed since come first.
- **On OMP the change also stands right above the question.** OMP opens a form at its end, on 70% of the terminal's rows, so whatever comes first may be out of view. Each page therefore repeats every removed and added line there, under the intake and the section or item it stands in, so that a line moved from the non-goals to the scope does not look unchanged.
  - It takes at most six rows of 72 columns, counted for the widest case. With the choices, that is what OMP shows on a terminal of 80 columns and 22 rows. On a smaller one its first rows are out of view.
  - A change that does not fit is not cut. The form then says how many lines were removed and added, and that they are listed above; with several pages, that they are on one or more of them. It says the same when a line only moved or was indented otherwise in its place, because the two lines would look equal. That list leaves out empty lines and indentation, as on Claude Code, and the form says so where it matters.
  - It names the lines that changed, and not what they do to others: a new heading above an unchanged line is shown, that line is not.
  - A first confirmation has no change and shows nothing there.
  - A Claude Code page stays as it is. Its limit leaves no room to say a change twice, and in the trial below the change and the choices stood on one screen of 64 rows. A smaller terminal was not tried.
- **It fits the coordinator's harness.** On OMP a form holds up to 16,000 characters of text; on Claude Code it is plain text of at most 1,900, everything included. What does not fit goes on in further pages. A page is cut between lines, or inside a line that does not fit in one, at a space if there is one, and both pages mark the cut. Every page begins with the request's digest and its number, such as page 2 of 4, so no two are equal and none serves another request. The command returns the complete asks in order, choices and their descriptions included, and the coordinator makes them one by one.
- **The confirmation exists only when every page was approved** in that session, after the request was made. A page that is denied, missing, edited or asked twice confirms nothing, also when the page itself was approved besides: every ask that carries the request's digest is compared. On Claude Code the choices the owner saw, with their descriptions, must be exactly the ones the command returned: the adapter reports them, where today it reads only the question. On OMP they are part of the form.
- **Several intakes share one request** while their text stays under 16,000 characters. The command names those it left for the next one.
- **`intake confirm-apply SLUG --request SHA`** verifies the answers with the same `owner_approval` as every other form, in the scheduling owner's session, and appends the event. It refuses a request when the text of an intake or the ledger changed since. A repeat after the event was written returns that event and changes nothing. It returns the line for the note's `Confirmation Evidence`; the coordinator then sets the note to `Confirmed`, as today, which changes nothing that counts. `intake confirm-form` returns the same form again, so that the message-only customer channel admits it as it admits the permission form.
- **`intake withdraw SLUG ID --reason TEXT`** needs no form and counts at once. A mistake only causes a question.
- **A standalone run** has no coordinator and no ledger to ask. Its user confirms in the conversation, as today.

### What a ticket is built from

**A factory delivery does no work until it is pinned to a confirmed text.** `run init` already pins the ticket's requirements in the brief. For a factory's ticket the brief now also names the source intake, and `run init` asks Intake about it in the planning checkout. When the answer is `confirmed`, it writes that text as a file of the delivery, named by its digest, and then the brief with the file and the digest. That pin is the one record of what the ticket was built from.

- **Without a confirmation the brief says that the intake is pending,** and `run route`, `round create`, `decision record` and the ticket's move to `In Progress` are refused. That move also needs the brief itself, once the delivery has a locator. All production and every review hang from a round, so nothing is built. Questions, inspection and blocking go on working. The command says what the coordinator has to do; the ticket owner asks it with `question create`, and once the owner has confirmed, `run pin-intake RECORD` pins the text and reads the ticket's requirements afresh, because no route or round rests on them yet. Until then only the ticket itself has to be the pinned one, so a correction that also names another replay owner stops neither the pin nor a replacement. Only the active ticket owner pins, and not after its handoff.
- **A "no" of the owner ends the ticket like any other missing decision:** the ticket owner blocks it with `block-ticket --decision`, as for every blocker before the start. The brief exists, so the handoff, a later replacement and the recovery of a lost session work as they do today.
- **Every new delivery needs the pin,** whoever starts it: a first launch, a ticket started over, an orphan's successor, or `run init` by hand. A replacement keeps the pin of its brief and asks nothing; when that brief is still pending, the replacement pins once it has taken over.
- **A pin is never changed.** A brief says in so many words whether its intake is pending or pinned, and one from before says neither. A text file without a pin, left by an interruption, means nothing, and a repeat may pin a newer confirmed text.
- **It is the intake that the dispatch names,** by its ID. A ticket whose link now leads to another intake is refused, also when that one is confirmed: the owner allowed this start, and not another. The next step is to put the link back; another intake is another ticket. Only a dispatch from a release that named no intake takes the one the ticket links to. `run init` is refused while the planning checkout has no note for the ticket, or neither its dispatch nor its intake names one of this project: such a brief could be neither pinned nor handed over. A start by hand, without an assignment, is refused until the owner confirms, because only an assigned owner can pin later. The coordinator restores the note, and the same command goes on.
- **The dispatch no longer names a digest,** only that ID. An intake that the owner corrects between the preparation and the pin therefore strands nothing: the ticket starts from the text in force at that moment. The dispatch's own words may be older; the pinned text is what counts.

### Who asks, and what for

`intake validate` reports the answer for the note as it is, and no other command, skill or tool reads the ledger. The consumers compose that answer with facts they own:

- **Starting a ticket.** `permission check next-ticket SLUG --ticket ID`, and so `prepare-ticket`, say `allowed` only when the permission allows it **and** the ticket's intake in the planning checkout is `confirmed`. Otherwise the answer is `ask`, and `next` names the intake and the command that makes its form. The first reservation asks again and compares the ID with the dispatch, so that no lane is launched in vain, and the pin asks last. This replaces ADR-045's rule about the planning base.
- **An orphan's successor** needs no permission to start, as today, because the owner decided to adopt it. Its intake must be confirmed like that of any other new delivery. The adoption pins the ticket's note and the project's by their bytes, as today, but names the intake only by its ID. Which text of it counts is Intake's answer, so a corrected intake, or the line that records its confirmation, no longer makes the adoption stale. An adoption from before pinned the bytes of the note. It also pinned those of the ticket's note, and while these are unchanged, so is the link to the intake. So the intake's own bytes no longer count, and the successor takes a corrected text too. That gives it nothing: it needs the owner's confirmation of the text, which is more than the adoption ever asked.
- **A ticket's own grant** of `next-ticket` holds for the intake its form named, by ID. A grant from before this record also named a digest, and keeps to it. A grant holds only while everything it names is still so.
- **Merging a planning pull request.** Every intake that the pull request adds or changes, and that says `Confirmed` at its head, must be `confirmed` as it stands there. Commits in between are not judged: the base keeps only the last one. An intake that goes back to Draft needs nothing, because no ticket starts from it. One that the pull request does not touch is not its concern. Removing a note stays the owner's.
- **Merging a ticket's branch.** The text its brief pins must be the one in force. When the owner has confirmed another one or withdrawn it since, the delivery does not cover what they want now, and they decide on GitHub.
- **A ticket's branch that carries its own source intake,** as the first commit of a single ticket in the same repository does, may merge with it. That note is exempt from the comparison with the reviewed content when its text at the head is the pinned one, the note it replaces is of the same intake, and the base still holds the note that the branch left, or the same text already. Just before the merge the command checks that the base has not moved since it judged this. The exemption does not ask whether the text is still in force: that is asked about the ticket being merged, and not about a dependency that was merged with its intake before. Otherwise GitHub could join two versions into a third that nobody confirmed. Any other intake that the branch changes and that is `Confirmed` where the branch left the base, on the base now or at the head stays the owner's, as today, whatever its confirmation says: it belongs in a planning pull request.
- **The reviewers of a ticket** compare its criteria with the pinned text. `round create` requires that file among the requirements of the plan and final reviews, where it required the note. A criterion that asks for less than the text is a finding, as today; one that asks for something the text does not hold is now a finding too.

Before each effect the command asks again and holds the project's lock while the effect happens, as ADR-045 does for permissions: the reservation, the pin, and both merges. The lock exists also in a project that never recorded a permission.

### Intakes confirmed before this

They have no event, in AL and ACS as in any clone where the owner has not confirmed them, a container that a project was brought to included.

- **Tickets already started go on without a question.** Their brief exists and pins no intake text. Their reviews, replacements and closure do not ask, and their review inputs stay what they were.
- **Their merge** compares the text, not the bytes. The dispatch of such a ticket names the digest of the note; Git holds that version, because a launch requires the note to be committed, and `confirmed_text` derives its text.
  - The owner has confirmed that text since: it merges.
  - There is no event for the intake here: it merges when the planning base holds that same text, which is ADR-045's rule.
  - The last event is another text or a withdrawal: the owner decides on GitHub.
  - The dispatch names no intake, or Git does not hold the version: the owner decides, as today.
- **A new delivery needs a confirmation.** The first refusal names `intake confirm-request SLUG --ready`: one request for all the intakes that waiting tickets come from. This includes a ticket that was prepared or launched but has no brief when the factory is updated; its dispatch stays as it was written.
- **A planning merge** that changes such an intake needs it too, also when only a link changed; `next` names the form, and that the owner can merge it on GitHub instead. The alternative, trusting the base's text, would need a second answer to the same question.

### The criteria remain the factory's

The factory writes the acceptance criteria of a ticket from the intake, and the owner does not confirm them. This record does not change that limit. It gives the reviewers of the ticket the exact text the owner confirmed, and asks them to report what is missing from it and what is beyond it. It cannot tell whether they compared well.

## What the live trial showed

On 2026-12-24 the owner answered the real forms in a throwaway project, with one coordinator on OMP 19.8.12 and one on Claude Code 2.1.357. The Claude Code session ran in `auto` mode, which is not how the factory starts it.

- **The rules held on both.** The coordinators passed the forms on unchanged, two pages on Claude Code included. The ledger kept the exact text. Status and evidence line brought no new question on either, nor did participants and links on OMP. A changed line made the answer `changed`. On OMP `prepare-ticket` was refused until the owner confirmed the new text, and then published the dispatch; on Claude Code no ticket was prepared.
- **The owner confirmed a changed intake on OMP without seeing what had changed.** The changed lines stood only at the top, and the form opened at the choices. The owner had not scrolled. That is why the change now also stands above the question. How that looks was checked on the real OMP at 80 by 24 and 80 by 22, with invented forms that nobody answered.
- **As the factory starts it, a Claude Code coordinator could not show the form.** Its launcher uses `--permission-mode dontAsk` ([ADR-030](ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)), and there Claude Code refuses `AskUserQuestion` although the allow list names it. Nothing was confirmed, and the coordinator stopped and said why. In `auto` mode the forms appeared and no command of the factory was refused. This record does not change the launcher. Until that is decided, a Claude Code coordinator cannot ask the owner for a confirmation.

## Options not taken

- **Only the change at the end, and no longer at the top:** the reader of the whole text would meet it without knowing what is new.
- **Asking OMP to open the form at its top:** a form cannot say where it opens, and the choices would then be out of view.
- **The digest and a path on the form, with the text in a file or in the chat:** the owner would approve a number, and whoever writes the message decides what they read.
- **A short form with only the problem and the scope lines, and a digest of everything:** the requirement atoms are what gets built, and they would be confirmed unseen.
- **A list of the sections that count:** a section with another name would be built without being shown.
- **The digest of the whole file:** each new ticket and each status change would need a new confirmation. ADR-045 had to tell the coordinator to finish the breakdown before the first ticket; that rule goes away.
- **Refusing `run init` without a confirmation:** a launched lane would have no brief, and without one nothing can be handed off, replaced or recovered when the owner says no.
- **Pinning the text in the dispatch:** a dispatch is an immutable original that the journal pins, so a corrected intake would strand every ticket prepared before the correction. It would also leave out a delivery that is initialised by hand.
- **Letting an orphan's successor start from the note as it is:** a changed or withdrawn intake would be built through recovery.
- **A form with only the changed lines:** shorter, but a line moved from the non-goals to the scope looks the same without its section.
- **Counting the breakdown into tickets:** the factory writes it, and changes it when it adds or splits a ticket.
- **Four questions in one Claude Code ask:** fewer calls, but `owner_approval` trusts one question with one answer, for every form of the factory. Pages asked one by one leave it as it is.
- **Keeping the confirmation in the note or in a project file:** an edit or an old copy could bring it back. The permission record exists so that people can read what the factory may do; here the note already shows the text.
- **Making it a permission:** Permissions says what the factory may do, never what the owner wants.
- **Trusting what is already on the planning base for old intakes:** no question for AL and ACS, but the owner merged those pull requests without a form that showed the scope, and that is the gap this closes.
- **Letting the command write `Confirmed` in the note:** one more writer of a file the coordinator edits anyway, and no answer depends on that word.

## Decision ownership

Question: has the owner confirmed exactly this text of this intake? Evidence: the ledger, and the note's bytes at the place the effect reads them (checkout or commit), or the text a brief pins. Policy owner: Intake (`planning/model/confirmation.py`).

| Consumer | Before | After |
|---|---|---|
| `permission check next-ticket --ticket`, `prepare-ticket` | the planning base, or the digest a ticket's grant named | asks Intake |
| First reservation | compares the note's bytes with the dispatch | asks Intake |
| `run init` of a factory's ticket, `run pin-intake` | nothing | asks Intake, and pins the text |
| `publish merge SLUG` | any `Confirmed` intake is the owner's | asks Intake, for the version at the head |
| `publish merge RECORD` | the note's bytes in planning and on the base | asks Intake about the pinned text; the planning base only for a delivery from before with no event here |
| `round create` | the note's bytes | the digest the brief pins; no round while it is pending |
| `intake validate`, `schedule check` | the word `Confirmed` in the note | unchanged: they judge whether the note is ready, not who confirmed it; `validate` also reports Intake's answer |
| Skills and guides | confirm in the conversation | name the form for a factory, the conversation for a standalone run |

The tests ask the same states of `intake validate`, the permission, the pin, both merges and, for a changed note, a withdrawal and another intake, the reservation: confirmed; a left-out field changed; a counted part, an unknown section and text after a left-out label; changed and then restored after another confirmation; withdrawn; no event; a note that cannot be read; a damaged ledger. Which text counts is tested on the rule itself, for every left-out field, place and spelling. The commands that confirm are tested on both harnesses with a page denied, missing, edited and repeated; on OMP also with answers of another session, and on Claude Code with other choices, a changed header and two questions in one ask. How a page is cut is tested on the rule, with a line longer than a page, with and without a space. The pin is tested when it is written before its brief is, and a pending delivery when it is confirmed and pinned, and when it is declined, blocked, corrected and replaced. A delivery and an adoption of an earlier release are tested with the values that release wrote, not with that release's own commands.

## Consequences

- The owner reads the scope once, on the form, and is not asked again until it changes. A changed scope costs one form that shows the change.
- With the project's `merge` and `next-ticket`, a confirmed intake goes from the form to a merged ticket without another question. What is always the owner's stays so.
- After the update AL and ACS answer one request before their next new ticket. On a Claude Code coordinator a long intake takes several pages, about one for each 1,700 characters of text.
- A ticket that starts from a corrected intake may have a dispatch and criteria written for the earlier text. Its plan reviewers get the text in force and are asked to say so.
- A ticket can be added to an intake at any time without a new confirmation.
- A better wording of a counted line is a change too. The factory cannot tell it from a change of scope.
- **Known limits.** `run init` by hand, outside a managed launch, still does not ask `next-ticket` again for an ordinary ticket. It now does ask for the confirmation; the owner left the rest for a later change. The content behind a link is not bound: what must hold has to be written in the intake. The factory knows that the owner approved a form that showed the text, not that they read it. A lane that can run a shell could forge the ledger, as any record of the factory. Another clone does not see a confirmation or a withdrawal made in this one. Claude Code's limit is observed behaviour: were it lower one day, its tool would refuse the page, and nothing would be confirmed.
