# Ticket Run

- Run ID: `{run}`
- Ticket ID: `{ticket}`
- Layout: `{layout}`
- Delivery root: `{delivery_root}`
- Record: `{record}`
- Factory index: `{factory_index}`

## Planning and Git at initialization

- Planning checkout: `{planning_root}` ({planning_git})
- Implementation checkout: `{worktree}` ({delivery_git})
- Assigned repository and base: {assignment}
- Project slug: `{slug}`
- Ticket: `{ticket_path}`
- Ticket root: `{ticket_root}`
- Living docs in the delivery checkout (create when authorized): `{docs_root}`
- Source intake: `{source}` (last commit: `{intake_revision}`)
- Role: `{role}`
- Replay owner: `{replay_owner}`
- Replay required by planning: `{replay_required}`

## Gate Rounds

Path and risk rationale: see `routes` in the generated frontmatter. Follow `renewals` and `rounds` to the original decisions. The last `reports` entry identifies the current verification report.

## Checkpoint

Use `run brief RECORD --body FILE` for initial judgments and follow-ups. Never edit this index directly. Record preflight and review availability, authority and the acceptance/proof plan. Do not write whether commits, pushes or pull requests are allowed: `permission check` answers that, and no permission follows from the checkout or this record. A standalone run records what its user allowed.
