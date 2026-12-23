# Factories in containers

Each factory can run in a container of its own, with its own Docker, home, network and Langfuse project, so several can work on different repositories without reaching each other. The design and its limits are in [ADR-042](../decisions/ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md), which is still a proposal.

**Not ready for unattended work yet.** `factory-sandbox` makes the containers and connects you to them. Signing the factory in to its models, GitHub access and backups are still done by hand, and the record says how each will work.

## Before the first one

- A Linux host on x86-64 with Docker, Compose, OpenSSH and [Sysbox](https://github.com/nestybox/sysbox) 0.7.2. With Docker 29.5 or later, Sysbox needs `"features": {"time-namespaces": false}` in `/etc/docker/daemon.json`.
- Update every factory installed directly on that host. An older one that starts recreates the shared Langfuse without the containers' networks; running `software-factory-langfuse` from an updated installation or checkout restores them.
- Run the commands from a checkout of this repository. `factory-sandbox` is never installed.

## Make one and connect to it

```sh
src/sandbox/factory-sandbox create sales            # --memory 8g --cpus 4 unless you say otherwise
src/sandbox/factory-sandbox attach sales            # its Herdr
src/sandbox/factory-sandbox attach sales bash       # or any command
src/sandbox/factory-sandbox list
src/sandbox/factory-sandbox stop sales
src/sandbox/factory-sandbox start sales
src/sandbox/factory-sandbox delete sales            # for good, once you type its name
```

The first `create` builds the image, which downloads about 1 GB: the harnesses, Herdr, Bun, `gh` and Docker at fixed versions, and the rest, such as Git and Python, from Ubuntu 24.04. `create` also starts this machine's Langfuse and gives the factory a project of its own in it. If that last step fails the factory stays, and `factory-sandbox telemetry sales` repeats it.

Work in `/factory/work` or in the home, `/factory/home`: only `/factory` survives a new container. Detach from Herdr as usual, and the factory goes on working. After `stop`, a crash or a reboot of the host, use `start`, then `start-software-factory --resume-run RUN_ID` in the project. Containers do not start by themselves with the host.

`delete` removes the container, its network and its data: the clone with everything you have not pushed, the run records, the logins and the Docker data. Its traces stay in Langfuse, and you withdraw yourself the tokens you gave it.

Nobody has to trust the project in Claude Code: in a container, each lane's launcher records that for the repository it starts in ([harnesses](harnesses.md#claude-code-lanes)). The project's own `.claude/settings.json`, with its hooks, therefore runs without a question, so put a factory only on repositories you trust with the tokens you give it.

The memory and processor limits, and one of 16384 processes, cover the factory and the containers of its tests together. The proxies of your Docker configuration are not passed on, because they may hold a login.

## Add the project's own tools

Build an image from the one `factory-sandbox image` names, and pass it to `create`:

```sh
base=$(src/sandbox/factory-sandbox image)
printf 'FROM %s\nRUN apt-get update && apt-get install -y nodejs\n' "$base" | docker build --tag sales-factory -
src/sandbox/factory-sandbox create sales --image sales-factory
```

Keep the image's entry point and user, and put no credentials in it. A factory keeps the image it was made with; `create` refuses an image built from another version of this checkout's.

## Connect with your own Herdr or SSH

`attach` runs the container's own Herdr, so the versions always match, and uses none of your SSH settings. For a saved machine in Herdr, or an editor over SSH, add the factory to your `~/.ssh/config`. `list` shows its port; after the first `attach`, your key and the factory's host key are in `${XDG_STATE_HOME:-~/.local/state}/software-factory/`, as `sandbox-key` and `sandbox-host-NAME`:

```
Host sales
    HostName 127.0.0.1
    Port 14200
    User factory
    IdentityFile ~/.local/state/software-factory/sandbox-key
    IdentitiesOnly yes
    HostKeyAlias sales
    UserKnownHostsFile ~/.local/state/software-factory/sandbox-host-sales
```
