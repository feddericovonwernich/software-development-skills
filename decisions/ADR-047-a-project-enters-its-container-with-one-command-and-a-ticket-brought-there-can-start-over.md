# ADR-047: A project enters its container with one command, and a ticket brought there can start over

## Status

Accepted

## Date

2026-12-23

## Context

The first two real factories in containers (ADR-042) took handwork that nobody should repeat:

1. **Getting the project in:** clone it, carry over branches that were never on GitHub (with `git bundle`), copy an ignored `.software-factory`, install the dependencies.
2. **The project's image,** made by hand twice, the same both times: Node and pnpm at the versions of `.nvmrc` and `package.json`, with checksums, and `libatomic1`, without which Node 26 does not start.
3. **Starting a ticket over** in the new clone meant finding the `Ready` version of its note in Git and restoring it by hand.
4. **`DEVELOPMENT-LOG.md` at the root** of AL, where the project's own layout guard refuses a file it does not list. Its pull request went red.
5. **`start-software-factory` run inside Herdr** ends with "nested herdr is disabled" although the factory started.
6. **AL waited 13 minutes** for an answer nobody saw. ACS also stood still with open work and no agent working, which looks the same from outside.

## Decision

### 1. `factory-sandbox bring NAME PATH`

Brings a local Git project into a running factory, at `/factory/work/FOLDER`. `create NAME --project PATH` makes the image (point 2) and the factory, and then does the same. If it fails once the factory runs, the factory stays, as after a failed login.

**It only reads the local checkout, and runs nothing of it.** A shallow, partial or bare repository and a detached checkout are refused first, from their configuration. Every Git command there runs without optional locks, lazy fetching, file-system monitor or prompts, and with each configured filter switched off, because `git status` can run one; submodules are left out of them. With the filters off, a file may be named as changed that is not. Files that Git was told not to watch (`assume-unchanged`, `skip-worktree`) are named as such. A test compares every byte before and after, on success, refusal and interruption, in a repository with linked worktrees and a filter that would leave a trace.

**What travels, named before it is copied:**

| What | How |
|---|---|
| Every local branch and tag with its whole history, and which commits were not in the remote when this checkout last saw it | a Git bundle through `docker exec`. Nothing is published, but the factory's lanes can push what is there |
| The installed factory, for each file of its manifest that Git does not track | the installer's own manifest reader and path rules: regular files, and its skill links, which are made again and never followed. The commit that travels decides what Git tracks, not the index. File modes go along, also for a tracked file, because the installer compares them before an update. A file changed locally travels changed, with the manifest as it is, and is named |
| `info/exclude` of the common Git folder, if it is a regular file | some projects ignore `.sdlc/` only there (ADR-038). If nothing ignores that folder in the factory, `bring` adds it to the clone's own `info/exclude`, because without it no run starts |

What Git tracks travels as committed, so a tracked factory file or policy with a local change is among the uncommitted files that stay. A damaged installation, or a tracked manifest that differs from the commit, is refused with what to repair. Where there is no installation, this checkout's installer runs in the factory, and gets only files that Git tracks in this checkout.

**What stays, named too, without contents:** uncommitted and untracked files of the checkout and of each linked worktree; stashes; commits that only a detached worktree holds; ignored files, and ignored folders as one name; references such as notes; submodules and LFS contents; local Git configuration and hooks; and the factory's private records, `.sdlc/` and `.git/software-factory/`.

**Work already under way never becomes ordinary work by moving.** A run started outside a container finishes there (ADR-042), and its records stay behind. The note alone does not tell: an owner's start is often not committed, and a delivery blocked before its start leaves the note `Ready`. So `bring` looks for **signs of unfinished work** in the checkout and its linked worktrees:

- a run whose coordinator has not released it;
- a delivery, in any layout the factory writes, of a ticket that is not finished;
- a ticket note `In Progress` or `Blocked`, committed or not, of a ticket that is not finished;
- a ticket that the checkout itself still holds as left behind, or restarted and without its first dispatch (point 3).

The notes and the external effects are read by the factory's own code, from this checkout. `list` has to work in containers of any version, so it has a small reader of its own; what that one cannot read plainly it shows as `unknown`.

A ticket is finished when the committed note that travels says `Done` or `Cancelled`. An old worktree still shows the status of its time, so that does not count. One that says `In Progress` or `Blocked` took the ticket up again if it was already finished at the commit where the two histories part, or if they have nothing in common, or what they have in common cannot be read. `list` accepts the end from any checkout of the project.

With any of them it refuses and names them. With `--leave-runs` the owner says that this work ends on the old side, and is not taken up there again. Then, before it publishes the project, `bring` has the brought factory note each such ticket as **left behind**, with its old branches and their commits (`factory recovery leave`). A ticket left behind does not start, whatever its note says, until `ticket restart` clears it (point 3). An installed factory too old to know this is refused, with the guide for an update with a run open as the next step.

An unresolved recovery or external effect, one whose evidence is lost or changed among them, and a record that cannot be read or says two things, are refused also with `--leave-runs`: they are resolved where they happened. `bring` looks for the signs again just before it publishes, and refuses if they changed. It cannot stop the old side, so nobody should work there meanwhile.

**In the factory:**

1. The branches and tags must be exactly the commits that were listed, or it stops: something moved meanwhile.
2. `origin` is set when its address is HTTPS, or SSH to GitHub, which becomes HTTPS because the factory's login works there. A user, password or query in it is dropped. Any other address is named and not set. Then the factory fetches, and says which branches the remote really lacks and which is its default branch, so that no run plans on it. If that fails the project is still whole, because the bundle holds every branch, and what is not known is said.
3. The branch that was checked out is checked out, and the run folder must be ignored.
4. All this happens beside the final place, and one rename that never replaces anything publishes it. An existing folder of that name is refused. An interruption leaves nothing with the project's name, and a repeat starts clean; one that comes during the rename lets it finish. A step in the container goes on after an interruption here, so each step waits for the one before it. This machine brings one project at a time, and a second command is refused.
5. **Then, as a step of its own at the final path,** the declared manager installs the dependencies from its lock file (`pnpm install --frozen-lockfile`, `npm ci`). The Node and the manager there must be the declared ones. If it fails or is cut, the command fails, says that the project is there without its dependencies, and prints the command that repeats the step.

`create --project` asks what the project itself can refuse before it makes anything, and brings the project as it saw it then: if a branch moved or another one is checked out meanwhile, it refuses, because the image was made for the other commit.

### 2. `factory-sandbox image --project PATH`

Builds an image `FROM` this checkout's with the tools the project declares, and prints its name. It reads the declarations from the commit that travels, as data; it runs nothing of the project.

| It reads | It accepts | Checked against |
|---|---|---|
| `.nvmrc` or `.node-version` (both only if they agree), else `engines.node` | an exact version, with or without `v`; or a major, or major and minor, resolved to the newest release and shown | SHA-256 in the release's `SHASUMS256.txt` on nodejs.org |
| `packageManager` in `package.json` | `pnpm@X.Y.Z`, with or without a SHA-2 hash | the declared hash, of the kind it names, and the npm registry's SHA-512 |
| | `npm@X.Y.Z` if it is the one inside that Node | that Node's checksum |
| nothing declared, and no lock file but npm's: `package-lock.json` or `npm-shrinkwrap.json` | the npm inside that Node | that Node's checksum |

- **Anything else is refused by name, with what to do:** a range, `lts/*`, Yarn, Bun as a manager, another hash, lock files of several managers, or of another than npm, without a declared one, no declared Node. Such a project can still come in with an image made by hand, `--image`; then `bring` installs its dependencies only if that image has the declared manager, and otherwise says so.
- **This machine downloads the files,** from those two addresses only: a project supplies versions, never an address or an instruction. They are checked and enter the build as its context.
- **The image's name is the digest of what was resolved:** versions, files, base image and recipe. A bare major can therefore give another image later.
- **`libatomic1` is always installed,** and the build ends by running `node` and the manager, so a library that a later Node needs makes the build fail, and not the first ticket.
- The publisher's checksum proves that the file is the one it lists, not that the publisher was not compromised.

### 3. Starting a ticket over

**`factory ticket restart SLUG ID --authorized-by OWNER --reason TEXT`** puts the ticket's note back to its last `Ready` version, and lets the ticket start again. The scheduling owner runs it, for a ticket whose earlier delivery is over:

| What is left of the earlier delivery | Note | What it needs |
|---|---|---|
| Its checkout, with the planning checkout gone | `In Progress` or `Blocked` | orphan recovery as today, up to `retired` |
| It was left behind by `bring` | `Ready`, `In Progress` or `Blocked` | `--writers-inactive --effects-cleared`: the owner states for the other place what `recovery retire` asks for an orphan. The command cannot see it, and says so |
| Nothing at all here, as in a clone made by hand | `In Progress` or `Blocked` | the same two statements |
| Anything else, a `Done` ticket among it | | refused, with the way on: `--resume-run`, orphan recovery, or the owner |

- **"Nothing at all" is strict.** No run of this checkout or of a linked worktree holds a dispatch, claim, pin, reservation or brief of the ticket, complete or cut short, in any layout the factory writes; the coordination archive does not name it; and there is no recovery. Something that cannot be read is a refusal.
- **Which version:** the newest commit of the planning branch, by first parents, that holds this note, at this path and with this ID, as `Ready`. None is a refusal: the ticket is planned again.
- **Nothing is lost.** The note must be committed as it is. The command names each section that changed since, apart from the status and the blocker notes, because a change of scope goes away too; a person decides whether it comes back.
- **It is one decision, and can be repeated.** Under a lock that all worktrees of the clone share, it checks all of this again and publishes a private record before it writes: the planning checkout, its branch and commit, and the run; the ticket; the note's digest before and after, with the commit and blob; who authorized it and why; and the recovery decision, or the mark of `bring` and the two statements. A repeat finds the old bytes and finishes, or the new ones and returns the same record; any other bytes are a refusal. The restored note can be lost before its commit; then a repeat finds the old bytes again, and restores it again.
- **It belongs to the history it was decided on.** A checkout whose branch lacks the commit of the decision can hold an older `Ready` version that the owner never looked at, so there the ticket is held, for `recovery adopt` too. Any checkout that has the commit goes on, also if the first one is gone. Where it is missing for good, as after a squash, the owner decides again with the same command, and the new record replaces the old. If an orphan was adopted meanwhile, only its successor run can do that, before the first dispatch, and then renews the adoption with `recovery reauthorize`. The adoption names the restart it was given for, and a launch refuses one given for an earlier restart.
- **The first dispatch names that record, and uses it up.** From then on that delivery goes on by the rules of any delivery: the same dispatch can be prepared again after an interruption, a reservation that may have happened is reconciled and never repeated, and an authorized replacement works. A second first dispatch is refused, and so is a repeat of the restart. If the process died before the dispatch was published, or the dispatch was lost before any launch was claimed, it used nothing up: the same run or a later one may prepare the ticket, on a history that has the decision. Scheduling, a later run and `bring` get this answer from one place. A delivery that survives in its worktree counts as well. A run whose coordinator journal is from an older release records neither reservations nor claims, so there the restart, the adoption after it and the start are refused, and a new run does them. A journal that is missing or damaged is refused at the same points. `run init` accepts the new checkout only at the chosen commit, and needs the reservation of the first dispatch, because only that asks for the permission and the new branch again. The record and the dispatch are written under one lock, so nobody takes a slow preparation for a dead one.
- **A restart is finished when its record says so,** not when the note has certain bytes: the owner may bring a section back afterwards.
- **It grants nothing else.** In order: `restart`, the owner's look at the scope, the commit, `recovery adopt` for an orphan, and the normal preparation, where Schedule and Permissions decide as always. `adopt` already needs the `Ready` note committed.

**What holds a ticket, and what lets it start.** Recovery answers this, and schedule, preparation, reservation, `ticket transition` and a standalone `run init` ask it, as they already do for an orphan:

| Evidence | Answer |
|---|---|
| Left behind, not cleared | held, whatever the note says |
| Restart recorded, note not restored yet | held. Repeating the command finishes it, also from a later run |
| Restart complete, no orphan | an ordinary start: Schedule and `next-ticket` decide. The owner's statements ended the old delivery and permit no new one |
| Orphan retired, restart complete | held until `adopt` |
| Orphan adopted | the adoption is the authority, as today |
| Restarted on a history that this checkout lacks | held here |
| First dispatch published | only that delivery goes on, by the ordinary rules |

A mark is never deleted: the restart record that names it clears it. `bring` and `list` count as unfinished work an uncleared mark, and a restart until its first dispatch exists. For `bring` they count also when the note says `Done`, because they move with the ticket; `list` leaves a finished ticket out, because nobody has to do anything. A second move then marks the ticket again, with the same old branches, so neither the hold nor the rules for the new branch and base are lost. A ticket with a delivery in this repository takes no mark: it was not left anywhere.

**The new delivery starts from a chosen commit, not from the old one's work.** For the first attempt of a restarted or recovered ticket:

- the branch must not exist, here or in the remote as last seen, at preparation and again when the launch is reserved. A remote branch is this delivery's if it is exactly where the delivery is, if it is where a push whose answer was lost would have put it, or if it has a commit that the remote was seen to have from this delivery; the factory notes each push for this, by delivery, so that a later one in the same folder and with the same branch name inherits nothing. Any other is somebody else's, also when its commits are ours, and the push is refused. Every first push, of any delivery, makes the branch only while the remote has none of that name; the remote itself checks that;
- the dispatch keeps `base` as the name of the branch it goes into, which publishing needs. It must be a branch, and one named with `refs/heads/` or `origin/` is only that one. The dispatch adds `base_revision`, a commit of that branch. The worktree is created from it, and a replacement keeps it;
- **the old delivery's own commits** are those its branches have and the base branch, as `origin` has it, lacks. A `base_revision` that contains its last own commit is refused; one that contains others is named for a person, because they can be a legitimate predecessor. An old delivery without commits of its own excludes nothing. The base cannot vouch for itself: if it holds an old last commit that the remote's default branch lacks, a person is asked, because it may be a branch of the old delivery or a copy of it, or one that others share, such as `develop`. A branch of the old delivery that `origin` does not have is refused. If no branch of `origin` was ever seen here, nothing can tell, and a person is asked. If the base branch cannot be read in the remote, or the old branches are not known, the command says so and asks a person to confirm the commit, instead of refusing it.

For every other ticket, preparing a first attempt on an existing branch that holds commits its base does not is refused too, and so is one whose base is not here to compare. A dispatch already published is not judged again by this rule.

**Not here: a delivery whose planning checkout still exists.** Both reviewers of this design found that present code assumes the contrary in several places, and that the old run could still publish its branch. It needs a decision of its own: what a retired delivery may never do again, in every command, while its history stays readable. Until then the refusal stands, and such a ticket goes on with `--resume-run`, retry or escalation.

**Prose keeps** when to restart and not resume.

### 4. The development log goes where the project says

`project.md` may name it: `developmentLog: docs/DEVELOPMENT-LOG.md`. `factory project log SLUG [--checkout PATH]` answers `{path, source}` for the checkout where the change is made, which can be another repository: `declared`; `existing`, when exactly one `DEVELOPMENT-LOG.md` is tracked there; or `undecided`. A declared or found path must be a relative Markdown path inside that repository, outside hidden folders, with no link on the way, and a place where a file can be. A bad declaration is refused, not undecided. The skills ask the command and name no path. **Prose keeps** the undecided case: read the project's rules about its structure, choose, and have the owner add the field.

The external verifier goes on exempting only a log at the root from review, for its own scenario projects. Anywhere else the log is reviewed like any file, as the workflow asks.

### 5. `start-software-factory` inside Herdr

With `HERDR_ENV=1` it does not open Herdr inside Herdr. It says that the coordinator was launched, and in which workspace and pane, and ends with success. It does not say that the coordinator is healthy: it does not know.

### 6. `factory-sandbox list` shows who waits

For each running container, the first that applies, and below the table the details:

| Shown | When |
|---|---|
| `waits for you` | Herdr reports an agent `blocked`: a native question or an approval, on either harness. Below, for each: the agent, its workspace and the last lines of its screen, or that they could not be read |
| `unknown` | Herdr, a project, a damaged repository among them, or its records could not be read in time, or no agent works and the state of one is unknown |
| `works` | an agent works. Agents in an unknown state are named beside it |
| `stands still` | no agent works, and there are signs of unfinished work, the same that `bring` looks for. It may be waiting for an answer that somebody asked for in plain text |
| `quiet` | none of these. Idle agents are named beside it, because one may have asked something before any run started |

- **Projects are found** in the folders of the factory's agents, `/factory/work` and `/factory/home`, as the models of a factory already are. One reader of the signs serves both commands.
- **It reports what is seen and decides nothing about a delivery.** Open work is read as a sign that somebody should look. What to do is still the factory's continuity check, inside.
- **It needs nothing new inside,** so it also serves the factories that already run.
- **The screen's lines** are shown without control codes and with their accents. They are few, are kept nowhere, and are what `attach` would show the same person on the same machine. `--brief` does not read them, for a shared screen or a log.

## Options not taken

- **Copy the whole folder into the container.** One step, and nothing left behind. It would also carry ignored secrets, host-built `node_modules` and worktrees whose paths do not exist there.
- **Push the unpublished branches and clone.** It publishes work that the owner kept private.
- **Bring uncommitted files or stashes.** They belong to somebody's unfinished work, and a commit made for them is a decision. The command names them.
- **Refuse to bring a project with unfinished work, without a way on.** Simpler, but the old side has no command to start a ticket over either, so the owner would be back to handwork.
- **Trust the ticket's status alone.** The same interrupted delivery would need the owner's statement in one clone and none in another, only because a status change was not committed.
- **Bring the run records and continue the run inside.** Every record names absolute paths and processes of the old place.
- **A table of known Node versions in this repository.** Reviewed checksums, but each new version would need a change here first.
- **`nvm`, `corepack` or `mise` in the image.** They choose and download at run time, without the check, in a container where lanes work.
- **Evaluate `engines` ranges.** A range does not say which version the project is tested with.
- **A restart command that also holds, preserves, retires and adopts.** Fewer steps, but the owner's decision names the exact snapshot, which exists only after `preserve`.
- **A transition to `Ready`.** `ticket transition` would then change a status without the text that made it ready.
- **Put the log in the vault for every project.** It moves the file in every installed project and ignores its structure as much as the root does.
- **Ask each installed factory what it waits for.** Its continuity check knows more, but only updated factories would answer, and it runs for a coordinator. The host reads signs that every version has.
- **Show the screen only on request.** One reviewer preferred it, for privacy. The owner asked to see for what a factory waits, on their own machine, so it is the other way round: shown, with `--brief` to leave it out.

## Decision ownership

| Decision | Owner |
|---|---|
| Is an external effect resolved? | TicketDelivery's holds, also for `bring`. The small reader of `list` decides nothing |
| May the earlier delivery still act, also when it was left behind? | TicketDelivery's recovery; for another place, the owner's statement |
| Which text is the ticket's last `Ready` version, and may it be put back? | Ticket (Planning) |
| May the restarted ticket start? | Schedule, Permissions and recovery's adoption, unchanged |
| Are this branch and this base new enough for it? | TicketDelivery, at preparation and reservation |
| Where does the log go? | Project (Planning) |
| Which files are the installation's? | the installer |
| Which versions are declared, what stays behind, what does a factory show? | the host's program, `sandboxlib`, one module each |

## Consequences

- A project with a declared Node and pnpm goes from a folder to a factory with one command and the two approvals in the browser.
- Installing the dependencies runs the project's own scripts in the container, with the factory's logins in reach, as its lanes do later.
- `bring` is for the first time. Later changes travel through GitHub as before; there is no synchronisation.
- Other tools, such as Python or a system library, still need an image by hand.
- `list` asks each running container, with a limit of a few seconds each, so it is slower than before.
- `stands still` can be right for a moment between two agents. It says what is seen, not that something is broken.
- Restarting a ticket in a factory that keeps its planning checkout still has no command.
- What the old side delivered has no accepted handoff on the new one, so the factory cannot check it as a dependency: the owner merges a ticket that depends on it (ADR-045).
