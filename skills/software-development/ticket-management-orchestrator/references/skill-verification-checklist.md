# Skill Verification Checklist

- [ ] Skill lives under `skills/software-development/ticket-management-orchestrator/`.
- [ ] Frontmatter name is `ticket-management-orchestrator`.
- [ ] `project-architecture-design` is the full-path architecture dependency.
- [ ] Ticket statuses include `Blocked`.
- [ ] Ticket status sync rules are explicit.
- [ ] Milestone commit policy is explicit.
- [ ] Templates and references exist.
- [ ] Intake, risk classification and capability preflight happen before status changes.
- [ ] Light requires one independent final review; full requires contextual and fresh approval at each gate.
- [ ] Test changes invalidate affected approvals; re-review is required.
- [ ] Run evidence is local under `.sdlc/orchestrations/`; durable decisions are logged once at closure, if any.
