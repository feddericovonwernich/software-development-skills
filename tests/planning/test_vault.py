
from support.vault import CONFIRMATION, EDGE, INTAKE, SOURCE, TICKET, VaultFixture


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


class FactoryVaultTest(VaultFixture):
    def test_confirmed_and_ready_still_require_judgment(self):
        project = self.ticket.parents[1] / 'project.md'
        templates = project.parents[1] / 'templates'
        for path, domains in ((project, ('intake', 'ticket')), (templates, ('ticket',))):
            saved = path.rename(path.with_suffix('.saved'))
            path.symlink_to(saved)
            for domain in domains:
                report = self.validate(domain, 'DEM-R-001' if domain == 'intake' else 'DEM-T-001', 1)
                self.assertEqual(report['violations'][0]['code'], 'unsafe_path')
            path.unlink()
            saved.rename(path)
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

    def test_ready_requires_confirmed_interpretation_and_replay_steps(self):
        for missing in ('Interpretation status: Confirmed', 'Open Summary with an empty local run directory.'):
            with self.subTest(missing=missing):
                self.intake.write_text(INTAKE.replace(missing, ''))
                self.validate('intake', 'DEM-R-001', 1)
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
        report = self.validate('ticket', 'DEM-T-001', 1)
        self.assertTrue(report['violations'][0]['message'])
        alias = self.intake.with_name('DEM-R-001-wrong-slug.md')
        alias.symlink_to(self.intake)
        self.assertIn('does not resolve', self.validate('ticket', 'DEM-T-001', 1)['violations'][0]['message'])
        alias.unlink()
        (self.intake.parent.parent / 'alias').symlink_to(self.intake.parent, target_is_directory=True)
        self.ticket.write_text(TICKET.replace('intakes/DEM-R-001-run-summary', 'alias/DEM-R-001-run-summary'))
        mismatch, = self.validate('ticket', 'DEM-T-001', 1)['violations']
        self.assertEqual(mismatch['code'], 'invalid_ticket')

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
