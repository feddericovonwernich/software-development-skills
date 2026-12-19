"""Dependencies: holds, retirements and reservations between dependent dispatches."""
import json
from pathlib import Path
import subprocess

from guards.rules.tests import process_policy
from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import digest, metadata


class ClosureDependencyTest(ClosureFixture):
    def test_dependency_retry_holds_creation_and_launch_but_not_unrelated_work(self):
        architecture = self.review('architecture')
        tests = self.review('tests', prerequisite='test-matrix')
        code = self.review('code', approve=False, prerequisite='implement')
        prepare = ('dispatch', 'prepare', code['path'], 'fresh-b', '--writer', 'reader', '--assignment', 'review',
                   '--attempt', '1', '--body', self.root / 'body.md')
        pending = self.factory(*prepare)
        def retry(key, state, assignment='author-1'):
            self.factory('retry', 'record', self.record, key, '--assignment', assignment,
                         '--attempt', '1', '--disposition', state)
        retry('test-matrix', 'unknown')
        self.gate(tests, 1)
        self.factory('dispatch', 'inspect', pending['dispatch'], status=1, violation='invalid_gate')
        reserve = ('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'])
        self.factory(*reserve, status=1, violation='invalid_gate')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.bound_review('code', 'ticket', 5, 'full', self.final[0], self.originals['code', 'ticket'],
                          violation='invalid_gate')
        retry('test-matrix', 'resolved')
        retry('implement', 'unknown')
        self.factory(*reserve, status=1, violation='invalid_gate')
        retry('implement', 'resolved')
        # ADR-017: author-1 is dispatched under other prerequisites, so an unrelated record names its own attempt.
        retry('unrelated', 'unknown', 'unrelated-1')
        self.factory(*reserve)
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--reason', 'Reader exited')
        current = self.bound_review('code', 'ticket', 5, 'full', self.final[0], self.originals['code', 'ticket'])
        self.approve_round(current, self.final[1], reserve=True)
        code.update(path=str(current), binding=metadata(current)['binding'], manifest=metadata(current)['manifest'])
        self.gate(code, 1)
        retry('unrelated', 'resolved', 'unrelated-1')
        self.gate(code)
        self.check('full', [architecture, tests, code])

    def test_code_review_launch_waits_for_test_correction(self):
        self.review('architecture')
        self.review('tests')
        code = self.review('code', approve=False)
        prepare = ('dispatch', 'prepare', code['path'], 'fresh-b', '--writer', 'reader',
                   '--assignment', 'review', '--attempt', '1', '--body', self.root / 'body.md')
        pending = self.factory(*prepare)
        self.factory('dispatch', 'inspect', pending['dispatch'])
        self.factory('run', 'route', self.record, '--mode', 'full', '--test-correction', '--reason', 'Bad assertion')
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'],
                     status=1, violation='invalid_gate')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.bound_review('code', 'ticket', 5, 'full', self.final[0], self.originals['code', 'ticket'],
                          violation='invalid_gate')
        self.review('tests', number=3, role='fixer', inputs=self.corrected('matrix'))
        self.factory('dispatch', 'inspect', pending['dispatch'], status=1, violation='invalid_gate')
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--never-launched', '--reason', 'Stale')
        self.rerun('after-correction')
        fresh = self.review('code', number=3, approve=False)
        self.approve_round(fresh['path'], self.final[1], reserve=True)
        self.gate(fresh)

    def test_held_prepared_dispatch_is_not_launchable(self):
        c = self.review('architecture')
        # The lane's own budget (ADR-035).
        check = 'ac1-architecture-ticket-fresh-b'
        d = self.factory('dispatch', 'prepare', c['path'], 'fresh-b', '--attempt', '2',
                         '--assignment', 'r2', '--writer', 'second', '--body', self.root / 'body.md',
                         '--prerequisite', check)
        self.factory('dispatch', 'inspect', d['dispatch'])
        self.factory('retry', 'record', self.record, check, '--assignment', 'r2',
                     '--attempt', '2', '--disposition', 'unknown')
        self.assertTrue(self.factory('retry', 'inspect', self.record, check)['held'])
        self.factory('dispatch', 'inspect', d['dispatch'], status=1)
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1)
        self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())

    def test_unlaunched_code_retired_across_test_correction(self):
        architecture, old = self.review('architecture'), self.review('tests')
        d = self.code_dispatch(1)
        self.factory('dispatch', 'inspect', d['dispatch'])
        self.factory('run', 'route', self.record, '--mode', 'full', '--test-correction', '--reason', 'Bad assertion')
        tests = self.review('tests', number=3, role='fixer', inputs=self.corrected('matrix'))
        self.gate(tests)
        reserve = ('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'])
        self.factory(*reserve, status=1)
        self.rerun('after-retirement')
        self.review('code', reserve=True, violation='unaccepted_handoff')
        settle = ('dispatch', 'settle', d['dispatch'], '--authorized', '--reason', 'Never sent; tests replaced')
        self.factory(*settle, status=1)
        self.factory(*settle, '--never-launched')
        self.factory(*reserve, status=1)
        self.assertFalse(Path(d['dispatch'] + '.launch.json').exists())
        self.assertFalse(Path(d['outcome']).exists())
        self.assertEqual(digest(Path(d['dispatch'])), d['sha256'])
        path = self.bound_review('code', 'ticket', 4, 'full', self.final[0], self.originals['code', 'ticket'])
        self.approve_round(path, self.final[1])
        code = dict(path=str(path), binding=metadata(path)['binding'], manifest=metadata(path)['manifest'], revision=self.head)
        self.factory('run', 'resume-check', self.record)
        self.gate(code)
        self.check('full', [architecture, tests, code], test_correction=True,
                   superseded_rounds=[{'path': old['path'], 'binding': old['binding']}])
        Path(d['outcome']).write_text('Late writer')
        self.factory('run', 'resume-check', self.record, status=1)
        self.gate(code, 1)

    def test_implementation_needs_approved_tests_before_launch_and_consumption(self):
        a = self.review('architecture')
        self.code_dispatch(1, status=1)
        t = self.review('tests', approve=False)
        self.code_dispatch(2, status=1)
        self.approve_round(t['path'], self.final[1])
        self.code_dispatch(3, writer='orchestrator', status=1)
        d = self.code_dispatch(4)
        ref = metadata(Path(d['dispatch']))['approved_tests']
        self.assertEqual(ref['path'], t['path'])
        self.assertEqual(ref['verdicts'], [i['outcome_sha256'] for i in metadata(Path(t['path']))['assignments']])
        self.publish(Path(t['path']), 'fresh-b', self.final[1], attempt=2)
        self.factory('dispatch', 'inspect', d['dispatch'], status=1)
        self.factory('dispatch', 'reserve', d['dispatch'], '--digest', d['sha256'], status=1)
        path = Path(d['dispatch']).parents[2] / 'round.md'
        original = self.publish(path, 'author', self.final[1], attempt=5, reserve=True)
        self.originals['code', 'ticket'] = [original]
        review = self.bound_review('code', 'ticket', 5, 'full', self.final[0], [original])
        self.approve_round(review, self.final[1])
        self.publish(Path(t['path']), 'contextual-a', self.final[1], attempt=2)
        self.bound_review('code', 'ticket', 6, 'full', self.final[0], [original], violation='invalid_gate')
        c = dict(path=str(review), binding=metadata(review)['binding'], manifest=metadata(review)['manifest'],
                 revision=self.head)
        self.gate(c, 1)
        self.check('full', [a, t, c], status=1)
        self.check('full', [a, t, self.review('code', number=4, role='fixer')])

    @process_policy.real_processes('concurrency')
    def test_cross_round_writer_reservation_is_atomic(self):
        architecture = self.review('architecture')
        self.review('tests')
        author = self.code_dispatch(1)
        producer = Path(author['dispatch']).parents[2] / 'round.md'
        fixer = self.factory('dispatch', 'prepare', producer, 'fixer', '--writer', 'second',
                             '--assignment', 'fix', '--attempt', '1', '--prerequisite', 'compile',
                             '--body', self.root / 'body.md')
        dispatches = [author, fixer]
        def reserve(d):
            return ['dispatch', 'reserve', d['dispatch'], '--digest', d['sha256']]
        children = [subprocess.Popen([FACTORY, '--root', self.root, *reserve(d)], stdout=subprocess.PIPE)
                    for d in dispatches]
        reports = [json.loads(child.communicate(timeout=15)[0]) for child in children]
        self.assertEqual(sorted(child.returncode for child in children), [0, 1], reports)
        win = next(i for i, report in enumerate(reports) if report['ok'])
        self.assertEqual(reports[1-win]['violations'][0]['code'], 'outcome_missing')
        self.assertEqual(len(list(self.delivery.rglob('*.launch.json'))), 1)
        # A gate scope has one implementation objective: no further producer, even for another
        # prerequisite, is prepared while a launched one is pending.
        self.code_dispatch(3, role='fixer', violation='objective_pending')
        self.code_dispatch(4, prerequisite='unrelated', violation='objective_pending')
        self.factory('dispatch', 'settle', dispatches[win]['dispatch'], '--authorized', '--reason', 'Confirmed exited')
        self.factory(*reserve(dispatches[1-win]), status=1, violation='dispatch_stale')
        self.factory(*reserve(self.code_dispatch(5)))
        for seat in ('fresh-b', 'contextual-a'):
            d = self.factory('dispatch', 'prepare', architecture['path'], seat,
                             '--assignment', seat, '--attempt', '2', '--writer', seat,
                             '--body', self.root / 'body.md')
            self.factory(*reserve(d))
