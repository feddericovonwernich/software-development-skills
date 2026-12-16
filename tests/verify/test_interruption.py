import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from verification.delivery import digest
from verification.scenarios import interruption as fault


class RecoveryTest(unittest.TestCase):
    def test_recovery_requires_the_original_unaccepted_seat_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp)
            root = checkout / 'run'
            folder = root / 'architecture/round-02'
            dispatch = folder / 'review/contextual-a/attempt-01/dispatch.md'
            dispatch.parent.mkdir(parents=True)
            dispatch.write_text('review inputs')
            verdict = dispatch.with_name('verdict.md')
            verdict.write_text('approved')
            publication = dict(dispatch_sha256=digest(dispatch), outcome_sha256=digest(verdict))
            verdict.with_name('verdict.md.receipt.json').write_text(json.dumps(publication))
            control = root / 'review-control/series'
            control.mkdir(parents=True)
            start = control / 'start.json'
            assignment = dict(run=root.name, gate='architecture', name='reviewer', dispatch=str(dispatch), verdict=str(verdict),
                              host_start=str(start), dispatch_digest=digest(dispatch))
            start.write_text(json.dumps(assignment))
            host = control / 'start.json.host.json'
            identity = dict(session='reviewer', name='reviewer', pane='w1:p2', workspace='w1',
                            instance=dict(pid=10, scope='test', start='100'), reservationDigest=digest(start))
            host.write_text(json.dumps(identity))
            settlement = control / 'review.1.settled.json'
            settlement.write_text(json.dumps(dict(**identity, assignment=assignment, hostDigest=digest(host),
                                                  verdictDigest=digest(verdict))))
            incomplete = {**identity, 'instance': {}}
            host.write_text(json.dumps(incomplete))
            bad = dict(**incomplete, assignment=assignment, hostDigest=digest(host), verdictDigest=digest(verdict))
            self.assertTrue(fault.digest_mismatch(bad, start, host, dispatch, verdict, start))
            host.write_text(json.dumps(identity))
            before = checkout / 'before-interruption.md'
            seat = dict(role='contextual-a', dispatch=str(dispatch))
            def save(path, *seats):
                path.write_text('---\n' + json.dumps(dict(assignments=seats)) + '\n---\n')
            save(before, seat)
            brief = root / 'ticket-run.md'
            brief.write_text('---\n' + json.dumps({'rounds': [str(folder / 'round.md')]}) + '\n---\n')
            ledger = [dict(kind='interrupt_intent', time='t', settlement=str(settlement.relative_to(root)),
                           checkout=str(checkout), before_sha256=digest(before), settlement_sha256=digest(settlement),
                           verdict_sha256=digest(verdict), publication_sha256=digest(verdict.with_name('verdict.md.receipt.json'))),
                      dict(kind='interrupted', intent='t', session='reviewer'),
                      dict(kind='acceptance')]
            accepted = dict(seat, outcome_sha256=digest(verdict))
            closure = dict(mode='full', rounds=[dict(gate='code')])
            with patch.object(fault.delivery, 'current', return_value=(root, closure)):
                def check():
                    fault.verify(checkout, {}, ledger, checkout)
                save(folder / 'round.md', accepted)
                check()
                linked = brief.read_text()
                brief.write_text('---\nrounds: []\n---\n')
                with self.assertRaisesRegex(ValueError, 'final ticket history'):
                    check()
                brief.write_text(linked)
                receipt = verdict.with_name('verdict.md.receipt.json')
                receipt.write_text(json.dumps(publication, indent=2))
                with self.assertRaisesRegex(ValueError, 'recover'):
                    check()
                receipt.write_text(json.dumps(publication))
                save(folder / 'round.md', accepted, accepted)
                with self.assertRaises(ValueError):
                    check()
                save(folder / 'round.md', accepted)
                verdict.write_text('different decision')
                with self.assertRaisesRegex(ValueError, 'publication'):
                    check()

    def test_uncertain_stop_cannot_be_repeated_or_count_as_recovery(self):
        ledger = [dict(kind='started'), dict(kind='interrupt_intent')]
        with self.assertRaises(ValueError):
            fault.interrupt(None, {}, ledger, None, 5)
        with self.assertRaises(ValueError):
            fault.verify(None, {}, ledger, None)

    def test_interruption_cannot_overlap_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp, fault._locked(tmp):
            with self.assertRaises(BlockingIOError), fault._locked(tmp):
                self.fail('Cannot interrupt while the directory lock is held')

    def test_foreign_pid_namespace_is_not_a_target(self):
        with self.assertRaisesRegex(ValueError, 'process scope'):
            fault._target({'instance': {'scope': 'foreign', 'pid': 100}}, Path('/tmp'))
