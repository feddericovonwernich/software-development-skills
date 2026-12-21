# ADR-038: Project formatters leave the factory's files alone

## Status

Accepted

## Date

2026-12-21

## Context

A project ran `prettier --check .` in its pre-commit hook and in CI, over the whole repository (#183). Its planning setup was committed with all eight vault files the factory installs and manages reformatted by Prettier. The changes were formatting only. The next `install-software-factory update` refused, because a managed file no longer matched the manifest, and it named one file per run. After the operator restored the factory's bytes, the project's format check failed on them, and on what the factory wrote next:

- the ticket digest `ticket transition --to Done` appends in single quotes;
- the frontmatter of every note `ticket create` and `intake create` write (single quotes, unindented lists);
- the run records under `.sdlc/`, which that project kept out of Git through `.git/info/exclude`, a file Prettier does not read.

Options considered:

- **A: Write every factory file the way the project's formatter would.** There are many formatters and settings, and the policies, templates and skills are shipped bytes that the manifest verifies. The factory cannot track them all.
- **B: Let the updater accept a reformatted managed file when upstream has not changed it.** Telling a reformat from an edit needs a parser per format, and a file the manifest no longer pins can drift without anyone noticing. Overwriting it instead would break the rule that the updater never overwrites a locally modified asset.
- **C: Keep the factory's files out of project formatters, and make the conflict easy to see and avoid.**

## Decision

**C.**

- **The factory names the paths to exclude.** [Install and update](../handbook/install-and-update.md#formatters-and-linters) lists the paths it writes, with a block for `.prettierignore`: `.software-factory/`, `.omp/skills/`, `.claude/skills/`, `.sdlc/`, `obsidian-vault/docs/PROJECT-DOCS-GUIDE.md` and `obsidian-vault/tickets-system/`. The install section points to it.
- **The updater still refuses, but now names every asset that differs in one refusal,** and links to that section on GitHub, since the handbook is not installed. The rest of the refusal behaves as before: nothing is written, and restoring the files is the operator's decision.
- **New vault notes use the YAML style common formatters keep,** so a project that formats its notes anyway sees fewer conflicts. `render_note` (`_records.py`) writes double quotes where a string needs quotes, indents lists under their key, and keeps each value on one line, since Prettier rewrites a value PyYAML folds at 80 columns. Only new notes use it: the project note, intakes, epics and tickets. The project note also gets the blank line formatters put after the frontmatter. The Done digest is written double-quoted. This was checked by hand against Prettier 3.10.2; the tests pin the style, not a formatter.
- **Delivery records keep `render`'s style.** They stay out of commits, and a record that a newer build replays must keep the bytes it was published with.
- **The ticket and process-improvement templates get a blank line before `Scope and ownership:`.** Without it, Markdown rendered the label inside the bullet above, while the factory read it as a new section. The `vault-labels-start-paragraphs` guard rule keeps shipped vault Markdown free of that shape.

## Consequences

- A project that runs a formatter must configure the exclusion once. Until it does, the conflict shows up at the first update or commit, and the refusal names every file and where to read about it.
- An updater names every differing file only from this release on. The update that installs this release is still run by the older updater, which names one file per run.
- `src/bin/install-software-factory` is now at the 500-line limit (`file-size`). A change that grows it has to split it by concept first. That is a design change in its own right: the installer runs on the standard library alone, from a source checkout and from an installation, and `src/bin/` holds only programs and `factorylib/`.
- Notes written before this release keep their single-quoted frontmatter until someone edits them.
