import json
from pathlib import Path
import shutil
import tempfile
import unittest

import factory_process
from test_factory_cli import FACTORY, project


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

PI = (TICKET.replace('DEM-T-001', 'DEM-PI-001').replace('version: 1.4', 'version: 1.0')
      .replace('status: Ready', 'status: Draft\nqueue: process-improvement')
      .replace('Feature', 'Enhancement', 2).replace(SOURCE, '') + '''
## Sanitized Evidence
- Feedback entry IDs: review-17:1
  - Actor/role: reviewer
  - Run and ticket: run 17, DEM-T-001
  - Observation: The review tool omitted zero counts.
  - Impact: Reviewers repeated empty runs.
  - Affected instruction or tool: Local run summary
''')


def ticket_project(root):
    folder = project(root)
    templates = Path(__file__).resolve().parents[1] / 'obsidian-vault/tickets-system/templates'
    shutil.copytree(templates, folder.parent / 'templates')
    return folder


class FactoryVaultTest(unittest.TestCase):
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

    def test_confirmed_and_ready_still_require_judgment(self):
        self.validate('intake', 'DEM-R-001')
        self.validate('ticket', 'DEM-T-001')

    def test_confirmation_must_be_recorded_in_linked_intake(self):
        for evidence in ('', '- Confirming phrase/event: "..."',
                         '- Or compact Q&A confirmation summary:\n  - Question asked: Show counts?'):
            with self.subTest(evidence=evidence):
                self.intake.write_text(INTAKE.replace(CONFIRMATION, evidence))
                self.validate('intake', 'DEM-R-001', 1)
                self.validate('ticket', 'DEM-T-001', 1)

    def test_confirmed_body_cannot_override_draft_intake(self):
        self.intake.write_text(INTAKE.replace('status: Confirmed', 'status: Draft', 1))
        self.validate('intake', 'DEM-R-001', 1)
        self.validate('ticket', 'DEM-T-001', 1)

    def test_ready_requires_completed_checklist(self):
        self.ticket.write_text(TICKET.replace('[x] Relevant sibling', '[ ] Relevant sibling'))
        self.validate('ticket', 'DEM-T-001', 1)

    def test_ready_requires_confirmed_interpretation(self):
        self.intake.write_text(INTAKE.replace('Interpretation status: Confirmed',
                                              'Interpretation status: Unconfirmed'))
        self.validate('ticket', 'DEM-T-001', 1)

    def test_conflicting_filename_ids(self):
        self.intake.rename(self.intake.with_name('DEM-R-002-run-summary.md'))
        self.validate('intake', 'DEM-R-001', 1)
        self.validate('intake', 'DEM-R-002', 1)

    def test_ticket_filename_must_match_body(self):
        self.ticket.rename(self.ticket.with_name('DEM-T-002-run-summary.md'))
        self.validate('ticket', 'DEM-T-001', 1)
        self.validate('ticket', 'DEM-T-002', 1)

    def test_source_must_resolve_to_actual_intake_path(self):
        self.ticket.write_text(TICKET.replace('intakes/DEM-R-001-run-summary',
                                              'intakes/DEM-R-001-wrong-slug'))
        self.validate('ticket', 'DEM-T-001', 1)

    def test_ready_ticket_requires_complete_story_traceability_and_scenarios(self):
        for old, new in (
            ('tickets-system/demo/project', 'tickets-system/other/project'),
            ('As an operator', 'As a [ACTOR]'),
            ('epic:', 'epic: DEM-E-001'),
            ('Then the count is zero', 'Then ...'),
            (EDGE, ''),
        ):
            with self.subTest(field=old):
                self.ticket.write_text(TICKET.replace(old, new))
                self.validate('ticket', 'DEM-T-001', 1)

    def test_epic_link_must_resolve_to_parent(self):
        linked = TICKET.replace('epic:', 'epic: DEM-E-001').replace(
            'Traceability Mode: Standalone', 'Traceability Mode: Epic-Linked')
        start = linked.index('- Standalone Rationale:')
        self.ticket.write_text(linked[:start] + '''- Parent Epic Note: [[tickets-system/demo/epics/DEM-E-001-monitoring]]
- Contribution to Epic Outcome: Show local progress.

''' + linked[linked.index('User Story:'):])
        self.validate('ticket', 'DEM-T-001', 1)

    def test_external_symlink_is_not_an_intake_or_a_valid_source(self):
        outside = self.intake.rename(self.base / self.intake.name)
        self.intake.symlink_to(outside)
        self.validate('intake', 'DEM-R-001', 1)
        self.validate('ticket', 'DEM-T-001', 1)

    def test_pi_requires_separate_delivery_authorization_even_when_ready(self):
        proposal = self.ticket.with_name('DEM-PI-001-run-summary.md')
        ready = PI.replace('status: Draft', 'status: Ready')
        for invalid in (PI, ready, ready.replace('\nTraceability:', f'{SOURCE}\n\nTraceability:'),
                        PI.replace('queue: process-improvement\n', ''),
                        PI.split('## Sanitized Evidence')[0]):
            with self.subTest(proposal=invalid):
                proposal.write_text(invalid)
                self.validate('ticket', 'DEM-PI-001', 1)
