"""Obsidian vault tickets and intakes."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from support import ROOT
from support import factory_process
from support.cli import FACTORY, project


CONFIRMATION = '- Confirming phrase/event: "Yes, show me the local run summary and empty state."'


INTAKE = f'''---
entity: request-intake
version: 1.1
status: Confirmed
tags: [tickets-system, intake]
projectKey: DEM
created: 2026-10-01
source: planning chat
---
Request Intake ID: DEM-R-001
Title: Show run summary
Owner: Sam
Project Note: [[tickets-system/demo/project]]

Conversation Context:
- Source channel/session: planning chat 17
- Participants: Sam and Jo
- Date window: 2026-10-01

Conversation Evidence:
- Key user statements:
  - "Show the run summary even if there are no runs."
- Explicit constraints/preferences from user:
  - Local only
- Explicit non-goals from user (if any):
  - No remote sync

Confirmation Evidence (required when Interpretation status is `Confirmed`):
{CONFIRMATION}

System Understanding:
- Problem statement: Operators cannot see run counts.
- Desired outcomes: Operators can see a count including zero.
- Scope included: Local summary
- Scope excluded: Remote sync

Requirement Atoms (draft):
- Show the local run count to operators even when zero.

Assumptions to Validate:
- Local run records are readable.

Open Questions / Ambiguities:
- None

Demo contract (for delivery intake):
- Actor, action, and observable result: Operator opens summary and sees zero runs.
- Approved verification target and exposure (usable before the review gate; separate from release target if needed): Private local sandbox
- Steps or command to replay: Open Summary with an empty local run directory.
- Decision the result informs: Whether to enable the summary by default
- First show-or-rescope checkpoint: First local build
- Replay owner (one delivery ticket or verification-only integration checklist in the decomposition): DEM-T-001

Decomposition Proposal:
- Recommended path: Standalone Ticket(s)
- Proposed Ticket Candidates:
  - Show run summary as one independent change.

Traceability Plan:
- Evidence-to-requirement mapping:
  - Evidence: "even if there are no runs" -> Requirement atom: Display zero.

Readiness for Decomposition:
- Interpretation status: Confirmed
- Confirmation method: User explicit confirmation
- Decomposition decision: Ready
'''


SOURCE = 'Source intake: [[tickets-system/demo/intakes/DEM-R-001-run-summary]]'


EDGE = '''Scenario: Empty run directory
  Given no local runs
  When the operator opens Summary
  Then the count is zero
'''


TICKET = f'''---
entity: ticket
version: 1.4
status: Ready
type: Feature
tags: [tickets-system, ticket]
projectKey: DEM
epic:
created: 2026-10-01
---
Ticket ID: DEM-T-001
Title: Show run summary
Work Type: Feature
Traceability Mode: Standalone
Owner: Sam
Project Note: [[tickets-system/demo/project]]
{SOURCE}

Traceability:
- Standalone Rationale: The summary can ship independently.
- Standalone Local Success Criterion: Reduce missing counts from one to zero this week.

User Story:
As an operator, I want to see the run count, so that I can monitor progress.

Constraints/Assumptions:
- Read only local records.

Scope and ownership:
- Role: Delivery
- Outcome and implementation ownership: Sam owns the summary and local count.
- Excludes / other owners: Remote sync belongs to Jo.
- Dependencies: none
- Verification: Compare the summary with a controlled directory of two runs.

Acceptance Criteria (Gherkin):
Feature: Run summary

Scenario: Show local count
  Given two local runs
  When the operator opens Summary
  Then the count is two

{EDGE}
## Definition of Ready Checklist
- [x] Source intake is linked and records explicit user confirmation for this scope.
- [x] The linked intake confirms the Demo contract. If this is a prerequisite, Notes identify the increment it unblocks and the dependency evidence it must produce.
- [x] User story includes actor + behavior + outcome.
- [x] Constraints/assumptions are listed.
- [x] At least one happy path scenario exists.
- [x] At least one edge/failure/constraint scenario exists.
- [x] Traceability mode is set.
- [x] Mode-specific traceability fields are complete for the selected mode (Epic-Linked or Standalone).
- [x] Scope and ownership identify one coherent delivery outcome, exclusions, dependencies and verification, or identify an integration checklist with delivery owners for each required behavior.
- [x] Relevant sibling tickets and existing implementation were compared for overlap; ownership and shared-component conflicts are resolved.
- [x] `epic` frontmatter is set for Epic-Linked tickets and blank for Standalone tickets.
'''


ADR = '''# ADR-001-zero

## Status

Accepted

## Context

An empty folder shows nothing, and operators read that as a failure.

## Decision

The summary shows zero.

## Alternatives Considered

- Alternative: hide the summary
  - Pros: less text
  - Why not chosen: it looks like a failure

## Consequences

- Positive: operators see a count
- Negative/tradeoff: one more line on an empty screen
'''


def ticket_project(root):
    folder = project(root)
    templates = ROOT / 'resources/obsidian-vault/tickets-system/templates'
    shutil.copytree(templates, folder.parent / 'templates')
    return folder


class VaultFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory vault ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'planning'
        folder = ticket_project(self.root)
        (folder / 'intakes').mkdir()
        self.intake = folder / 'intakes/DEM-R-001-run-summary.md'
        self.ticket = folder / 'tickets/DEM-T-001-run-summary.md'
        self.intake.write_text(INTAKE)
        self.ticket.write_text(TICKET)

    def snapshot(self):
        return {p: (p.lstat().st_ctime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.base.rglob('*')}

    def validate(self, domain, identifier, status=0):
        before = self.snapshot()
        result = factory_process.run(
            [FACTORY, '--root', self.root, domain, 'validate', 'demo', identifier],
            cwd=self.base, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0)
        self.assertEqual(bool(report['violations']), status != 0)
        if not status:
            self.assertTrue(any(item.strip() for item in report['judgment_required']), report)
        return report


def start_ticket(root, ticket):
    """A project with this one Ready ticket and its source intake."""
    folder = ticket_project(root)
    (folder / 'intakes').mkdir()
    (folder / 'intakes/DEM-R-001-run-summary.md').write_text(INTAKE)
    (folder / f'tickets/{ticket}.md').write_text(TICKET.replace('DEM-T-001', ticket))
    return folder
