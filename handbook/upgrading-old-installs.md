# Upgrading older installations

Steps that only installations from older releases need. A current installation updates with a plain `update` ([install and update](install-and-update.md#update)).

## Installations from before the src/ and resources/ layout (#78)

This repository keeps code in `src/` and what installations receive in `resources/`; installations keep their `.software-factory/` layout. Updaters installed before that layout (#78) report that the source is missing required assets. Update them once from the bridge release, then update normally:

```sh
git -C software-development-skills checkout 9987fbea51b745d17aa7ddb2d2bdc2a20993a488
./.software-factory/bin/install-software-factory update --source /absolute/path/to/software-development-skills
git -C software-development-skills checkout main
./.software-factory/bin/install-software-factory update
```

## Installations from before native OMP skill links

If the factory was installed before native OMP skill links were added, run `update` twice: the first update installs the newer updater, and the second creates the links.

## Updaters that install only the guides they know

An updater installs only the guides its own release lists. Updaters older than the runtime guides install none, and updaters from before the guides were split by role (#163) install only `factory-records.md` and `factory-closure.md`. The new updater installs the rest on the next `update`. Until then the launcher refuses to start, names the missing guides and tells you to run `./.software-factory/bin/install-software-factory update` again: the first update re-executes the launcher without another update check.

## Vaults with customized policies (demo-first workflow)

The demo-first workflow uses a Demo contract in confirmed intake. Fresh installs include the matching vault policy and templates. If an existing vault preserves customized or unmanaged copies, reconcile the upstream `REQUIREMENTS-CONSTITUTION.md`, `request-intake-template.md`, and `ticket-template.md` changes with the vault owner before using the new readiness rule. Do not bulk-edit tickets.
