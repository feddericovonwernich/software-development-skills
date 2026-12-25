"""Blocked tickets: block handoffs, interrupted publications, scheduling and separate planning."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

from guards.rules.tests import process_policy
from support import factory_process
from support.cli import FACTORY
from support.closure import ClosureFixture
from support.handoff import digest, metadata

sys.path.insert(0, str(FACTORY.parent))
from factorylib._layout import layout
from factorylib.cli import _candidate
from factorylib.core import Failure


class ClosureBlockTest(ClosureFixture):
    @process_policy.real_processes('crash-injection')
    def test_block_ticket_links_report_first_and_recovers_interrupted_publications(self):
        _, ticket, original, report, outcome, _, transition = self.blocked_factory()
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        evidence = self.retain('unresolved.log', 'No submission response')
        source = self.root / 'evidence.json'
        source.write_text(json.dumps([evidence]))
        args = (*self.block, '--evidence', source)
        self.factory('hold', 'record', self.record, 'unknown-submit', '--effect', 'demo')
        transition('Blocked')
        interrupt = '''
from pathlib import Path
import runpy, sys
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
def interrupt(event, args):
    if event == 'os.link' and Path(args[1]).name == 'outcome-01.md':
        raise OSError('outcome publication interrupted')
sys.addaudithook(interrupt)
runpy.run_path(sys.argv[0], run_name='__main__')
'''
        result = subprocess.run([sys.executable, '-c', interrupt, FACTORY, '--root', self.root, *args],
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('outcome publication interrupted', result.stdout)
        self.assertFalse(outcome.exists())
        # A report linked on a ticket an earlier build left In Progress finishes only once the ticket is Blocked.
        blocked = ticket.read_bytes()
        ticket.write_bytes(blocked.replace(b'status: Blocked', b'status: In Progress'))
        self.factory(*args, status=1, violation='blocked_status')
        self.assertFalse(outcome.exists())
        ticket.write_bytes(blocked)
        self.assertEqual(metadata(brief)['reports'], [{'path': report.name, 'sha256': digest(report), 'after_rounds': 1}])
        self.factory(*self.block, status=1)  # Cannot replace the retained evidence with [].
        self.assertFalse(outcome.exists())
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, retry = pool.map(lambda _: self.factory(*args), range(2))
        self.assertEqual(first, retry)
        self.assertEqual((first['outcome_sha256'], first['report_sha256']), (digest(outcome), digest(report)))
        self.assertEqual(metadata(ticket)['status'], 'Blocked')  # Publication never transitions the ticket.
        self.factory('run', 'resume-check', self.record, status=1, violation='effect_unknown')
        for path in (outcome, report):
            fields = metadata(path)
            self.assertEqual((fields['status'], fields['writer'], fields['assignment'], fields['attempt']),
                             ('BLOCKED', 'original', 'ticket-1', 1))
            self.assertEqual(fields['evidence'], [evidence])
            self.assertEqual(fields['dispatch_sha256'], digest(original))
            self.assertIn('factoryBuild', fields)
            self.assertIn('factorySourceRevision', fields)
            self.assertTrue(path.read_bytes().endswith(self.block_body.read_bytes()))
        self.assertEqual((metadata(outcome)['report'], metadata(outcome)['report_sha256']),
                         (str(report), digest(report)))
        retained = {p: (p.stat().st_ino, p.read_bytes()) for p in (report, outcome, brief)}
        self.factory(*args)
        self.factory(*self.block, status=1)
        self.assertEqual({p: (p.stat().st_ino, p.read_bytes()) for p in retained}, retained)
        for path in (report, outcome):
            changed = retained[path][1] + b'Edited after publication'
            path.write_bytes(changed)
            self.factory(*args, status=1)
            self.assertEqual(path.read_bytes(), changed)
            path.write_bytes(retained[path][1])

        # Interruption after publishing the report, before linking it in the brief.
        outcome.unlink()
        brief.write_bytes(before)
        self.factory(*self.block, status=1)
        self.assertEqual(brief.read_bytes(), before)
        self.assertFalse(outcome.exists())
        self.assertEqual(self.factory(*args), first)
        self.assertEqual(brief.read_bytes(), retained[brief][1])
        self.assertEqual((report.stat().st_ino, report.read_bytes()), retained[report])
        self.assertEqual(outcome.read_bytes(), retained[outcome][1])
        self.assertFalse((self.delivery / 'final-verification-report-02.md').exists())

    def test_block_ticket_rejects_conflicts_before_creating_either_record(self):
        planning, _, original, report, outcome, assignment, transition = self.blocked_factory()
        transition('Blocked')
        wrong_tree = factory_process.run([FACTORY, '--root', planning, *self.block], capture_output=True, timeout=10)
        self.assertEqual(wrong_tree.returncode, 1, wrong_tree.stdout + wrong_tree.stderr)
        claim = Path(str(original) + '.launch.json')
        identity = json.loads(claim.read_text())
        brief = self.delivery / 'ticket-run.md'
        before = brief.read_bytes()
        self.factory(*self.block[:4], '2', *self.block[5:], status=1)
        for path, change in ((claim, None), (claim, b'{}'),
                             (claim, json.dumps(dict(identity, name='another')).encode()),
                             (claim, json.dumps(dict(identity, attempt=2)).encode()),
                             (original, original.read_bytes() + b'drift'), (self.block_body, b'  \n')):
            with self.subTest(path=path):
                saved = path.read_bytes()
                if change is None:
                    path.unlink()
                else:
                    path.write_bytes(change)
                self.factory(*self.block, status=1)
                path.write_bytes(saved)
        source = self.root / 'evidence.json'
        item = self.retain('waiting.log', 'Missing baseline')
        source.write_text(json.dumps([dict(item, sha256='0' * 64)]))
        self.factory(*self.block, '--evidence', source, status=1, violation='invalid_evidence')
        source.write_text('[]')
        alias = self.root / 'alias'
        for path, target, options in ((alias, source, ['--evidence', alias]), (report, self.block_body, []),
                                      (outcome, self.block_body, [])):
            path.symlink_to(target)
            self.factory(*self.block, *options, status=1)
            self.assertTrue(path.is_symlink())
            path.unlink()
        outcome.write_text('Existing original')
        self.factory(*self.block, status=1)
        self.assertEqual(outcome.read_text(), 'Existing original')
        outcome.unlink()
        assignment(2, 'replacement')
        self.factory(*self.block, status=1)
        self.assertEqual(brief.read_bytes(), before)
        self.assertFalse(outcome.exists())
        self.assertFalse(report.exists())

    def test_schedule_blocked_requires_current_reconciled_pin_and_normal_gates(self):
        planning, ticket, original, blocked, outcome, assignment, transition = self.blocked_factory()
        pending = self.factory('dispatch', 'prepare', self.round, 'author', '--assignment', 'pending',
                               '--attempt', '1', '--body', self.block_body)
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'])
        handoff = self.block_for_unconfirmed_replay(transition)
        manifest = planning / 'schedule.json'
        item = dict(id='DEM-T-001', status='Blocked', queue=None, confirmed=True, planning_verified=True,
                    active=False, pi_authorized=False, dependencies=[], writes=[str(ticket)], effects=['demo'])
        resume = ['--resume-blocked', self.record, '1', digest(original), handoff['outcome_sha256']]

        def check(*flags, expected=1, holds=(), others=(), **changes):
            manifest.write_text(json.dumps(dict(limit=2, tickets=[dict(item, **changes), *others], holds=holds)))
            proc = factory_process.run([FACTORY, '--root', planning, 'schedule', 'check', manifest,
                                   '--ticket', item['id'], *flags], capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
            return json.loads(proc.stdout)['data']

        check()
        check(*resume)
        self.factory('dispatch', 'settle', pending['dispatch'], '--authorized', '--reason', 'Worker confirmed gone')
        self.assertEqual(check(*resume, expected=0)['resumed'][item['id']]['record'], str(self.record))
        check(*resume, *resume)
        for changes in (dict(active=True), dict(confirmed=False), dict(planning_verified=False),
                        dict(queue='process-improvement'), dict(dependencies=[dict(id='dep', verified=False)]),
                        dict(holds=[dict(attempt='demo-1', state='unknown', effects=['demo'])]),
                        dict(others=[dict(item, id='active', active=True)])):
            with self.subTest(changes=changes):
                self.assertIn(item['id'], check(*resume, **changes)['held'])
        for state in ('Ready', 'In Progress', 'Draft', 'Done'):
            check(*resume, status=state)
        other = dict(item, id='other', status='Ready', writes=[], effects=[])
        check(*resume, id='wrong')
        check(*resume, others=[dict(other, active=True), dict(other, id='third', active=True)])
        check(*resume, '--ticket', 'other', others=[dict(other, effects=['demo'])])
        check(*resume, '--ticket', 'other', others=[other], expected=0)
        for i, bad in enumerate((self.record.with_name('missing.json'), '2', '0' * 64, '1' * 64), 1):
            check(*resume[:i], bad, *resume[i+1:])
        claim = Path(str(original) + '.launch.json')
        identity = json.loads(claim.read_text())
        for path, changed in ((claim, json.dumps(dict(identity, state='unknown')).encode()),
                              (claim, json.dumps(dict(identity, name='another')).encode()),
                              (claim, b'{}'), (claim, None),
                              (outcome, None), (original, original.read_bytes() + b'drift'),
                              (blocked, blocked.read_bytes() + b'drift'),
                              (ticket, ticket.read_bytes().replace(b'status: Blocked', b'status: Ready'))):
            with self.subTest(path=path):
                saved = path.read_bytes()
                if changed is None:
                    path.unlink()
                else:
                    path.write_bytes(changed)
                check(*resume)
                path.write_bytes(saved)
        saved = outcome.read_bytes()
        for changed in (saved.replace(b'BLOCKED', b'COMPLETE'), saved.replace(b'ticket-1', b'ticket-2'),
                        saved.replace(digest(blocked).encode(), b'0' * 64)):
            outcome.write_bytes(changed)
            check(*resume[:-1], digest(outcome))
        outcome.write_bytes(saved)
        self.factory('hold', 'record', self.record, 'unknown-demo', '--effect', 'demo')
        check(*resume)
        proof = self.retain('resolution.log', 'No submission occurred')
        self.factory('hold', 'resolve', self.record, 'unknown-demo', '--authorized',
                     '--evidence', proof['path'], '--sha256', proof['sha256'])
        replacement = assignment(2, 'replacement')
        check(*resume)
        handover = ('run', 'handover', self.record, '--attempt', '2', '--owner', 'replacement', '--dispatch-sha256')
        self.factory(*handover, digest(replacement), status=1, violation='invalid_resume')
        assignment(2, 'replacement', resume_outcome_sha256=digest(outcome))
        outcome.write_bytes(saved + b'drift')
        self.factory(*handover, digest(replacement), status=1, violation='invalid_resume')

    def test_separate_planning_done_after_block_rejection_snapshot_and_checkpoint(self):
        _, ticket, original, blocked, outcome, assignment, transition = self.blocked_factory()
        opened = layout('open', self.record)
        with self.assertRaises(Failure) as missing:
            _candidate.candidate(opened)
        self.assertEqual(missing.exception.code, 'candidate_unknown')
        transition('Blocked')
        self.factory(*self.block)
        self.reports = 1
        retained = blocked.read_bytes()
        self.assertEqual(self.factory('run', 'resume-check', self.record)['report']['status'], 'BLOCKED')
        replacement = assignment(2, 'replacement', resume_outcome_sha256=digest(outcome))
        handover = ('run', 'handover', self.record, '--attempt', '2', '--owner', 'replacement', '--dispatch-sha256')
        self.factory(*handover, digest(original), status=1, violation='dispatch_identity')
        self.factory(*handover, digest(replacement))
        self.factory(*handover, digest(replacement), status=1, violation='dispatch_identity')
        resumed = self.factory('run', 'resume-check', self.record)
        self.assertEqual((resumed['owner'], resumed['report']['writer']), ('replacement', 'original'))
        self.factory(*self.block, status=1, violation='dispatch_identity')
        (self.root / 'report.json').write_text(json.dumps(dict(writer=self.owner, status='BLOCKED')))
        self.factory('artifact', 'publish', self.record, 'final-verification-report-02.md',
                     '--fields', self.root / 'report.json', '--body', self.root / 'verification.md',
                     status=1, violation='writer_mismatch')
        self.owner = 'replacement'
        self.report(status='BLOCKED')
        transition('In Progress')
        self.base = self.head
        self.requirements = self.retain('ticket.txt', 'Display all runs')
        test = self.retain('test_summary.py', 'assert summary([]) == 0\n')
        def candidate(text, number, role, verdict):
            (self.root / 'summary').write_text(text)
            artifact = self.retain(f'candidate-{number}', text)
            evidence = self.retain(f'log-{number}', f'{artifact["sha256"]}: baseline RED; setup and behavior passed')
            inputs = {'requirements': [self.requirements, *self.pinned_text()], 'artifact': [artifact, test], 'evidence': [evidence],
                      'technical_artifact': test['path'],
                      'snapshot': {'summary': {'artifact': artifact['path'], 'mode': '100644'}, 'removed': None},
                      'baseline_revision': self.base}
            entry = self.review('final', mode='light', inputs=(inputs, evidence), number=number, role=role, verdict=verdict)
            self.checks = [{'name': name, 'status': 'passed', 'evidence': evidence['path'],
                            'revision': self.base if name == 'baseline' else entry['revision']}
                           for name in ('baseline', 'setup', 'behavior', 'replay')]
            return entry
        rejected = candidate('Incorrect counts', 2, 'author', 'REQUEST_CHANGES')
        # The factory never names an owner to review (ADR-044); a review an earlier release prepared for one is refused.
        conflict = ('dispatch', 'prepare', rejected['path'], 'independent', '--attempt', '2',
                    '--assignment', 'conflict', '--body', self.root / 'body.md')
        for owner in ('original', 'replacement'):
            self.prepare_named(conflict, owner, status=1, violation='review_independence')
        self.gate(rejected, 1)
        final = candidate('All counts', 3, 'fixer', 'APPROVED')
        self.gate(final)
        self.check('light', [final], revision=final['revision'], publish=False, status=1)
        self.check('light', [final], revision=final['revision'])
        (self.root / 'summary').write_text('post-review drift')
        self.check('light', [final], revision=final['revision'], publish=False, status=1)
        (self.root / 'removed').write_text('unexpected')
        (self.root / 'summary').write_text('All counts')
        self.check('light', [final], revision=final['revision'], publish=False, status=1)
        (self.root / 'removed').unlink()
        self.head = self.commit_summary('All counts')
        for check in self.checks[1:]:
            check['revision'] = self.head
        self.factory('hold', 'record', self.record, 'replay-1', '--effect', 'summary')
        self.check('light', [final], status=1)
        transition('Done', 1)
        self.factory('run', 'resume-check', self.record, status=1)
        proof = self.retain('target.log', 'Independent local target observed replay-1 success')
        self.factory('hold', 'resolve', self.record, 'replay-1', '--authorized', '--evidence', proof['path'], '--sha256', proof['sha256'])
        self.factory('run', 'resume-check', self.record)
        self.check('light', [final], publish=False)
        transition('Done')
        self.assertEqual(metadata(ticket)['status'], 'Done')
        reviewed = _candidate.candidate(opened)
        self.assertEqual(reviewed['commit'], self.base)
        self.assertEqual(reviewed['overlay'], {'summary': ('100644', digest(self.root / 'summary')), 'removed': None})
        self.assertEqual(blocked.read_bytes(), retained)
        self.assertEqual(metadata(self.delivery / 'final-verification-report-02.md')['writer'], 'replacement')
        replacement.write_text(replacement.read_text() + 'Changed instructions\n')
        self.factory('run', 'resume-check', self.record, status=1, violation='dispatch_digest')
        self.check('light', [final], publish=False, status=1)
