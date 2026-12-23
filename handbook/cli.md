# Check a workflow from the command line

The installer and updater package `src/bin/factory`, its adjacent `factorylib/` modules and the `factory-run-layout` helper together as `.software-factory/bin/`. Use `./src/bin/factory` from the source checkout or `./.software-factory/bin/factory` from an installed project. Neither requires a global command. `--root` goes before the command and defaults to the current directory, not the installation directory.

For an existing project, substitute its vault slug and IDs. These checks do not start OMP or change ticket status:

```sh
factory=./.software-factory/bin/factory
"$factory" project inspect demo
"$factory" project log demo
"$factory" intake validate demo DEM-R-001
"$factory" ticket validate demo DEM-T-001
"$factory" docs validate demo
"$factory" permission check merge demo
"$factory" --root /absolute/path/to/implementation git inspect
"$factory" --root /absolute/path/to/implementation closure check /absolute/path/to/closure.json
```

Use the planning workspace for vault checks and the exact implementation checkout for closure. The installer and updater copy the factory guides from `resources/docs/` into `.software-factory/docs/`; the [guide index](../resources/docs/README.md) says which one a task needs. Use `"$factory" ticket transition --help` for write options. Only perform writes under the workflow's separate authorization rules. `"$factory" permission check ACTION demo` says whether [the owner's permissions](operations.md#what-the-factory-may-do-without-asking) allow an action. `"$factory" ticket restart` [starts a ticket over](../resources/docs/recovery/orphans.md#start-a-ticket-over) once you say that its earlier delivery is over.

Commands return JSON with `ok`, `violations`, `judgment_required` and `data`. Exit 0 means structural success, 1 a failed check or operation, and 2 a usage error. Resolve violations and independently assess confirmation, evidence and review scope. A pass never grants approval or authorizes a transition, commit, push, PR or merge.

Ticket validation and starting or resuming delivery require the checked items from the applicable vault template, not a checkbox count. Keep each Gherkin step and its substantive text on the same line. Invalid frontmatter statuses return `invalid_ticket` without changing the ticket.
