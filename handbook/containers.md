# Factories in containers

Each factory can run in a container of its own, with its own Docker, home, network and Langfuse project, so several can work on different repositories without reaching each other on this machine. On GitHub, [each acts as you](#github-login). The design and its limits are in [ADR-042](../decisions/ADR-042-each-factory-runs-in-its-own-container-and-all-share-one-langfuse.md), which is still a proposal.

**Not ready for unattended work yet.** `factory-sandbox` makes the containers, connects you to them and gives each factory its logins. There are no backups yet ([#194](https://github.com/fvw-development-center/software-development-skills/issues/194)): push what you want to keep.

## Before the first one

- A Linux host on x86-64 with Docker, Compose, OpenSSH and [Sysbox](https://github.com/nestybox/sysbox) 0.7.2. With Docker 29.5 or later, Sysbox needs `"features": {"time-namespaces": false}` in `/etc/docker/daemon.json`.
- OMP 19.1.1 or later, signed in to `openai-codex` on that host, Claude Code and `gh` installed there, and a systemd user session, which keeps the model gateway running. `loginctl enable-linger` keeps it running after you log out.
- Update every factory installed directly on that host. An older one that starts recreates the shared Langfuse without the containers' networks; running `software-factory-langfuse` from an updated installation or checkout restores them.
- Python 3.11 or later with PyYAML, as for a factory installed on the host.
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

The first `create` builds the image, which downloads about 1 GB: the harnesses, Herdr, Bun, `gh` and Docker at fixed versions, and the rest, such as Git and Python, from Ubuntu 24.04. `create` also starts this machine's Langfuse and gives the factory a project of its own in it. Then it gives the factory its [model logins](#model-logins) and its [GitHub login](#github-login), and you approve one for Claude Code and one for GitHub in the browser. If one of these last steps fails the factory stays, and `factory-sandbox telemetry sales` or `factory-sandbox login sales` repeats it.

To have your project in it, [bring it](#bring-a-project-in), also as part of `create`. A project that is only on GitHub can be cloned in the factory instead, into a folder of `/factory/work` or of the home, `/factory/home`: only `/factory` survives a new container. Detach from Herdr as usual, and the factory goes on working. After `stop`, a crash or a reboot of the host, use `start`, then `start-software-factory --resume-run RUN_ID` in the project. Containers do not start by themselves with the host.

`delete` removes the container, its network and its data: the clone with everything you have not pushed, the run records, the logins and the Docker data. Its traces stay in Langfuse, and you withdraw its Claude Code token yourself. Its [GitHub login](#github-login) is deleted here but stays valid on GitHub.

Nobody has to trust the project in Claude Code: in a container, each lane's launcher records that for the repository it starts in ([harnesses](harnesses.md#claude-code-lanes)). The project's own `.claude/settings.json`, with its hooks, therefore runs without a question, so put a factory only on repositories you trust with the tokens you give it.

The memory and processor limits, and one of 16384 processes, cover the factory and the containers of its tests together. The proxies of your Docker configuration are not passed on, because they may hold a login.

## Bring a project in

```sh
src/sandbox/factory-sandbox create sales --project ~/code/shop    # its image, the factory and the project in it
src/sandbox/factory-sandbox bring sales ~/code/shop               # into a factory that runs
```

`bring` copies every local branch and tag with its history, pushed or not, and the factory installed in the project, to `/factory/work/shop`. Without an installed factory it installs this checkout's. Then it sets `origin` if the factory's login can use it, and installs the dependencies from the lock file, which runs the project's own scripts in the container. **It only reads your checkout, and runs nothing of it.** Work there stays yours: `bring` is for the first time, and later changes travel through GitHub.

It names what stays, without contents: uncommitted and untracked files, ignored files such as `.env`, stashes, notes, submodules, local Git settings and the factory's private run records. Copy what the project needs, such as an `.env`, yourself.

**Work under way is not moved.** If a run was not released, or a ticket's delivery is unfinished, `bring` refuses and names it. Finish it there. If you end it there instead, and nobody goes on with it, repeat the command with `--leave-runs`. Each such ticket then waits in the factory until you tell the coordinator to [start it over](../resources/docs/recovery/orphans.md#start-a-ticket-over).

If the last step fails, the project is there without its dependencies, and the command prints how to repeat that step. A failure before it leaves nothing of the project. Only one project is brought at a time.

## See who waits for you

`list` shows for each running factory the first of these that applies:

| Shows | When |
|---|---|
| `waits for you` | an agent asks a question or for an approval. Below the table are its name and the last lines of its screen |
| `unknown` | its agents, a project or its records could not be read |
| `works` | an agent works |
| `stands still` | nobody works and there is unfinished work. It may be waiting for an answer it asked for in plain text: attach and look |
| `quiet` | none of these |

`list --brief` leaves the screens out, for a shared screen or a log. It reads and changes nothing in the factory.

## Model logins

```sh
src/sandbox/factory-sandbox login sales             # all; or one: login sales omp, claude or github
src/sandbox/factory-sandbox models sales            # allow the models its map names
src/sandbox/factory-sandbox withdrawn               # after you withdrew old Claude Code tokens
```

- **OMP** uses this machine's own login, which never enters a container. `factory-sandbox` runs OMP's credential broker and model gateway on `127.0.0.1:3039` and `127.0.0.1:3038`, as services of your systemd session, and forwards the second into each factory over SSH. Each factory has a client of its own there, limited to a list of models.
- **Claude Code** gets a token of its own per factory, good for a year. You approve it in the browser. It is stored only in the factory, and lanes can read it.

The list of models starts as those of the map this checkout ships. When the project's map names others, `start-software-factory` stops and `models` shows them and asks you. It adds only models the gateway offers, and takes none away.

`login` replaces a login that expired or may have leaked. For these two it refuses while the factory has agents open, because they would go on with the old one; `stop` and `start` close them. Claude Code has no command to withdraw a token, so do that in the settings of your Claude account. `list` shows the ones that wait, with the date and time you opened the approval, until you confirm with `withdrawn`. An approval you gave up is there too, because only your account shows whether it made a token. If a login is cut just as the factory receives its token, `list` asks you to repeat it before you withdraw any.

After a reboot of the host, `start` also brings back the gateway and the forward. If OMP lanes stop answering, repeat `start` and see `journalctl --user -u software-factory-gateway`. All factories and the host spend the same subscriptions.

## GitHub login

Each factory has its own login of `gh`, which Git uses too. `factory-sandbox` runs `gh auth login` on this machine, apart from your own login: it shows a code, you type it on the page of GitHub that opens, and nothing else is needed. The login is stored only in the factory, and lanes can read it. If the factory has no `user.name` and `user.email` for its commits, it gets those of your account, with GitHub's address that hides your email.

- **It opens every repository your account can write to**, not only the project's. GitHub offers no narrower login of this kind. Where you administer a repository or an organization, it can also change their settings, such as webhooks, invitations and the members of teams. It cannot delete repositories.
- **It acts as you.** Commits and pull requests carry your name, and GitHub does not let you approve them. What the factory does with it follows [the permissions you gave](operations.md#what-the-factory-may-do-without-asking), but the login itself can merge and push to any branch, so protect `main` with a [ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets) that does not exempt you. That stops mistakes, not a hostile lane: whoever administers the repository can change the ruleset, and the login can too.
- **A lane can end every login of `gh` you have, on this machine too**, by asking GitHub to revoke its own, and perhaps by publishing it. If your `gh` stops working, log in again and look at what the factories did.
- **It cannot push new changes to `.github/workflows`**, only files that are already so in another branch. The factory stops before such a push and names the branch and the files. Push it yourself, and do not give the login more permissions: a factory that can change the checks could weaken the ones that hold it.
- **GitHub keeps ten logins of `gh` with the same permissions** for each account. An eleventh ends one that was never used or was used longest ago, which can be that of another factory or, if yours has just these permissions, your own.

`factory-sandbox login sales github` replaces it, also while the factory works, and `delete` deletes it with the factory's data. **Neither ends it on GitHub**, which has no way to end one login of `gh` alone. If one may have leaked, revoke **GitHub CLI** in [your authorized applications](https://github.com/settings/applications). That ends the login of every factory and of `gh` on all your machines, so then log in again in each.

## Add the project's own tools

`create --project` builds the image by itself for a project of Node, and `factory-sandbox image --project PATH` builds only the image and prints its name. It reads the committed files:

- **Node** from `.nvmrc` or `.node-version`, else `engines.node`: an exact version, a major, or major and minor.
- **pnpm** from `packageManager` in `package.json`, at an exact version. **npm** is the one inside that Node.

This machine downloads both from nodejs.org and the npm registry and checks them against their checksums. Anything else, such as a range, Yarn, or a lock file of pnpm without `packageManager`, is refused with what to change. A project with only npm's lock file needs no declaration.

For other tools, build an image from the one `factory-sandbox image` names, and pass it to `create`, also with `--project`:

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
