# Install and update the software factory

## Prerequisites

Use Python 3.11+ (`python3`) and Git. The installer uses the standard library, but the `factory` CLI also needs PyYAML in the same Python environment. Install your distribution's `python3-yaml` package or run `python3 -m pip install PyYAML` in a virtual environment and keep it active when starting the factory. The installer and updater do not install Python dependencies.

For the full Linux launcher, also provide Bash, GitHub CLI (`gh`) authenticated with access to this repository for updates, Docker with Compose and a running daemon, Herdr, Bun, OpenSSL, curl, jq, flock, base64 and GNU `stat`, plus the agent harness of each seat: OMP with a configured model, [Claude Code](harnesses.md#claude-code-lanes), or both. Startup requires `omp` or `claude` only when a seat in the model map runs on it. The shipped map needs both: every Reviewer A, and the single reviewer of light mode, runs on Claude Code; every other seat on OMP ([harnesses and models](harnesses.md#the-model-map)).

## Install

Clone this repository once, then install into an existing project repository:

```sh
git clone https://github.com/fvw-development-center/software-development-skills.git
./software-development-skills/src/bin/install-software-factory install /absolute/path/to/project
cd /absolute/path/to/project
./.software-factory/bin/start-software-factory
```

The installer copies the runtime and skills to `.software-factory/` and the required policy and template files to `obsidian-vault/`. Existing vault files are preserved and reported; missing policy files are installed where safe. Preserved files remain unmanaged by factory updates, so check that they are compatible. If the vault is a symlink, the installer leaves it untouched and reports the policies it could not install. It adds relative links under `.omp/skills/` and `.claude/skills/` so plain OMP and Claude Code sessions in the project discover the copied skills, without overwriting existing files or links. Ignore `/.claude/` in the project's `.gitignore` as you do `/.omp/`. If the project runs a formatter or linter, exclude the factory's files from it before committing them ([formatters and linters](#formatters-and-linters)). The installed factory no longer depends on the source checkout. First startup downloads Langfuse images and tracing dependencies and may take several minutes. Select the **Software Factory - KEY** Herdr workspace if needed (your project key; **Software Factory** before a project exists), and describe the work to the factory orchestrator, named `<key>-factory` in Herdr. It handles intake and coordinates independent tickets in separate worktree-backed workspaces, each labelled with its ticket ID, with two concurrent tickets by default; tell it if you need a different limit. The factory names every agent it starts after its ticket and its work ([session names](../resources/docs/factory-records.md#session-names)).

## Update

The launcher checks for updates on startup. When an update is available in an interactive terminal, it asks before installing it; offline and non-interactive starts continue with the installed version. To check or apply updates manually:

```sh
./.software-factory/bin/install-software-factory update --check
./.software-factory/bin/install-software-factory update
```

Updates come from this repository's `main` branch using the authenticated GitHub CLI (`gh auth login`). Locally modified installed files or links and collisions stop the update rather than being overwritten. That includes a [customized model map](harnesses.md#choose-the-harness-of-each-seat); project notes and tickets are not update assets. Resolve reported conflicts before trying again; a formatter that rewrote the factory's files is the usual cause ([formatters and linters](#formatters-and-linters)).

Finish any active runs using the installation before running `update` or accepting the launcher update prompt, then start a fresh factory session. To continue an existing run instead, start its coordinator with `./.software-factory/bin/start-software-factory --resume-run RUN_ID` from the run's planning checkout and follow [after an upgrade](../resources/docs/recovery/upgrades.md). An installation from an older release may need extra steps: see [upgrading older installations](upgrading-old-installs.md).

## Formatters and linters

The factory installs files into the project and writes notes there. A formatter or linter that rewrites them, by hand, in a commit hook or in CI, causes two problems:

- **The next update stops.** A managed file whose bytes changed, for example a vault policy reformatted by Prettier, counts as locally modified, and the updater refuses to overwrite it.
- **The project's format check fails on what the factory writes next,** such as a ticket's status change.

Exclude these paths from every formatter and linter the project runs:

```gitignore
# Written by the software factory
.software-factory/
.omp/skills/
.claude/skills/
.sdlc/
obsidian-vault/docs/PROJECT-DOCS-GUIDE.md
obsidian-vault/tickets-system/
```

- `.software-factory/` holds the installed runtime, and `.omp/skills/` and `.claude/skills/` link into it.
- `.sdlc/` holds run records, which stay out of commits. Ignoring it in Git only through `.git/info/exclude` does not hide it from a formatter: Prettier reads `.gitignore` and `.prettierignore`, not `.git/info/exclude`.
- `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md`, and the policies and templates in `obsidian-vault/tickets-system/`, are managed by updates. A copy the project already had when the factory was installed is the exception: installation keeps it, and it stays unmanaged.
- `obsidian-vault/tickets-system/` also holds the notes the factory creates and edits: projects, intakes, epics and tickets.

For Prettier, add the block to `.prettierignore`. If an update already stopped on a reformatted file, save any change you want to keep, and restore the files it names as the installed release wrote them, for example from a commit that holds them that way. Then add the exclusions and run the update again. An updater from this release on names every file that differs; an older one names only the first.

## Provenance

New factory artifacts record the verified upstream commit separately from a digest of the actual installed runtime. `./.software-factory/bin/install-software-factory build-id --with-source` prints both. Updates fetch a GitHub archive pinned to a full commit and record that revision in the manifest. Local installs have a bundle digest but an `unknown` upstream revision: local Git refs do not prove what GitHub served. Run a normal update with the new updater to record verified source metadata. Generated dependency/cache directories, project contents, and private runtime state are not part of the runtime digest. Start a fresh session after changing the installation; originals keep their provenance. See the [artifact provenance contract](../resources/skills/software-development/sdlc-orchestrator/references/artifact-provenance.md).
