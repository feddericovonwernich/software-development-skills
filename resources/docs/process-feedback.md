# Process feedback

One original `<assignment>.md` per authorized assignment has YAML frontmatter `assignment`, `writer`, `run`, `ticket`, `role`, and a nonempty `entries` list. Each entry contains `id` (`<assignment>:<positive-sequence>`), `actor_role` (`<writer>/<role>`), `run`, `ticket`, `observation`, `impact`, `affected_tool`, and optional `suggestion`. Validation compares file identity to an assignments JSON object:

```json
{"assignments":[{"assignment":"author-1","writer":"alice","run":"run-1","ticket":"PROJ-T-001","role":"author"}]}
```

`feedback collect ROOT` projects only allowlisted fields from existing originals; `feedback validate ROOT --assignments FILE` also checks authorized writer/assignment and duplicate IDs. It does not scan missing files or create entries. Sanitize originals before sharing; the validator rejects common credential patterns but cannot guarantee arbitrary text contains no secret.
