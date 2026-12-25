import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from support import factory_process
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli import _baseline, _durable
from factorylib.core import Failure


class FactoryGitPolicyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory git ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Factory Test')
        self.git('config', 'user.email', 'factory@example.invalid')
        self.plan = self.root / 'approved plan.md'
        self.plan.write_text('Approved\n')
        self.base = self.commit('Approve plan')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root, env=self.env,
                                       text=True, timeout=10).strip()

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def factory(self, *args, violation=None):
        proc = factory_process.run([FACTORY, '--root', self.root, *args], env=self.env,
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, int(violation is not None), proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIs(report['ok'], violation is None)
        self.assertEqual([v['code'] for v in report['violations']], [violation] if violation else [])
        return report['data']

    def test_unpublished_branch_and_prior_push_identity(self):
        self.git('update-ref', 'refs/remotes/origin/main', self.base)
        self.git('switch', '-c', 'integration')
        self.plan.write_text('Additional work\n')
        tip = self.commit('Work on integration')
        self.git('branch', 'delivery')
        self.git('tag', 'integration', self.base)
        # The tag does not define the branch's start. Only reusing the abandoned branch itself is refused.
        _baseline.require_unused_branch(self.root, 'delivery', 'integration')
        doubts = _baseline.judge_base(self.root, 'integration', tip, [('old', tip)])
        self.assertIn('old', ' '.join(doubts))
        with self.assertRaises(Failure) as refused:
            _baseline.judge_base(self.root, 'integration', tip, [('integration', tip)])
        self.assertEqual(refused.exception.code, 'abandoned_base')

        # A sent note from an earlier release still protects a retry after a lost reply.
        fields = dict(ticket='DEM-T-1', branch='delivery', base_revision=self.base)
        identity = '\0'.join([str(self.root), 'DEM-T-1', 'delivery', self.base, 'None', 'None'])
        key = hashlib.sha256(identity.encode()).hexdigest()[:32]
        folder = _durable.store(self.root) / 'pushes'
        folder.mkdir(mode=0o700)
        note = dict(checkout=str(self.root), ticket='DEM-T-1', branch='delivery', commit=tip)
        (folder / f'{key}-{tip}.sent').write_text(json.dumps(note) + '\n')
        self.assertIs(_baseline.foreign_remote(self.root, self.root, fields, tip, 'a' * 40), False)
        self.assertTrue(_baseline.foreign_remote(self.root, self.root, dict(fields, restart='new'), tip, 'a' * 40))

    def test_planning_compares_artifacts_across_independent_commits(self):
        self.git('switch', '-c', 'approved')
        self.plan.write_text('Revised\n')
        approved = self.commit('Revise plan')
        self.git('switch', 'main')
        self.plan.write_text('Revised\n')
        (self.root / 'other.md').write_text('Unrelated\n')
        merged = self.commit('Squash planning changes')
        args = ('git', 'planning-check', 'DEM-T-1', '--approved', approved,
                '--base', 'main', '--artifact', self.plan.name)
        self.factory(*args, violation='planning_pr_proof_missing')
        args += ('--pr-evidence', 'reviewed planning PR record')
        data = self.factory(*args)
        self.assertEqual((data['approved'], data['base']), (approved, merged))
        self.assertEqual(data['differences'], [])
        missing = self.factory(*args, '--artifact', 'absent', violation='planning_content_mismatch')
        self.assertEqual(missing['missing'], [{'revision': rev, 'path': 'absent'} for rev in (approved, merged)])
        gh = self.root / 'gh'
        gh.write_text('#!/bin/sh\necho "not JSON"\n')
        gh.chmod(0o700)
        self.env['PATH'] = f"{self.root}:{self.env['PATH']}"
        self.factory(*args[:-2], '--pr', '42', violation='invalid_pr_response')
        gh.unlink()
        self.plan.write_text('Unapproved change\n')
        self.commit('Change planning content')
        data = self.factory(*args, violation='planning_content_mismatch')
        self.assertEqual(data['differences'], [self.plan.name])

    def test_checkpoint_distinguishes_empty_index_and_red_policy(self):
        args = ('git', 'checkpoint-check', '--milestone', 'tests', '--scope', 'tests')
        (self.root / 'tests').mkdir()
        test = 'tests/test_feature.py'
        (self.root / test).write_text('assert False\n')
        data = self.factory(*args)
        self.assertTrue(data['empty'])
        self.assertEqual(data['untracked'], [test])
        self.git('add', test)
        data = self.factory(*args, '--red')
        self.assertFalse(data['empty'])
        self.assertEqual(data['staged'], [test])
        self.factory(*args, '--all-commits-green')
        self.factory(*args, '--red', '--all-commits-green', violation='red_checkpoint')

    def test_checkpoint_checks_index_and_delivery_checks_outgoing_commits(self):
        checkpoint = ('git', 'checkpoint-check', '--milestone', 'implementation', '--scope', 'src')
        delivery = ('git', 'delivery-check', 'DEM-T-1', '--base', self.base, '--scope', 'src')
        (self.root / 'src').mkdir()
        (self.root / 'src/main.py').write_text('value = 1\n')
        first = self.commit('Implement feature')
        outside = 'src-extra.py'
        (self.root / outside).write_text('value = 2\n')
        self.git('add', outside)
        data = self.factory(*checkpoint, violation='outside_scope')
        self.assertEqual(data['outside_scope'], [outside])
        data = self.factory(*delivery)
        self.assertEqual(data['changed'], ['src/main.py'])
        self.assertEqual(data['staged'], [outside])
        second = self.commit('Include unrelated change')
        data = self.factory(*delivery, violation='outside_scope')
        self.assertEqual(data['outside_scope'], [outside])
        self.assertEqual(data['commits'], [second, first])
        (self.root / outside).unlink()
        third = self.commit('Delete unrelated change')
        data = self.factory(*delivery, violation='outside_scope')
        self.assertEqual(data['changed'], ['src/main.py'])
        self.assertEqual(data['outside_scope'], [outside])
        self.assertEqual(data['commits'], [third, second, first])
        self.git('branch', 'prior', first)
        self.git('branch', '--set-upstream-to=prior')
        unscoped = self.factory(*delivery[:-2])
        self.assertEqual((unscoped['outside_scope'], unscoped['ahead'], unscoped['behind']), ([], 2, 0))

    def test_local_run_evidence_is_forbidden_even_inside_scope(self):
        evidence = '.sdlc/orchestrations/run-1/report.md'
        path = self.root / evidence
        path.parent.mkdir(parents=True)
        path.write_text('Local evidence\n')
        self.git('add', evidence)
        data = self.factory('git', 'checkpoint-check', '--milestone', 'review', '--scope', '.sdlc',
                            violation='run_evidence_staged')
        self.assertEqual(data['run_evidence'], [evidence])
        self.commit('Include local evidence')
        path.unlink()
        self.commit('Delete local evidence')
        data = self.factory('git', 'delivery-check', 'DEM-T-1', '--base', self.base, '--scope', '.sdlc',
                            violation='run_evidence_outgoing')
        self.assertIn(evidence, data['history_paths'])

    def test_evidence_hashes_exact_blob_at_requested_revision(self):
        path = self.root / 'review evidence.bin'
        original = b'\x00\xffreviewed\r\n'
        path.write_bytes(original)
        reviewed = self.commit('Record review')
        path.write_bytes(b'replaced\n')
        self.commit('Replace evidence')
        digest = hashlib.sha256(original).hexdigest()
        data = self.factory('evidence', 'revision', reviewed, path.name, digest)
        self.assertEqual(data['revision'], reviewed)
        self.assertEqual(data['sha256'], digest)
        self.factory('evidence', 'revision', 'HEAD', path.name, digest, violation='digest_mismatch')
        for candidate in (str(path), '../review evidence.bin', ''):
            self.factory('evidence', 'revision', reviewed, candidate, digest, violation='invalid_path')
        self.factory('evidence', 'revision', reviewed, 'missing', digest, violation='evidence_invalid')
