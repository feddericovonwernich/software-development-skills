"""TicketDelivery's upgrade rules (delivery/ticket/model/upgrade.py), asked with plain values.

The commands that read the records are tested by the other modules here; these tests pin each
rule on its own.
"""
import sys
from types import SimpleNamespace
import unittest

from support.cli import FACTORY
from support.ticket import DIGEST, SETTLED, never, refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.delivery import ticket as model


class UpgradeTest(unittest.TestCase):
    UUID = '12345678-abcd-4def-8123-567812345678'
    BINDING = dict(dispatch='/d', execution_id='e')
    RESERVATION = dict(BINDING, build='sha256:b', session=dict(id='s'), pane='w1:p2', previous=None)
    RECEIPT = dict(upgrade_sha256=DIGEST, pane='w1:p2', build='sha256:b', instance='i', session=dict(id='s', path='/f'))

    def current(self, **changed):
        fields = dict(reservation=self.RESERVATION, digest=DIGEST, receipt=None, receipt_sha=None, sent=False, index=1)
        return SimpleNamespace(**{**fields, **changed})

    def test_history_consistency(self):
        pane = lambda value: value.startswith('w')  # noqa: E731
        model.check_upgrade_reservation(self.RESERVATION, None, self.BINDING, pane)
        for changed in (dict(previous='x'), dict(execution_id='f'), dict(build='b'), dict(build=None), dict(session=None),
                        dict(session={}), dict(pane=None), dict(pane='p')):
            with self.subTest(changed=changed):
                refuses(self, 'upgrade_held', model.check_upgrade_reservation, {**self.RESERVATION, **changed}, None,
                        self.BINDING, pane)
        # A prompted startup is followed only by one of another build.
        model.check_upgrade_reservation(self.RESERVATION, None, self.BINDING, pane, prompted='sha256:a')
        refuses(self, 'upgrade_held', model.check_upgrade_reservation, self.RESERVATION, None, self.BINDING, pane, prompted='sha256:b')
        for session in (dict(id='s'), dict(id='s', path='/f')):
            model.check_upgrade_receipt(self.RECEIPT, DIGEST, dict(self.RESERVATION, session=session))
        for changed in (dict(upgrade_sha256='b'), dict(pane='w1:p3'), dict(build='sha256:c'), dict(instance=''), dict(session=None),
                        dict(session=dict(id='s')), dict(session=dict(id='t', path='/f'))):
            with self.subTest(changed=changed):
                refuses(self, 'upgrade_held', model.check_upgrade_receipt, {**self.RECEIPT, **changed}, DIGEST,
                        self.RESERVATION)
        model.check_upgrade_prompt(self.RECEIPT, 'r', lambda: dict(started_sha256='r'))
        refuses(self, 'upgrade_held', model.check_upgrade_prompt, None, None, never)
        refuses(self, 'upgrade_held', model.check_upgrade_prompt, self.RECEIPT, 'r', lambda: dict(started_sha256='s'))
        model.require_current_build(self.RESERVATION, 'sha256:b')
        refuses(self, 'upgrade_held', model.require_current_build, self.RESERVATION, 'sha256:c')

    def test_stale_host(self):
        sent = self.current(sent=True, receipt=self.RECEIPT)
        model.require_upgrade_host(sent, DIGEST, 'i')
        for current, token, instance in ((None, DIGEST, 'i'), (self.current(), DIGEST, 'i'), (sent, 'b', 'i'),
                                         (sent, DIGEST, 'j')):
            with self.subTest(current=current, token=token, instance=instance):
                refuses(self, 'execution_stale', model.require_upgrade_host, current, token, instance)
        model.require_upgraded_session('w1:p2', 'w1:p2', 'working', SETTLED)
        refuses(self, 'execution_stale', model.require_upgraded_session, 'w1:p1', 'w1:p2', 'idle', SETTLED)
        refuses(self, 'execution_stale', model.require_upgraded_session, 'w1:p2', 'w1:p2', 'missing', SETTLED)

    def test_attach(self):
        session = dict(id='s', path='/f')
        args = ('ticket_orchestrator', DIGEST, 'i', '/w', '/w', session)
        for reserved in (dict(id='s'), session):
            model.require_attachable(self.current(reservation=dict(self.RESERVATION, session=reserved)), *args,
                                     caller=lambda: 'w1:p2', matches=lambda: True)
        for current, token, instance in ((None, DIGEST, 'i'), (self.current(), 'b', 'i'), (self.current(), DIGEST, '')):
            with self.subTest(current=current, token=token, instance=instance):
                refuses(self, 'upgrade_held', model.require_attachable, current, 'ticket_orchestrator', token, instance, '/w', '/w', session,
                        caller=lambda: 'w1:p2', matches=lambda: True)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), *args[:5], dict(session, id='t'),
                caller=lambda: 'w1:p2', matches=lambda: True)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(receipt=self.RECEIPT), *args,
                caller=never, matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), 'worker', *args[1:],
                caller=never, matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), *args,
                caller=lambda: 'w1:p3', matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), *args[:3], '/v', '/w', session,
                caller=lambda: 'w1:p2', matches=never)
        refuses(self, 'upgrade_held', model.require_attachable, self.current(), *args,
                caller=lambda: 'w1:p2', matches=lambda: False)
        self.assertEqual(model.upgrade_receipt(self.current(), session, 'i'),
                         dict(upgrade_sha256=DIGEST, pane='w1:p2', session=session, instance='i', build='sha256:b'))

    def test_plan(self):
        for owner in (dict(session_id='s'), dict(session='/s')):
            model.require_native_owner(owner)
        refuses(self, 'upgrade_held', model.require_native_owner, dict(pane='w1:p1'))
        model.require_upgrade_pin([dict(dispatch='/d')], '/d')
        for history in ([], [dict(dispatch='/e')], [dict(dispatch='/d', handoff={})]):
            with self.subTest(history=history):
                refuses(self, 'upgrade_held', model.require_upgrade_pin, history, '/d')
        model.require_original_host(dict(id=self.UUID), lambda: 'sha256:b', never)
        model.require_original_host(dict(id=self.UUID, path='/f'), lambda: 'sha256:b', lambda: True)
        for session in (None, dict(path='/f')):
            refuses(self, 'upgrade_held', model.require_original_host, session, never, never)
        refuses(self, 'upgrade_held', model.require_original_host, dict(id=self.UUID), lambda: 'unknown', never)
        refuses(self, 'upgrade_held', model.require_original_host, dict(id='s'), lambda: 'sha256:b', never)
        refuses(self, 'upgrade_held', model.require_original_host, dict(id=self.UUID, path='/f'), lambda: 'sha256:b',
                lambda: False)
        model.require_upgradable_delivery(dict(violations=[dict(code='outcome_missing')]))
        for delivery in ({}, dict(violations=[], questions=[1]), dict(violations=[dict(code='effect_unknown')])):
            with self.subTest(delivery=delivery):
                refuses(self, 'upgrade_held', model.require_upgradable_delivery, delivery)

    def test_action_choice(self):
        received = self.current(receipt=self.RECEIPT)
        prompted, here, later = self.current(receipt=self.RECEIPT, sent=True), 'sha256:b', 'sha256:c'
        for status in ('idle', 'working', 'missing'):
            self.assertEqual(model.upgrade_hold(prompted, status, here)[0], 'reconcile_prompt')
        for current in (None, prompted):  # The original session, or the one an earlier upgrade restarted.
            self.assertEqual(model.upgrade_hold(current, 'working', later)[0], 'wait')
            self.assertEqual(model.upgrade_hold(current, 'blocked', later)[0], 'wait')
            self.assertIsNone(model.upgrade_hold(current, 'idle', later))
            self.assertEqual(model.upgrade_action(current, 'idle', SETTLED, {'w1:p2': {}}, later)[0], 'stop_required')
            self.assertEqual(model.upgrade_action(current, 'missing', SETTLED, {'w1:p9': {}}, later), ('resume', None))
            refuses(self, 'upgrade_held', model.upgrade_action, current, 'unknown', SETTLED, {}, later)
        self.assertIsNone(model.upgrade_hold(received, 'idle', here))
        self.assertEqual(model.upgrade_action(received, 'done', SETTLED, {}, here), ('prompt', None))
        self.assertEqual(model.upgrade_action(received, 'done', SETTLED, {}, later)[0], 'stop_required')
        for startup in (self.current(), received):
            self.assertEqual(model.upgrade_action(startup, 'missing', SETTLED, {'w1:p9': {}}, here), ('resume', None))
        for build in (here, later):  # Something may still run in the pane of a startup, whatever the build is now.
            for startup in (self.current(), received, prompted):
                refuses(self, 'upgrade_held', model.upgrade_action, startup, 'missing', SETTLED, {'w1:p2': {}}, build)
            refuses(self, 'upgrade_held', model.upgrade_action, self.current(), 'idle', SETTLED, {}, build)
        model.require_prompt_target(received, 'w1:p2', 'idle', lambda: ('idle', 'w1:p2'))
        refuses(self, 'upgrade_held', model.require_prompt_target, received, 'w1:p3', 'idle', never)
        refuses(self, 'upgrade_held', model.require_prompt_target, received, 'w1:p2', 'idle', lambda: ('done', 'w1:p2'))
        model.require_startup_pane('w1:p4', {'w1:p4': {}}, {}, lambda: True)
        refuses(self, 'upgrade_held', model.require_startup_pane, 'w1:p4', {}, {}, never)
        refuses(self, 'upgrade_held', model.require_startup_pane, 'w1:p4', {'w1:p4': {}}, {'w1:p4': {}}, never)
        refuses(self, 'upgrade_held', model.require_startup_pane, 'w1:p4', {'w1:p4': {}}, {}, lambda: False)
        self.assertEqual(model.upgrade_reservation(self.BINDING, 'sha256:c', dict(id='s'), 'w1:p4', None),
                         ('', dict(self.BINDING, build='sha256:c', session=dict(id='s'), pane='w1:p4', previous=None)))
        suffix, reservation = model.upgrade_reservation(self.BINDING, 'sha256:c', dict(id='s'), 'w1:p4', self.current())
        self.assertEqual((suffix, reservation['previous']), ('.2', DIGEST))


if __name__ == '__main__':
    unittest.main()
