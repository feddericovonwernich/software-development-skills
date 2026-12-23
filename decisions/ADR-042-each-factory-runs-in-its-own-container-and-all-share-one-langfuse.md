# ADR-042: Each factory runs in its own container with its own Docker, and all of them share one Langfuse

## Status

Proposed

The identity rule and the coordinator's lock in [A restarted container](#a-restarted-container) change recovery, so they need an independent [decision ownership review](../.agent/skills/decision-ownership-review/SKILL.md) before this record is accepted. The container runtime is accepted only once the pilot passes ([Before acceptance](#before-acceptance)).

## Date

2026-12-22

## Context

A factory runs directly on its operator's machine. Every factory there shares one Herdr server, one home directory with its logins, one Docker daemon and one Langfuse project. Herdr workspaces and Git worktrees are not sandboxes: a lane working on one repository can read another repository, its credentials and its traces.

The owner wants several factories at once, each on its own repository, isolated from the others, and wants to connect to each one. The owner decided three things: factories run in containers, not virtual machines; they share one Langfuse; and the projects' tests need Docker.

What the factory assumes today:

- **Startup.** `start-software-factory` requires a Docker daemon, starts Langfuse with Compose, creates its credentials, starts the factory and ends attached to Herdr.
- **Telemetry address.** `http://localhost:3037` is written in `start-software-factory`, both lane launchers, `runtime/_telemetry.py` and the external verifier. The launchers refuse any other address, so full prompts and source code only ever go to the local machine.
- **Process identity.** A reviewer's host records its PID, start time and scope, `<boot id>/<PID namespace>`. `process` (`runtime/_herdr.py`) answers `different_boot` for another boot and `unknown` for another namespace on the same boot. `classify_writer` holds a writer whose process is `unknown`. Containers share the host's boot id, and each start of a container gets a new PID namespace, whose number is often the one the ended namespace had.

What the tools do, from their documentation, source and issue trackers; the pull request records what the pilot has confirmed so far:

- **Herdr** attaches over SSH (`herdr --remote`). From 0.9.0 it shows several saved SSH machines in one window (`herdr machine`); the host where this was designed has 0.8.2. By default it resumes agents itself after a server restart, with the harness's own command and not the factory's lane launcher. With that turned off, a restored pane runs only a shell but still reports its ended session, so `locate` answers `unknown` for it, not `missing`.
- **Langfuse 4.0.0** creates the organization, project and keys named by `LANGFUSE_INIT_*` when they are missing, and does not change an existing organization or project (`web/src/initialize.ts`). A public key that already belongs to another project is moved, so each project needs its own generated keys. Its API to create projects needs an Enterprise license. A project's keys both write and read that project.
- **Sysbox 0.7.2** runs Docker inside an unprivileged container whose root is an unprivileged user of the host. It supports Ubuntu 24.04. With Docker 29.5 or later it needs `"features": {"time-namespaces": false}` in the host's `daemon.json` (nestybox/sysbox#1011). An inner Docker on the containerd snapshotter loses its data when the outer container is recreated; users there report that `overlay2` does not (nestybox/sysbox#1021).
- **OMP 19.8.9** has a gateway (`omp auth-gateway`) that makes the model calls with the host's login. A client names it in `models.yml` with `transport: pi-native` and keeps the provider and model names. Each client has its own token, limited to a list of models, and never receives a provider credential. OMP's broker, which the gateway needs, instead hands its clients working access tokens for every stored login.
- **Claude Code 2.1.354** has `claude setup-token`, which creates a token for one year once the owner approves it in the browser. It prints the token and does not save it; `CLAUDE_CODE_OAUTH_TOKEN` supplies it to a session. Anthropic's documentation says not to copy the login file between machines.
- **Docker's own images for Docker in Docker** need `--privileged`, the rootless one included.

## Options

**Docker for the tests**

- **A: Mount the host's Docker socket.** Simple, but whoever holds the socket is root on the host. It ends the isolation this record is for.
- **B: A privileged Docker-in-Docker container per factory.** Nothing to install, but a privileged container can take over the host, so the boundary is only apparent.
- **C: Rootless Docker inside an ordinary container.** The supported image is privileged too. Without that it needs seccomp, AppArmor and mount masks relaxed by hand, and rootless Docker limits networking and resource control.
- **D: The factory's container runs on Sysbox, with its own Docker daemon inside.** Unprivileged on the host. It adds a host runtime that must keep up with Docker and the kernel, and a change to the host's Docker configuration.
- **E: The factory's container runs on Kata, a virtual machine behind the container interface.** The strongest boundary. It costs memory per factory, and Docker inside it is documented mostly by third parties, with storage problems.

**Telemetry**

- **F: One Langfuse project for all factories, told apart by metadata.** Any factory's key would read every other factory's prompts and code.
- **G: One project per factory.**
- **H: Make the address configurable.** Five places change, and a wrong value sends full content elsewhere.
- **I: Keep `localhost:3037` and forward it from inside the container.**

**Recognizing a dead process after a restart**

- **J: Treat any other PID namespace as ended.** Wrong: a live process in a nested namespace, or in another container, has another namespace too.
- **K: Ask the owner after every restart.** Safe, but every restart needs a person for a fact the machine can prove.
- **L: Give each start of a container an identity, start one only after the previous one ended, and treat an earlier start as an earlier boot.**

**Logins**

- **M: Log in by hand inside each factory.** Every new factory needs the owner twice, and OMP's full login sits where its lanes can read it.
- **N: Copy or mount the host's login files.** Any lane could take the owner's whole account, and copies that renew the same login can invalidate each other.
- **O: Connect each factory to OMP's broker.** One login, but a factory would receive access tokens for every account in it.
- **P: Send OMP through a gateway on the host, and give each factory its own Claude Code token.** The host keeps OMP's login. Claude Code has no such gateway, and one of our own would handle the owner's Claude login on others' behalf, which Anthropic's terms do not clearly allow.

## Decision

**D, G with I, L, and P.** E is the replacement if the pilot rejects D. Only [the restart rule](#a-restarted-container) would change with it: each Kata virtual machine has its own boot id, so an earlier start already reads as another boot, and what E must prove is that two of them never run on one volume.

### One container per factory

- **`factory-sandbox`** is a host program in `src/sandbox/` that runs from a checkout of this repository and is never installed: updaters already installed copy everything in `src/bin/`. It creates, attaches to, lists, backs up and removes factories. Only it and `software-factory-langfuse`, which joins Langfuse to their networks, talk to the host's Docker about them. Removing a factory's data is a separate action, `delete`, never part of stopping it, and asks the operator to type the factory's name.
- **The image** holds third-party tools: Herdr, OMP, Claude Code, Bun, Docker and `gh` at fixed versions, and Git and Python from a fixed Ubuntu release. A project extends it with its own toolchain. It never holds the factory: that stays installed in the project's clone, so the installer and updater remain its only owner. The image's definition lives in `src/sandbox/`, also never installed.
- **One data volume per factory** holds the clone, the ticket worktrees and the home directory with its logins and state. Nothing of the host's file system is mounted. Work leaves through Git.
- **Docker's data is a cache** in a second volume, on `overlay2`. It is not backed up and may be discarded.
- **Docker runs in the factory's container**, not beside it, because tests mount paths from the clone and reach their services on `localhost`. The container's memory, CPU and process limits therefore cover the tests' containers too.
- **Each factory has its own network.** Only Langfuse's web service joins them all, so factories reach neither each other nor Langfuse's databases.
- **The operator connects by SSH** to a port published on the host's `127.0.0.1`, with a key that only factories accept. `factory-sandbox attach` runs the container's own Herdr over that connection, with none of the operator's SSH settings and the host key that Docker shows. `herdr --remote` takes its key and port only from the operator's `~/.ssh/config`, which the program does not edit, and offers to install its own version in the container when the two differ. A saved machine remains the operator's choice.
- **The image gives each start a private `XDG_RUNTIME_DIR`** under `/run`, owned by the factory's user. Claude Code lanes put their sockets there. Without it they fall back to a directory under the home, whose socket path can be longer than Linux accepts, and then no Claude Code lane starts.
- **Herdr's own resume is off** in the image (`resume_agents_on_restore = false`): a lane starts only through `software-factory-lane` ([ADR-030](ADR-030-each-seat-names-its-harness-and-every-lane-starts-through-one-entry-point.md)).
- **Each start of the container closes the restored panes that are not plain shells** (those `shell_only` rejects). It does so after taking the lock and writing its identity, once Herdr's server runs. Nobody can connect and no factory starts until it is done, and if a pane cannot be closed the container exits. Each workspace with such a pane first gets a new shell, which stays. Without it Herdr refuses to close a project's last pane while its worktree workspaces are open, and after another start it could give a closed pane's id to a new one. The image carries only the runtime adapters of `factorylib` for this, so that `shell_only` keeps one implementation and no lane gets a command that closes panes. Their processes ended with the earlier start, and a pane that is gone is `missing`, so `locate` does not change. Deleting Herdr's saved state instead would let a new pane take an old lane's pane id, and `herdr pane release-agent` does not clear the session.
- **A copy closes none.** The data volume records the id of the factory it was created for, written whole by whoever creates the volume before its first start, and nothing changes it. When that is missing, unreadable or differs from the container's own id, the volume is a copy whose original may still run, so its panes stay and what they held stays `unknown`. The owner closes the ones they have verified. This also holds for the copy's own lanes after each of its restarts.
- **Each factory has a GitHub token** limited to its repositories and to reading this one for updates. How it signs in to the models is [below](#model-logins). No login of the host is copied into a factory, and the image holds no credential.

### Model logins

- **OMP uses the host's login through a gateway.** `factory-sandbox` runs one `omp auth-gateway` for all factories, and the broker behind it, on the host's `127.0.0.1`. Each factory has its own client token, limited to a list of models. Removing the client stops that factory and no other.
- **The model map chooses the models; the client's list is only a ceiling the owner sets on the host.** The map lives in the clone, where a lane could edit it, so nothing copies it to the list by itself. `factory-sandbox models` shows the difference between the two, and the owner confirms what to add. It removes only models that no unfinished run of the factory still uses, because a retry or a live reviewer keeps its model whatever the map says now. The `factory` CLI answers which those are. Startup in a container asks the gateway for the list and refuses a map with an OMP model outside it, or from a provider other than `openai-codex`, before any lane starts. It names `factory-sandbox models` as the next step, so an update that ships a new default model stops there and not in a claimed lane. An edit of the map takes effect with a restart of the factory.
- **The factory reaches the gateway through its SSH connection**: `factory-sandbox` keeps a reverse forward from the container's `127.0.0.1:3038` to the gateway, and opens it again when it drops. The port is an unusual one, so that it does not collide with a project's services. Nothing listens on another address and the host's firewall does not change.
- **`factory-sandbox` writes OMP's configuration** in the factory's home, and writes it again at each start of the container. The launcher's overlays set none of these keys: the `openai-codex` provider with the gateway's address and the client token; `setupVersion`, without which the first lane stops at OMP's own setup; `providers.deltaTunnel: false`; and `dev.autoqaConsent: denied`. With that tunnel on, OMP ends the turn when the connection drops. Over plain HTTP it retries. Without the last one, OMP opens a dialog in the middle of a lane, asking to send its developers reports about tools, which could describe the project. Each factory's owner may allow it.
- **Claude Code uses a token of its own per factory.** `factory-sandbox` runs `claude setup-token` on the host, the owner approves it in the browser, and the program stores the token in the factory's data volume with mode 0600, without showing it, logging it or keeping it on the host. It records the date and warns before the year ends.
- **`software-factory-claude` reads that token** from its file and passes it as `CLAUDE_CODE_OAUTH_TOKEN`. Outside a container it behaves as today when there is no such file. In a container it refuses, because an unattended lane cannot log in.
- **In a container nobody is asked to trust the project.** Claude Code asks once per repository, an unattended lane cannot answer, and a new home first shows a theme choice and security notes. The owner has already chosen the repository by putting a factory on it, and the container holds nothing but that factory. So `software-factory-claude` records both answers in the container's own `~/.claude.json` before each lane, for the root of the repository the lane starts in, under Claude Code's own lock on that file. A lane never takes that lock from its holder; the start of the container removes one that a cut start left. Claude Code [documents](https://code.claude.com/docs/en/permissions) setting the trust by hand; the key for the first-start screens is not documented and may change with a version, which the image pins. This also covers a separate implementation repository. `factory runtime claude-trust` does it and refuses outside a container, where the question stays the owner's. The cost: everything in the repository's `.claude/settings.json` applies without a question, with the factory's tokens in reach: its hooks and helpers such as `apiKeyHelper`, which run commands, its allow rules and its additional directories. The factory's own hooks and permission mode limit what a lane's model does, not what the repository's hooks run. An earlier version of this record had the owner answer through `factory-sandbox trust`; the owner preferred not to be asked.
- **Both tokens are issued, replaced and withdrawn by `factory-sandbox`.** `factory-sandbox login` replaces either one when it expires, is withdrawn or may have leaked: the new token is in place before the old gateway client is removed. It runs only while no lane is working, since a running lane keeps the token it started with. Claude Code has no command to withdraw its token, so the owner does that in their account, and the program says which one until they confirm it. Startup checks both logins, as it checks Langfuse, and names `factory-sandbox login` when one is refused. When the gateway does not answer, it names `factory-sandbox start`, which brings back the gateway and its forward, also after a restart of the host.
- **A copy never starts with the original's tokens.** `factory-sandbox` deletes both from the copied volume and issues new ones under the new id before its first start. It does the same with the copied GitHub token and Langfuse keys.

### One Langfuse, one project per factory

- **`software-factory-langfuse` owns the host's Langfuse.** It is the only program that runs the Compose file, creates credentials and adds projects. `start-software-factory` calls it on a machine without containers, as part of the same start as today. `langfuse.env`, with the database passwords, never enters a container, and the program refuses to run in one.
- **A factory gets its project from Langfuse's own initialization**, run once in a second web process with that project's values. The new keys go straight into the factory's `telemetry.env`, with mode 0600. The host keeps no copy: that process is removed even when it fails, and while Docker cannot remove it the program names it and gives out no keys. The program first waits for the machine's own keys to exist, then for the new ones, and asks the database for both. Langfuse remembers a key it did not find, and two initializations at once on an empty database collide.
- **`factory-sandbox telemetry CONTAINER`** connects a running factory. It accepts only a container in one network, its own, with the label `software-factory.factory` and the factory's id. It then asks Langfuse, from inside the container, which project the factory's credentials open. A complete file with keys of its own project stays. Any other, such as a copied volume's or a damaged one, is replaced only with `--replace`, because a lane keeps the credentials it started with, and only once the new keys work from inside the container. Replaced or lost keys stay valid until the owner removes them in Langfuse.
- **Langfuse's web service joins every labelled network each time `software-factory-langfuse` runs**, since recreating the service drops the attachments. A start of an updated factory outside containers therefore restores them too. It joins with a lower gateway priority than its own network's, which keeps the port published on the host. As the Compose file shipped, the service listened only on its first network's address, so the file now sets `HOSTNAME=0.0.0.0`.
- **The container's start forwards its `127.0.0.1:3037` to that service**, by the name it has in the factory's network, whether or not it has joined yet. It holds the port before Docker starts, which could otherwise give it to a container of an earlier start. Every existing check of the address stays as it is, and the factory's own configuration cannot name another destination.
- **In a container, `start-software-factory` does not prepare Langfuse.** It recognizes one by the identity file below and needs only `telemetry.env`. It refuses when Langfuse does not answer with those keys, or answers with a project that is not this factory's, and names the command above. So a copy cannot start with the original's keys, even if nobody replaced them. Starting without attaching to Herdr is still to be added.

### A restarted container

The question is: **may the recorded process still be running?** `process` in `runtime/_herdr.py` remains its only owner. An earlier start of the same container gets the answer an earlier boot of the machine gets today, `different_boot`, so its callers and the rules behind them do not change, except that a restart of the host no longer releases what another factory recorded.

- **The proof.** Docker reports a container as exited only after its first process has been reaped, and the kernel lets that happen only once every process in the PID namespace has ended. Each factory has one container, and `factory-sandbox` creates another on its volume only after removing the exited one. So every start comes after the end of all earlier ones. SSH sessions, `docker exec` and the tests' containers run in that namespace or below it, so they end with it.
- **A lock guards against a stray container.** The first process holds an exclusive lock on the root directory of the data volume, and a container that cannot take it does not start. The lock is not the proof: Linux releases a dying process's files before it ends the rest of the namespace.
- **The record.** Each start writes a new random identity, with the factory's id, to a root-owned file under `/run`, which is a tmpfs so that no earlier identity survives. If it cannot, the container exits. The scope of a process recorded in a container includes both. The scope of a process recorded outside one keeps its form.
- **The answer.** The first row that matches decides, so a reused namespace number, PID or start time is never compared across starts:

| Recorded process, compared with the caller | Today | Decided |
|---|---|---|
| Another factory, on this boot or another | `different_boot` after a reboot; otherwise `unknown`, or by PID if the namespace number was reused | `unknown` |
| Another boot of the machine | `different_boot` | `different_boot` |
| One side recorded outside a container | `unknown`, or by PID if the namespace number was reused | `unknown` |
| Same factory, earlier start of its container | The same | `different_boot` |
| Same start, or both outside a container, with another namespace | `unknown` | `unknown` |
| Same start, or both outside a container, with the same namespace | `live` or `gone`, by PID and start time | The same |

- **Why not `gone`.** It would be true, but it grants more: for an execution from before execution records, `classify_writer` accepts `gone` as observed inactivity, while `different_boot` asks the owner to confirm. A restart of a container should not decide what a reboot does not.
- **What it does not grant.** A transfer still needs the pane to be missing, which the start itself now brings about, and the execution closed, and a run still resumes through `--resume-run`.
- **The coordinator's lock.** The question is: **may a fresh coordinator of this run take the lock an ended one left?** Today nothing can answer it: the lock (`owner.lock`) names a pane and a session but no process, so `schedule acquire` refuses and the fresh coordinator has to ask the owner to move the lock aside. In the pilot that question stopped the run until the owner answered it, which is K by another door. `schedule acquire` becomes its owner. The lock also records the harness process of its coordinator, which the lane launcher supplies. (The process a contextual reviewer's host record names is the lane host's, which on Claude Code is not the harness.) A fresh coordinator session of the same run takes the lock only when `process` answers `gone` or `different_boot` for that process and `locate` answers `missing` for its session. It asks both, and replaces the lock, under the file lock that already serializes every acquisition. The old lock is kept as an original in a sibling directory with a name of its own for each takeover.
  - **Everything else is refused as today**, and the owner decides: a process that is `live` or `unknown`, a session that is still seen, another run, a copy of the volume, and a lock from before this rule, which records no process.
  - **It gives scheduling only.** The tickets and lanes of the ended coordinator are reconciled by the rules they already have.
  - **It holds outside a container too**, after a crash of the coordinator or a reboot, once the coordinator's old pane is closed. A run copied to another machine without a container also reads as another boot there; replacing a contextual reviewer already has that limit. Taking a lock discards no work and settles nothing, so here `different_boot` is enough without the owner, unlike for an execution without records.
  - **A coordinator that reopens its own session keeps its lock**, as today, in the same pane or another. Adopting it compares the session, requires that the recorded process is its own or has ended, and then records the new process under the same file lock. One session open in two live processes is two coordinators, and only the one the lock names may use it. Otherwise the lock would go on naming a dead process while its coordinator works. A lock without a process is still accepted from its own session. `schedule acquire` from the lock's own session adopts the lock too, instead of refusing it, so a coordinator can ask again after a compaction or a restart. A lock that names no session stays refused, as today. In a copy, a lock that another factory recorded is not adopted either, because its process stays `unknown`. A session whose launcher recorded no process cannot adopt a lock that names one.
  - **What reads the lock** changes with it: `require_owner_shape`, which refuses a field it does not know, and the comparison in `_ownership`.
  - **The instructions stop deciding it.** The orchestrator skill and `resources/docs/recovery/upgrades.md` tell a coordinator to stop at any existing lock. They change to running `schedule acquire`, which decides, and each refusal names its cause and the next step: continue in the live session or have its process ended, have the pane closed, or ask the owner.
- **What else reads or writes the scope** changes with it: the pattern `process` accepts, `processInstance` in `core/continuation.ts`, and the verifier and test code that compares or builds a scope of two parts (`src/verification/scenarios/interruption.py`, `src/verification/fixtures/`, `tests/support/review.py`, `tests/delivery/test_review_approval.py` and `core/standalone.test.ts`). Otherwise the tests and the verifier would hold when run inside a factory's container.
- **A restored backup** keeps the factory's id only when no container of that factory exists on this host and the owner confirms that the original does not run on another. A copy that runs beside the original gets a new id, and what the original recorded stays `unknown` to it.
- **Runs do not move into a container.** A run started outside one finishes there: inside, its recorded reviewers would stay `unknown` and hold until the host reboots. The unfinished runs of a copy with a new id finish in the original: in the copy they hold even after a reboot, because the original may have resumed them. The copy takes only tickets the original has not started. When the original is lost, its runs come back with a restored backup that keeps its id. The hold in `delivery/gate/model/series.py` that tells the owner to wait until the machine restarts changes with this, since a restart no longer releases a copy.

## Consequences

- A lane can no longer read another factory's repository, logins or traces, and the tests' containers cannot reach the host's Docker.
- **Containers share the host's kernel.** This isolates factories from mistakes and from ordinary misbehaviour of the code they run. It is not a boundary against an attack on the kernel or on Sysbox; E would be.
- **A lane that can use Docker is root in its own container.** It could rewrite the identity file, as it can already rewrite records in its worktree. The identity protects recovery from accidents, not from a hostile lane.
- **Credentials inside a container are readable by its lanes**, and outgoing network access is not limited. Limiting it is separate work. A lane could take the factory's gateway token, which works only through that forward or on the host, and only for its models, and its Claude Code token, which works anywhere until it is revoked or expires.
- **All factories spend the same subscriptions**, so one can exhaust the limits of the others and of the host.
- **While the gateway or its forward is down, OMP lanes make no progress.** Short cuts are retried; after a long one the lane's turn ends with an error.
- **The host's Docker configuration changes for every container on it**, and applying it restarts Docker. Upgrading Docker or the kernel now has to wait for Sysbox.
- Langfuse is shared: while it is down no factory starts, and its upgrades affect all of them. In exchange, each factory avoids a stack of its own, which took 1.7 to 2.4 GiB of memory in the two measured on 2026-12-21.
- **Sysbox shows some of the host's hardware files as empty.** ClickHouse 25 reads the temperature sensors under `/sys` when it starts and aborts on an empty one, so a project whose tests run it must mask those directories. The shared Langfuse runs on the host and is not affected.
- **A lane whose pane Herdr did not restore may hold until someone closes a pane.** That happens to a lane started in the last seconds before a hard kill, because Herdr saves a new pane 3 to 5 seconds after creating it (at once when it is stopped normally), and to one whose pane had closed before the stop. If that pane had the highest number, the next one takes its id, and `locate` answers `unknown` for the old lane while another agent is in it. The work holds; nothing is taken from a live lane.
- **`start-software-factory` on a machine without containers behaves as before**, except that updating it recreates Langfuse's web service once, for the new listening address.
- **Every factory installed on the host itself must be updated before containers are used.** An older one that starts recreates the shared web service from its own Compose file, without the new address or the factories' networks. The factories in containers then lose Langfuse until `software-factory-langfuse` runs again from an updated installation or checkout.
- **`docker cp` does not work on a running factory**, because of the mounts Sysbox adds. Files go in and out through SSH or Git.
- Removing a factory's volume removes its unpushed work and its run records. Its traces stay in Langfuse. Deleting the files does not end its logins, so `factory-sandbox` also removes the gateway client and has the owner withdraw the Claude Code token.
- Factories that run without containers keep working unchanged.

## Before acceptance

The pilot runs on the target host and records its evidence in the pull request. It must show:

1. Sysbox works with the host's Docker and kernel, and a test suite that uses Docker as the projects' suites do passes inside. The owner chose a stand-in project for this. Kubernetes in Docker (kind) is tried if a project needs it.
2. The boot id, PID namespace and process start times read inside the container behave as the table assumes: Sysbox emulates parts of `/proc`.
3. After a stop, a kill and a restart of the host's Docker, no process of the earlier start is alive when the next one begins. The lock refuses a second container on the volume.
4. A second project appears in the running Langfuse with its own keys, which cannot read the first project. Traces from a running factory still arrive after `factory-sandbox` recreates Langfuse's web service.
5. Two factories work at once, and neither reaches the other, the host's Docker or Langfuse's databases.
6. A container restarted in the middle of a ticket resumes, without a second writer and without a question for the owner. This includes a contextual review in progress, and one stopped after its verdict was published but before its settlement was written, which [ADR-043](ADR-043-an-accepted-verdict-stands-without-its-turn-settlement-once-its-reviewer-is-gone.md) lets a fresh reviewer replace.
7. After that restart, and once the container's start has closed the panes that are not plain shells, every old lane is `missing` on both harnesses, and no new pane takes the id of a pane it closed. A copy of the volume under another id closes none.
8. Both harnesses answer through the [model logins](#model-logins) above with the exact models of the map, start their lanes and pass the factory's own checks inside the container. A map with a model outside the client's list, a replaced token and a copy each stop or work as that section says.

If the first or second point fails, E is piloted with the same list, and this record is amended before it is accepted. If the third fails, the restart rule is not adopted: an earlier start stays `unknown`, and K is designed instead.

The table needs regressions for the new answer and for its refusals. An earlier start of the same factory is `different_boot`, and an execution from before execution records then still asks the owner. Another factory is `unknown` even on another boot. Another factory and a record without an identity are `unknown` even when the namespace number, PID and start time match, and so is a nested namespace of the same start. The coordinator's lock needs one for each refusal it names, a copy on another boot included, and for these: of two fresh coordinators that ask at once, only one takes it; after a coordinator reopens its own session, in the same pane or another, a fresh one is refused; the lock's own session can ask again, with its process alive or replaced; and the own session of a lock without a process can still use and release it.
