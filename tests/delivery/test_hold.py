import json
import unittest

from support import factory_process
from support import rounds
from support.cli import FACTORY


class FactoryHoldTest(unittest.TestCase):
    setUp = rounds.RoundFixture.setUp
    factory = rounds.RoundFixture.factory

    def holds(self):
        return self.factory('hold', 'inspect', self.record)['holds']

    def capture(self):
        source = self.root / 'target.json'
        source.write_text(json.dumps({'attempt': 'replay-1', 'target': 'ledger',
                                      'observation': 'no outstanding transactions'}))
        return self.factory('evidence', 'capture', self.record, source,
                            'code/round-01/evidence/target.json')

    def schedule(self):
        manifest = self.root / 'schedule.json'
        tickets = [{'id': ticket, 'status': 'Ready', 'confirmed': True, 'planning_verified': True,
                    'dependencies': [], 'writes': [str(self.root / ticket)], 'effects': [effect],
                    'active': False, 'queue': None, 'pi_authorized': False}
                   for ticket, effect in [('DEM-T-002', 'ledger'), ('DEM-T-003', 'archive')]]
        manifest.write_text(json.dumps({'limit': 2, 'tickets': tickets, 'holds': self.holds()}))
        return self.factory('schedule', 'candidates', manifest)

    def test_resume_keeps_conflicting_work_held_until_authorized_resolution(self):
        self.factory('hold', 'record', self.record, 'replay-1', '--effect', 'ledger')
        self.factory('hold', 'record', self.record, 'replay-2', '--effect', 'archive')
        self.factory('run', 'resume-check', self.record, status=1)
        held = self.schedule()
        self.assertEqual(held['eligible'], [])
        self.assertEqual(set(held['held']), {'DEM-T-002', 'DEM-T-003'})

        evidence = self.capture()
        resolve = ('hold', 'resolve', self.record, 'replay-1')
        proof = ('--evidence', evidence['path'], '--sha256', evidence['sha256'])
        for incomplete in (proof, ('--authorized',)):
            with self.subTest(options=incomplete):
                result = factory_process.run([FACTORY, '--root', self.root, *resolve, *incomplete],
                                        cwd=self.root, capture_output=True, text=True, timeout=10)
                self.assertIn(result.returncode, (1, 2), result.stdout + result.stderr)
                self.assertTrue(json.loads(result.stdout)['violations'])
        self.factory(*resolve, '--authorized', '--evidence', 'code/round-01/evidence/missing.json',
                     '--sha256', evidence['sha256'], status=1)
        self.factory(*resolve, '--authorized', '--evidence', evidence['path'], '--sha256', '0' * 64,
                     status=1)
        self.assertEqual(self.schedule()['eligible'], [])

        self.factory(*resolve, *proof, '--authorized')
        self.factory('run', 'resume-check', self.record, status=1)
        self.assertCountEqual(self.holds(), [
            {'attempt': 'replay-1', 'effects': ['ledger'], 'state': 'resolved'},
            {'attempt': 'replay-2', 'effects': ['archive'], 'state': 'unknown'},
        ])
        released = self.schedule()
        self.assertEqual(released['eligible'], ['DEM-T-002'])
        self.assertIn('DEM-T-003', released['held'])
        self.factory(*resolve, *proof, '--authorized', status=1)
        self.factory('hold', 'record', self.record, 'replay-1', '--effect', 'archive', status=1)
        self.assertEqual(self.schedule(), released)

    def test_renewal_preserves_lost_proof_history_and_uses_only_latest_resolution(self):
        self.factory('hold', 'record', self.record, 'effect-1', '--effect', 'target')
        source = self.root / 'proof'
        for n in (1, 2):
            source.write_text(str(n))
            path = f'code/round-01/evidence/proof{n}'
            item = self.factory('evidence', 'capture', self.record, source, path)
            self.factory('hold', 'resolve', self.record, 'effect-1', '--authorized',
                         '--evidence', path, '--sha256', item['sha256'])
            self.assertEqual(self.holds()[0]['state'], 'resolved')
            if n == 1:
                original = self.delivery / 'holds/event-000002.md'
                saved = original.read_bytes()
                (self.delivery / path).unlink()
                self.assertEqual(self.holds()[0]['state'], 'unknown')
        self.assertEqual(original.read_bytes(), saved)
        self.factory('run', 'resume-check', self.record)
        (self.delivery / path).unlink()
        (self.delivery / 'code/round-01/evidence/proof1').write_text('1')
        self.assertEqual(self.holds()[0]['state'], 'unknown')

    def test_recreated_attempt_cannot_reset_or_narrow_unresolved_effects(self):
        record = ('hold', 'record', self.record, 'replay-1', '--effect', 'archive')
        self.factory(*record, '--effect', 'ledger')
        self.factory(*record, '--effect', 'ledger', status=1)
        self.factory(*record, status=1)
        self.factory('run', 'resume-check', self.record, status=1)
        hold, = self.holds()
        self.assertEqual(hold['attempt'], 'replay-1')
        self.assertEqual(hold['state'], 'unknown')
        self.assertCountEqual(hold['effects'], ['archive', 'ledger'])

    def test_resolution_rejects_matching_bytes_outside_pinned_delivery(self):
        self.factory('hold', 'record', self.record, 'replay-1', '--effect', 'ledger')
        evidence = self.capture()
        retained = self.delivery / evidence['path']
        retained.unlink()
        retained.symlink_to(self.root / 'target.json')
        for path in ('../../../target.json', str(self.root / 'target.json'), evidence['path']):
            with self.subTest(path=path):
                self.factory('hold', 'resolve', self.record, 'replay-1', '--authorized',
                             '--evidence', path, '--sha256', evidence['sha256'], status=1)
        self.assertEqual(self.holds(), [{'attempt': 'replay-1', 'effects': ['ledger'], 'state': 'unknown'}])

    def test_record_requires_original_ignored_pin_and_safe_attempt(self):
        copy = self.delivery / 'copy.json'
        copy.write_bytes(self.record.read_bytes())
        self.factory('hold', 'record', copy, 'replay-1', '--effect', 'ledger', status=1)
        self.factory('hold', 'record', self.record, '../escape', '--effect', 'ledger', status=1)
        self.assertEqual(self.holds(), [])
        ledger = self.delivery / 'holds'
        ledger.symlink_to(self.root)
        self.factory('hold', 'inspect', self.record, status=1, violation='unsafe_path')
        ledger.unlink()
        ledger.mkdir()
        (ledger / 'event-000002.md').touch()
        self.factory('hold', 'inspect', self.record, status=1, violation='hold_invalid')
        (self.root / '.gitignore').unlink()
        self.factory('hold', 'record', self.record, 'replay-1', '--effect', 'ledger', status=1)
