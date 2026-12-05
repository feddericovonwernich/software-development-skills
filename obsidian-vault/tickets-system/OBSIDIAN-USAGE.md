# Obsidian Usage for Tickets System

Purpose
Use Obsidian-native markdown conventions to improve navigation, traceability, and readability of epics/tickets without changing governance or schema rules.

Scope boundaries
- Governance rules: `REQUIREMENTS-CONSTITUTION.md` and `TICKETS-CONSTITUTION.md`
- Field schema and required sections: templates in `templates/`
- Obsidian formatting/navigation conventions: this file

## 1) Authoring profile (core)

Use Obsidian Flavored Markdown (OFM):
- Internal references: `[[wikilinks]]`
- External references: `[label](https://...)`
- Headings and checklists for structure and readiness
- Optional callouts for concise status/risk summaries

Keep writing minimal and LLM-friendly:
- Prefer short bullets and explicit values
- Avoid decorative formatting
- Do not add new required schema fields outside templates

## 2) Link conventions

Required link behavior:
- `Project Note` should be a wikilink when project note exists
- Epic-linked tickets must include `Parent Epic Note: [[...]]`
- Epics may include `Child Tickets (wikilinks)` as an optional helper; backlinks/search remain canonical discovery

Recommended patterns:
- Link dependencies and design references as `[[...]]` when inside vault
- Keep link text stable and note titles deterministic

## 3) Frontmatter usage

Frontmatter is for indexing/navigation, not requirement governance.
Recommended properties in epic/ticket notes are only those defined by the active templates:
- `entity`
- `version`
- `status`
- `type` (tickets)
- `tags`
- `projectKey`
- `epic` (tickets; blank if standalone)
- `created`

Do not introduce additional required frontmatter fields outside templates.

Conflict rule:
- For requirement evaluation (behavior, actors, constraints, outcomes), template body content is authoritative.
- For parent-epic linkage, ticket frontmatter `epic:` is authoritative.
- For lifecycle state, frontmatter `status` is authoritative; body `Status:` (if present) must mirror it.

## 4) Ticket and epic navigation workflow

Preferred workflow:
1. Open project note
2. Jump to active epic via wikilink
3. Navigate to child tickets through epic links or backlinks
4. Validate DoR checklist in each note
5. Use backlinks/search to ensure traceability completeness

## 5) Optional enhancements

These are optional and should not be required for baseline usage.

### Optional: Bases (`.base`)
Use Bases views for portfolio-style tracking:
- Suggested columns: `entity`, `status`, `type`, `projectKey`, `epic`, `file.name`, `file.mtime`
- Suggested filters: only notes under `tickets-system/`

### Optional: Canvas (`.canvas`)
Use Canvas for visual mapping:
- Project -> Epic -> Ticket graph
- Distinct colors by note type (project/epic/ticket)
- Keep canvas as navigation aid, not source of truth

## 6) Anti-patterns

Avoid:
- Replacing template structure with free-form prose
- Using only plain text IDs when note links exist
- Copying governance policy into templates/examples
- Overusing callouts/formatting that hurts LLM extraction

## 7) Minimal snippet examples

Epic link snippet:
- `Project Note: [[ONB Project]]`
- `Child Tickets (wikilinks, optional helper): [[ONB-T-447-persist-onboarding-progress]]`

Ticket link snippet:
- `Project Note: [[ONB Project]]`
- `Parent Epic Note: [[ONB-E-012-improve-first-time-onboarding-completion]]`

## 8) Adoption checklist

- [ ] New notes use current template versions
- [ ] Internal references use wikilinks
- [ ] Epic-linked tickets include parent epic note link
- [ ] Frontmatter is present and minimal
- [ ] Governance/template/usage responsibilities remain separated
