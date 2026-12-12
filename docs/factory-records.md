# Factory handoff records

Machine-readable handoffs are Markdown with a YAML mapping between `---` frontmatter delimiters and a human-readable body. The shared codec uses PyYAML. Fields are case-sensitive:

| Field | Meaning |
| --- | --- |
| `run` | Delivery run identifier. |
| `ticket` | Ticket identifier. |
| `gate` | Canonical gate identifier. |
| `scope` | Reviewed ticket, plan, slice or cumulative scope. |
| `round` | Gate round ordinal. |
| `role` | Assigned role or review seat. |
| `assignment` | Assignment identifier. |
| `attempt` | Attempt ordinal for that assignment. |
| `writer` | Identity of the assigned author of this original. |
| `decision` | Named decision and applicable criteria. |
| `binding` | Exact reviewed artifact, requirements and evidence identifiers, revisions or digests. |
| `status` | Handoff status: `COMPLETE` or `BLOCKED`. |
| `verdict` | For review records: `APPROVED`, `REQUEST_CHANGES` or `BLOCKED`. |
| `evidence` | List of mappings with `path` (retained relative original path) and `sha256` (digest of exact bytes). Raw evidence entries also carry `factoryBuild` and `factorySourceRevision` from the capturing session. |
| `factoryBuild` | Authoring session's `SOFTWARE_FACTORY_BUILD`, or `unknown`. |
| `factorySourceRevision` | Authoring session's `SOFTWARE_FACTORY_SOURCE_REVISION`, or `unknown`. |

Record original dispatch, outcome, verdict, artifact and evidence paths and their SHA-256 digests in the applicable binding or body; retain the originals at those paths. Paths in provenance and evidence are relative, not host-specific absolute paths. A digest alone does not establish authorship or approval. Match assignments, attempts, decisions and bindings to the dispatch and round before accepting a handoff.

`render(fields, body)` adds the current session's provenance, overriding supplied provenance fields. Each independently unavailable or malformed identity becomes `unknown`. `publish(path, text)` publishes complete UTF-8 bytes atomically without replacing an existing path; a collision fails. Preserve existing originals and their provenance on resume or copy; corrections use new paths and the current author's provenance. Historical unstructured records remain available for inspection only, not as machine-readable handoffs. This codec makes no gate or approval decisions.
