"""Closure routes: checklists, staging boundaries, legacy assessment and escalation."""
import json
from pathlib import Path
import sys

import yaml

from support.closure import FACTORY, ClosureFixture
from support.handoff import metadata

sys.path.insert(0, str(FACTORY.parent))
from factorylib._layout import layout
from factorylib.cli.gate import delivery_route


class ClosureRouteTest(ClosureFixture):
    def test_light_and_verification_only_checklist_require_current_final_approval(self):
        final = self.review('final', mode='light', approve=False)
        self.check('light', [final], status=1)
        self.approve_round(final['path'], evidence=self.final[1])
        result = self.check('light', [final])
        self.assertEqual(result['rounds'][0]['inspection']['inputs']['evidence'], [self.final[1]])
        self.check('checklist', [final], status=1)
        self.check('light', [final], architecture_drift=True, status=1)
        self.check('light', [final], replay_required='unknown', status=1)
        self.check('light', [final], checks=self.checks[:-1], status=1)
        for name, change in (('replay', {'status': 'unknown'}), ('setup', {'status': 'failed'}),
                             ('behavior', {'revision': self.base}), ('replay', {'evidence': self.requirements['path']})):
            with self.subTest(name=name, change=change):
                checks = [{**c, **change} if c['name'] == name else c for c in self.checks]
                self.check('light', [final], checks=checks, status=1)
        self.check('light', [{**final, 'revision': self.base}], status=1)
        self.commit_summary('Changed after approval\n')
        self.check('light', [final], status=1)

    def test_checklist_without_invented_worker(self):
        self.final[0]['proof'] = self.baseline_proof(self.final[1])
        final = self.review('final', mode='light', checklist=True)
        dispatch = metadata(Path(final['path']))['assignments'][0]['dispatch']
        sources = self.factory('assignment', 'context', dispatch)['review_sources']
        self.assertNotIn('Predecessor', json.dumps(sources))
        checklist = self.check('checklist', [final])
        prepared = self.prepare_closure(self.checks[1:])
        self.assertEqual(self.factory('closure', 'check', prepared['manifest'])['mode'], 'checklist')
        self.reports += 1
        self.assertEqual([c['name'] for c in checklist['checks']], ['setup', 'behavior', 'replay'])
        self.check('checklist', [final], review_mode='full', status=1)
        self.check('checklist', [final], test_correction=True, status=1)

    def test_full_checklist_for_nonowner_closes_only_its_own_verification(self):
        ticket, _ = self.tracked('Integration checklist', 'DEM-T-0010')
        route = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Integrated proof')
        self.factory(*route, status=1, violation='invalid_route')
        self.factory(*route, '--checklist', '--predecessor', 'absent', status=1, violation='invalid_route')
        self.factory(*route, '--checklist')
        final = self.review('final', checklist=True, approve=False)
        self.factory('dispatch', 'prepare', final['path'], 'independent', '--assignment', 'invalid',
                     '--attempt', '1', '--body', self.root / 'summary',
                     status=1, violation='review_seats')
        self.approve_round(final['path'], self.final[1], reserve=True)
        self.check('checklist', [final], review_mode='full', replay_required=False)
        valid = ticket.read_text()
        ticket.write_text(valid.replace('Role: Integration checklist', 'Role: Delivery'))
        self.factory('closure', 'check', self.root / 'closure.json', status=1, violation='invalid_route')
        self.done(ticket, 1)
        ticket.write_text(valid)
        self.done(ticket, 0)

    def test_absent_boundary_requires_staged_production_not_light_or_whole_ticket(self):
        self.tracked('Delivery', 'DEM-T-001')
        route = ('run', 'route', self.record, '--mode', 'light', '--reason', 'No executable or broader entrypoint')
        create = ('round', 'create', self.record)
        flags = ('1', '--decision', 'Produce', '--binding', 'a' * 64)
        self.factory(*route, status=1, violation='invalid_route')
        self.factory(*create, 'final', *flags, '--mode', 'light', status=1, violation='invalid_route')
        self.factory(*create, 'architecture', *flags, status=1, violation='invalid_route')
        self.assertEqual(self.factory('run', 'resume-check', self.record)['routes'], [])
        active = self.factory(*route, '--predecessor', 'absent')['route']
        self.assertEqual((active['mode'], active['predecessor']), ('full', 'absent'))
        self.assertTrue(active['staged'] and active['replay_required'])
        self.factory(*route, '--predecessor', 'absent')
        self.factory(*create, 'final', *flags, '--mode', 'light', status=1, violation='invalid_route')
        self.factory(*create, 'tests', *flags, status=1, violation='invalid_route')
        self.factory(*create, 'architecture', *flags)
        self.assertEqual(self.factory('run', 'resume-check', self.record)['routes'], [active])
        update = ('run', 'route', self.record, '--mode', 'full', '--reason', 'Operator docs', '--docs-required')
        self.assertEqual(self.factory(*update)['route']['predecessor'], 'absent')
        self.factory(*update, '--predecessor', 'present', status=1, violation='invalid_route')
        brief = self.delivery / 'ticket-run.md'
        fields = metadata(brief)
        fields['routes'][0]['staged'] = False
        brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('run', 'resume-check', self.record, status=1, violation='invalid_route')

    def test_legacy_route_requires_assessment_until_production_and_can_escalate(self):
        self.tracked('Delivery', 'DEM-T-002')
        route = ('run', 'route', self.record, '--mode', 'light', '--reason', 'Check summary')
        create = ('round', 'create', self.record, 'final', '1', '--mode', 'light',
                  '--decision', 'Produce', '--binding', 'a' * 64)
        self.factory(*route, '--predecessor', 'present')
        brief = self.delivery / 'ticket-run.md'

        def legacy():
            fields = metadata(brief)
            for event in fields['routes']:
                event.pop('predecessor', None)
            brief.write_text('---\n' + yaml.safe_dump(fields) + '---\n')

        legacy()
        self.factory(*create, status=1, violation='invalid_route')
        self.factory(*route, '--predecessor', 'present')
        self.factory(*create)
        legacy()
        history = self.factory('run', 'resume-check', self.record)['routes']
        self.assertNotIn('predecessor', self.factory(*route)['route'])
        self.factory(*route, '--predecessor', 'absent')
        resumed = self.factory('run', 'resume-check', self.record)['routes']
        self.assertEqual(resumed[:-1], history)
        self.assertTrue(resumed[-1]['staged'])
        # The former final gate is off the new route. The plan lacks an architecture round, not just its approval.
        self.factory('round', 'create', self.record, 'tests', '1', '--scope', 'plan',
                     '--decision', 'Plan the slices', '--binding', 'a' * 64)
        opened = layout('open', self.record, '--worktree', self.root)
        self.assertEqual(delivery_route(opened, metadata(brief), []), {('tests', 'plan'): (('architecture', 'ticket'), False)})

    def test_escalation_is_not_reversible_by_selecting_light(self):
        light = self.review('final', mode='light')
        self.review('architecture', number=3, verdict='REQUEST_CHANGES')
        self.gate(light, 1)
        self.check('light', [light], status=1)
        self.factory('run', 'route', self.record, '--mode', 'light', '--reason', 'Downgrade', status=1)

    def test_escalation_rejects_obsolete_dispatches_before_claim(self):
        body = self.root / 'body.md'
        body.write_text('Produce AC1')
        for gate, mode, flags in [('final', 'light', []), ('tests', 'full', ['--staged'])]:
            if gate == 'tests':
                self.review('architecture')
            path = self.factory('round', 'create', self.record, gate, '1', '--mode', mode,
                                '--decision', 'Produce', '--binding', 'a' * 64)['round']
            prepare = ('dispatch', 'prepare', path, 'author', '--body', body)
            d = self.factory(*prepare, '--assignment', gate, '--attempt', '1')
            self.factory('dispatch', 'inspect', d['dispatch'])
            self.factory('run', 'route', self.record, '--mode', 'full', '--reason', 'New risk', *flags)
            self.factory(*prepare, '--assignment', 'later', '--attempt', '2', status=1, violation='invalid_route')
            self.factory('dispatch', 'inspect', d['dispatch'], status=1, violation='invalid_route')
            self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'],
                         status=1, violation='invalid_route')
            self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())
            self.factory('dispatch', 'settle', d['dispatch'], '--authorized', '--never-launched',
                         '--reason', 'Never submitted before escalation')
            self.factory('run', 'resume-check', self.record)
