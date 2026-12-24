# Gate Round

Create this record once with `factory --root "$WORKTREE" round create RECORD GATE ROUND --scope SCOPE --decision DECISION --binding SHA256 --mode full|light`. For post-author reviews add `--manifest MANIFEST` with accepted producer originals per [gates](../../../../docs/ticket/gates.md#bind-and-advance); verification-only final reviews also use `--checklist`. The command writes YAML frontmatter, adds it to `ticket-run.md`, and records its own `factoryBuild` and `factorySourceRevision`. Do not hand-write or replace the frontmatter. It contains `record`, `run`, `ticket`, `gate`, `scope`, `round`, `decision`, `binding`, `mode`, `assignments`, and producer fields.

Review `prerequisites` freeze earlier bindings and accepted verdict digests. Create dependent reviews after predecessor approval; renew them if that approval changes. Keep prior verdicts, producer links and this ledger out of fresh reviewer packets.

Each `dispatch prepare` call appends a registered assignment with its role, attempt, writer, exact dispatch/outcome paths and dispatch digest. The receiving orchestrator reads `handoff read`, which saves the complete validation in the assigned `scratch_dir`, and independently examines the actual writer, allowed changes, completeness and evidence before using `handoff accept ROUND_FILE ASSIGNMENT ATTEMPT --validation FILE --writer OBSERVED_WRITER` to record the exact original digest. Authors, reviewers and workers must not self-accept. This assignment ledger is authoritative: do not maintain a duplicate manual table or copy findings/results into indexes. Preserve previous assignments and originals when a round is reopened or superseded.

## Round body

Reason: `<initial review, correction, or supersession>`

Previous round and original findings: `<links and SHA-256 for retained findings, or none>`

Status: `OPEN | APPROVED | BLOCKED | SUPERSEDED`

Decision: `<one decision for this gate and scope, with applicable criteria>`

Binding: `<current artifact and evidence identifiers, exact revisions or SHA-256 digests>`

Artifact originals: `<links and SHA-256 or exact source revisions>`

Evidence originals: `<links and SHA-256>`

Superseded by / checkpoint: `<replacement round and optional content-preserving SHA, or none>`

Approval impact of a material change: `<changed inputs; original approvals retained or requiring renewal and why; links to applicable rounds/verdicts, or none>`

Finding dispositions (when a finding would add a prerequisite): `<original finding; affected criterion/demo step or why none; concrete harm or false result at approved exposure; earliest milestone or none; lifecycle disposition and linked action, follow-up or question>`

These body notes do not replace the machine-readable binding or assignment ledger. Round status/approval remains an orchestrator judgment.
