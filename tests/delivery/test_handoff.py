import json
from pathlib import Path
import sys

import yaml

from support import factory_process
from support.cli import FACTORY
from support.handoff import HandoffFixture, digest, metadata
from support.ticket import refuses

sys.path.insert(0, str(FACTORY.parent))
from factorylib.cli._publication import publish_outcome, verify_receipt
from factorylib.cli.dispatch import launch_status
from factorylib.cli.handoff import check_writer, production_inputs, retained_inputs, review_inputs


class FactoryHandoffTest(HandoffFixture):
    initial_gate = 'final'

    def check_round(self, round_file, *, binding=None, status=0):
        for command in ('review', 'gate'):
            with self.subTest(command=command):
                self.factory(command, 'check', round_file, '--binding', binding or metadata(round_file)['binding'], status=status)

    @staticmethod
    def producer_writers(review):
        """The writers of the producer round that review_round bound into review."""
        return [item['writer'] for item in metadata(review.parent.parent / 'round-02/round.md')['assignments']]

    def refuse_conflicting_replay(self, round_file, role, assignment, attempt, *writers):
        """For each conflicting writer, refuse a preparation an earlier release left under that name (prepare_named);
        then prepare role under the factory's own name and leave it unregistered, as an interrupted preparation."""
        args = ('dispatch', 'prepare', round_file, role, '--assignment', assignment, '--attempt', str(attempt),
                '--body', self.root / 'body.md')
        for writer in writers:
            with self.subTest(writer=writer):
                self.prepare_named(args, writer, status=1, violation='review_independence')
        before = round_file.read_bytes()
        pending = self.factory(*args)
        round_file.write_bytes(before)
        return pending

    def test_light_rejects_full_seats_before_dispatch(self):
        refuses(self, 'invalid_round', review_inputs, {'round': self.round}, self.delivery)
        review = self.review_round()
        before = review.read_bytes()
        for manifest in (None, str(self.root / 'outside.json')):
            refuses(self, 'invalid_manifest', retained_inputs, dict(metadata(review), manifest=manifest), self.delivery)
        for wrong in ('contextual-a', 'fresh-b'):
            dispatch = review.parent / 'review' / wrong / 'attempt-01/dispatch.md'
            self.factory('dispatch', 'prepare', review, wrong, '--assignment', 'wrong', '--attempt', '1',
                         '--body', self.root / 'body.md', status=1, violation='review_seats')
            self.assertFalse(dispatch.exists())
            self.assertEqual(review.read_bytes(), before)
        self.approve_round(review, self.evidence, reserve=True)
        self.check_round(review)

        # Reconstruct a legacy registration from an actual dispatch in the same bound round.
        fields = metadata(review)
        source = fields['assignments'][0]
        dispatch.parent.mkdir(parents=True)
        dispatch.write_text(Path(source['dispatch']).read_text().replace(source['role'], wrong))
        item = metadata(dispatch)
        fields['assignments'].append({**{k: item[k] for k in ('assignment', 'writer', 'role', 'attempt',
                                                             'prerequisite', 'outcome')},
                                      'dispatch': str(dispatch), 'sha256': digest(dispatch)})
        review.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.factory('dispatch', 'inspect', dispatch, status=1, violation='review_seats')
        self.factory('dispatch', 'reserve', dispatch, '--digest', digest(dispatch),
                     status=1, violation='review_seats')
        self.assertFalse(Path(str(dispatch) + '.launch.json').exists())
        self.factory('dispatch', 'settle', dispatch, '--authorized', '--never-launched', '--reason', 'Invalid seat')
        self.factory('review', 'check', review, '--binding', fields['binding'], status=1, violation='review_seats')
        self.factory('gate', 'check', review, '--binding', fields['binding'], status=1)

    def test_dispatch_preserves_both_seats_and_rejects_overwrite(self):
        review = self.review_round('architecture', 'full')
        body = self.root / 'instructions.md'
        body.write_text('Check AC1 against the supplied diff.\n')
        # An unrelated earlier review cannot hide the same writer's later production of this design.
        author = self.producer_writers(review)[0]
        history = [('tests', 'ticket', dict(writer=author, role='contextual-a')),
                   ('architecture', 'ticket', dict(writer=author, role='author', outcome_sha256='a' * 64))]
        refuses(self, 'review_independence', check_writer, metadata(review), 'contextual-a', author, history)
        originals = {}
        for role in ('contextual-a', 'fresh-b'):
            args = ('dispatch', 'prepare', review, role, '--assignment', f'design-{role}',
                    '--attempt', '1', '--body', body)
            self.factory(*args)
            attempt = review.parent / 'review' / role / 'attempt-01'
            dispatch = attempt / 'dispatch.md'
            original = dispatch.read_bytes()
            self.assertIn(body.read_bytes().strip(), original)
            self.assertIn(str(attempt / 'verdict.md'), original.decode())
            originals[role] = (args, dispatch, original)
        text = review.read_text()
        body.write_text('Replacement instructions.\n')
        for role, (args, dispatch, original) in originals.items():
            self.assertIn(f'design-{role}', text)
            self.assertIn(digest(dispatch), text)
            self.factory(*args, status=1)
            self.assertEqual(dispatch.read_bytes(), original)
        self.assertEqual(review.read_text(), text)
        self.factory('dispatch', 'prepare', review, 'independent', '--assignment', 'wrong', '--attempt', '1',
                     '--body', body, status=1, violation='review_seats')
        self.assertFalse((review.parent / 'review/independent').exists())
        self.assertEqual(review.read_text(), text)

    def test_artifact_publish_requires_registered_review_writer_and_is_immutable(self):
        review = self.review_round('architecture', 'full')
        instructions = self.root / 'review.md'
        instructions.write_text('Review the bound artifact.\n')
        prepared = self.factory('dispatch', 'prepare', review, 'contextual-a',
                                '--assignment', 'design-review', '--attempt', '1',
                                '--body', instructions)
        self.assertEqual(digest(Path(prepared['dispatch'])), prepared['sha256'])
        output = review.parent / 'review/contextual-a/attempt-01/verdict.md'
        destination = str(output.relative_to(self.delivery))
        fields = self.root / 'artifact-fields.json'
        body = self.root / 'artifact.md'
        body.write_text('Approved on the bound revision.\n')
        args = ('artifact', 'publish', self.record, destination, '--fields', fields, '--body', body)
        assigned = metadata(review)
        writer = prepared['writer']
        valid = dict(writer=writer, verdict='APPROVED', status='COMPLETE', evidence=[self.evidence],
                     approved_binding=assigned['binding'], approved_decision=assigned['decision'])
        fields.write_text(json.dumps({'writer': writer}))
        self.factory(*args, status=1)
        for key, value in [('writer', 'someone-else'), ('status', 'BLOCKED'), ('verdict', 'REQUEST_CHANGES'),
                           ('approved_binding', 'a' * 64), ('approved_decision', 'Approve something else?'),
                           ('evidence', []), ('evidence', [{**self.evidence, 'path': '../outside'}]),
                           ('evidence', [{**self.evidence, 'sha256': '0' * 64}])]:
            with self.subTest(field=key, value=value):
                fields.write_text(json.dumps({**valid, key: value}))
                self.factory(*args, status=1)
                self.assertFalse(output.exists())
        fields.write_text(json.dumps(valid))
        alias = destination.replace('attempt-01', 'attempt-001')
        self.factory(*args[:3], alias, *args[4:], status=1, violation='invalid_path')
        output.symlink_to(self.root / 'missing')
        self.factory(*args, status=1, violation='invalid_layout')
        output.unlink()
        self.assertEqual(self.factory(*args)['path'], destination)
        original = output.read_bytes()
        item = assigned['assignments'][-1]
        refuses(self, 'invalid_receipt', verify_receipt, item, {'role': 'contextual-a'}, digest(output))
        dispatch = Path(prepared['dispatch'])
        task = dispatch.read_bytes()
        dispatch.write_bytes(task + b'changed')
        refuses(self, 'dispatch_digest', publish_outcome, self.delivery, dict(item, round=review),
                metadata(output), original.decode())
        dispatch.write_bytes(task)
        self.assertIn(f'writer: {writer}'.encode(), original)
        self.assertIn(b'Approved on the bound revision.', original)
        self.factory(*args, status=1)
        self.assertEqual(output.read_bytes(), original)

    def test_verdict_requires_original_dispatch_and_valid_evidence_before_publication(self):
        review = self.review_round()
        body = self.root / 'body.md'
        prepared = self.factory('dispatch', 'prepare', review, 'independent', '--assignment', 'review',
                                '--attempt', '1', '--body', body)
        dispatch, output = Path(prepared['dispatch']), Path(prepared['outcome'])
        args = ('artifact', 'verdict', dispatch, '--body', body)
        self.factory(*args, status=2, violation='usage')
        self.factory(*args, '--verdict', 'APPROVED', '--writer', 'other', status=2, violation='usage')
        self.factory(*args, '--verdict', 'APPROVED', '--evidence-not-applicable', 'Plan only',
                     status=1, violation='invalid_evidence')
        evidence = self.root / 'evidence.json'
        approve = (*args, '--verdict', 'APPROVED', '--evidence', evidence)
        for invalid in (self.evidence, [], [{**self.evidence, 'sha256': '0' * 64}]):
            evidence.write_text(json.dumps(invalid))
            self.factory(*approve, status=1, violation='invalid_evidence')
        evidence.write_text(json.dumps([self.evidence]))
        copy = self.root / 'dispatch.md'
        copy.write_bytes(dispatch.read_bytes())
        self.factory('artifact', 'verdict', copy, *approve[3:], status=1, violation='invalid_dispatch')
        dispatch.write_bytes(copy.read_bytes() + b'Changed instructions')
        self.factory(*approve, status=1, violation='dispatch_digest')
        dispatch.write_bytes(copy.read_bytes())
        self.assertFalse(output.exists())
        published = self.factory(*approve)
        self.assertEqual(published['path'], str(output.relative_to(self.delivery)))
        self.assertEqual(published['outcome'], str(output))
        self.assertEqual((published['status'], published['verdict']), ('COMPLETE', 'APPROVED'))
        self.assertEqual(published['sha256'], digest(output))
        original = output.read_bytes()
        self.factory(*args, '--verdict', 'BLOCKED', status=1, violation='already_exists')
        self.assertEqual(output.read_bytes(), original)
        self.check_round(review, status=1)

    def test_full_needs_both_reviews_valid_and_accepted_for_the_current_binding(self):
        self.round = self.review_round('architecture', 'full')
        evidence = self.evidence
        verdict = self.publish(self.round, 'contextual-a', evidence, accept=False)
        self.refuse_changed_verdict(verdict, (self.round, 'contextual-a-1', '1'))
        contextual = metadata(verdict)['writer']
        self.factory('handoff', 'accept', self.round, 'contextual-a-1', '1', '--writer', contextual, '--digest', digest(verdict))
        self.check_round(self.round, status=1)

        outcome = self.publish(self.round, 'fresh-b', evidence, accept=False)
        fresh = metadata(outcome)['writer']
        args = (self.round, 'fresh-b-1', '1')
        before = self.round.read_bytes()
        validated = self.factory('handoff', 'validate', *args)
        sha = digest(outcome)
        self.assertEqual(validated['sha256'], sha)
        self.assertEqual(validated['outcome']['evidence'], [evidence])
        self.check_round(self.round, status=1)
        for writer, observed in [(contextual, sha), (fresh, '0' * 64)]:
            with self.subTest(writer=writer, digest=observed):
                self.factory('handoff', 'accept', *args, '--writer', writer, '--digest', observed, status=1)
                self.assertEqual(self.round.read_bytes(), before)
        self.factory('handoff', 'accept', *args, '--writer', fresh, '--digest', sha)
        self.assertEqual(metadata(self.round)['assignments'][-1]['outcome_sha256'], sha)
        self.check_round(self.round)
        self.check_round(self.round, binding='b' * 64, status=1)
        # Fresh B never shares Reviewer A's name; one an earlier release prepared under it is refused.
        self.refuse_conflicting_replay(self.round, 'fresh-b', 'duplicate', 2, contextual)
        self.check_round(self.round)

    def save_validation(self, round_file, assignment):
        file = self.delivery / 'scratch' / assignment / 'validation.json'
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open('wb') as output:
            factory_process.run([FACTORY, '--root', self.root, 'handoff', 'validate', round_file, assignment, '1'],
                           cwd=self.root, stdout=output, check=True, timeout=10)
        return file

    def test_saved_validation_needs_its_observed_writer_and_unchanged_bytes(self):
        evidence = self.capture_evidence(self.round)
        outcome = self.publish(self.round, 'author', evidence, accept=False)
        before = self.round.read_bytes()
        file = self.save_validation(self.round, 'author-1')
        saved, writer = ('handoff', 'accept', self.round, 'author-1', '1', '--validation', file), metadata(outcome)['writer']
        self.factory(*saved, status=2, violation='usage')
        self.factory(*saved, '--writer', 'other', status=1, violation='attestation_mismatch')
        self.factory(*saved, '--writer', writer, '--digest', digest(outcome), status=2, violation='usage')
        accept = (*saved[:-2], '--writer', writer, '--validation')
        self.factory(*accept, file.with_name('missing.json'), status=1, violation='invalid_validation')
        original = file.read_bytes()
        outside = file.parent.parent / 'other.json'
        outside.write_bytes(original)
        link = file.with_name('link.json')
        link.symlink_to(outside)
        for path in (outside, link, file.parent / '..' / outside.name):
            self.factory(*accept, path, status=1, violation='unsafe_path')
        for path in (outcome, self.delivery / evidence['path']):
            raw = path.read_bytes()
            path.write_bytes(raw + b'Changed after validation.\n')
            self.factory(*accept, file, status=1)
            path.write_bytes(raw)
        for key, value in [('assignment', 'other'), ('attempt', True), ('round', 2), ('writer', 'other'),
                           ('status', 'BLOCKED'), ('evidence', [])]:
            with self.subTest(field=key):
                report = json.loads(original)
                report['data']['outcome'][key] = value
                file.write_text(json.dumps(report))
                self.factory(*accept, file, status=1, violation='attestation_mismatch')
        report = json.loads(original)
        for invalid in ({**report, 'ok': False}, report['data'],
                        {**report, 'data': {**report['data'], 'sha256': '0' * 64}}):
            file.write_text(json.dumps(invalid))
            self.factory(*accept, file, status=1, violation='attestation_mismatch')
        for invalid in (original[:-3], b'{"ok":false,' + original[1:]):
            file.write_bytes(invalid)
            self.factory(*accept, file, status=1, violation='invalid_validation')
        self.assertEqual(self.round.read_bytes(), before)
        file.write_bytes(original)
        self.assertEqual(self.factory(*accept, file)['outcome_sha256'], digest(outcome))

    def test_only_an_independent_latest_approval_passes_a_light_round(self):
        light = self.review_round()
        evidence = self.evidence
        # The reviewer is never named after the author; a review an earlier release prepared under it is refused.
        self.refuse_conflicting_replay(light, 'independent', 'independent-1', 1, *self.producer_writers(light))
        self.check_round(light, status=1)
        self.approve_round(light, evidence)
        self.check_round(light)
        for attempt, verdict, status in ((2, 'REQUEST_CHANGES', 'COMPLETE'), (3, 'BLOCKED', 'BLOCKED')):
            with self.subTest(verdict=verdict):
                held = self.publish(light, 'independent', evidence if status == 'COMPLETE' else None, attempt=attempt, verdict=verdict)
                fields = metadata(held)
                self.assertEqual((fields['verdict'], fields['status']), (verdict, status))
                self.assertEqual(fields['evidence'], [evidence] if status == 'COMPLETE' else [])
                self.assertFalse({'approved_binding', 'approved_decision'} & fields.keys())
                self.check_round(light, status=1)
        self.publish(light, 'independent', evidence, attempt=4)
        self.check_round(light)

    def test_post_author_pair_cannot_include_author_or_fixer(self):
        review = self.review_round('architecture', 'full', fixer=True)
        self.publish(review, 'fresh-b', self.evidence)
        producers = self.producer_writers(review)
        self.assertEqual(len(producers), 2)
        # Reviewer A is never named after the author or fixer; one an earlier release prepared under either is refused.
        pending = self.refuse_conflicting_replay(review, 'contextual-a', 'contextual-a-1', 1, *producers)
        # Its interrupted preparation replays under the name its published dispatch holds.
        self.assertEqual(metadata(self.publish(review, 'contextual-a', self.evidence))['writer'], pending['writer'])
        self.check_round(review)

    def test_unaccepted_original_is_not_a_producer(self):
        evidence = self.capture_evidence(self.round)
        inputs = self.design_inputs(self.round, evidence)
        original = self.publish(self.round, 'author', evidence, accept=False, reserve=True)
        inputs['snapshot'] = {'design.md': {'mode': '100644', 'artifact': inputs['technical_artifact']}}
        args = ('final', 'ticket', 2, 'light', inputs, [original])
        self.bound_review(*args, violation='outcome_missing')
        self.factory('dispatch', 'prepare', self.round, 'independent', '--assignment', 'early', '--attempt', '1',
                     '--body', self.root / 'body.md', status=1, violation='invalid_round')
        before = self.round.read_bytes()
        accept = ('handoff', 'accept', self.round, 'author-1', '1', '--writer', metadata(original)['writer'],
                  '--digest', digest(original))
        self.factory(*accept)
        review = self.bound_review(*args)
        verdict = self.publish(review, 'independent', evidence, accept=False)
        pending = self.factory('dispatch', 'prepare', review, 'independent', '--assignment', 'retry', '--attempt', '2',
                               '--body', self.root / 'body.md')
        self.round.write_bytes(before)
        self.factory('handoff', 'accept', review, 'independent-1', '1', '--writer', metadata(verdict)['writer'],
                     '--digest', digest(verdict), status=1, violation='outcome_missing')
        self.factory('dispatch', 'reserve', pending['dispatch'], '--digest', pending['sha256'],
                     status=1, violation='outcome_missing')
        self.assertFalse(Path(pending['dispatch'] + '.launch.json').exists())
        self.factory('run', 'resume-check', self.record, status=1)
        self.factory(*accept)
        self.publish(review, 'independent', evidence, attempt=3, reserve=True)
        self.check_round(review)
        fields = metadata(review)
        del fields['accepted_producers']
        review.write_text('---\n' + yaml.safe_dump(fields) + '---\n')
        self.check_round(review, status=1)
        self.factory('run', 'resume-check', self.record, status=1)

    def test_incomplete_producer_is_retained_without_acceptance(self):
        evidence = self.capture_evidence(self.round)
        original = self.publish(self.round, 'author', evidence, accept=False, reserve=True)
        settle = ('dispatch', 'settle', original.with_name('dispatch.md'), '--authorized',
                  '--reject-incomplete', '--reason', 'Evidence omits the requested replay')
        sha = digest(original)
        for extra in (('--digest', sha), ('--writer-inactive', '--digest', '0' * 64)):
            self.factory(*settle, *extra, status=1, violation='launch_conflict')
        retired = self.factory(*settle, '--writer-inactive', '--digest', sha)
        self.assertEqual(metadata(Path(retired['settlement']))['rejected_sha256'], sha)
        self.factory('handoff', 'validate', self.round, 'author-1', '1', status=1, violation='launch_conflict')
        self.publish(self.round, 'author', evidence, attempt=2, reserve=True)
        self.factory('run', 'resume-check', self.record)
        self.assertEqual(digest(original), sha)
        review = self.review_round('architecture', 'full')
        verdict = self.publish(review, 'fresh-b', self.evidence, verdict='REQUEST_CHANGES', accept=False, reserve=True)
        self.factory('dispatch', 'settle', verdict.with_name('dispatch.md'), '--authorized', '--reject-incomplete',
                     '--writer-inactive', '--digest', digest(verdict), '--reason', 'Not acceptable',
                     status=1, violation='launch_conflict')

    def test_a_plan_needs_no_execution_but_its_author_retains_it(self):
        architecture = self.review_round('architecture', 'full', plan=True)
        producer = architecture.parent.parent / 'round-02/round.md'
        refuses(self, 'invalid_gate', production_inputs, {('architecture', 'ticket'): (str(producer), metadata(producer))},
                {'gate': 'tests', 'scope': 'plan'}, self.delivery)
        self.approve_contract(architecture, 'ticket')
        p = Path(self.factory('round', 'create', self.record, 'tests', '1', '--scope', 'plan',
                              '--mode', 'full', '--decision', 'Produce staged plan', '--binding', 'a' * 64)['round'])
        invalid = self.publish(p, 'author', None, accept=False, reserve=True, reason='Plan only; execution not applicable')
        raw = invalid.read_bytes()
        self.factory('handoff', 'accept', p, 'author-1', '1', '--writer', metadata(invalid)['writer'],
                     '--digest', digest(invalid), status=1)
        dispatch = invalid.with_name('dispatch.md')
        retired = self.factory('dispatch', 'settle', dispatch, '--authorized', '--reason', 'Exited; invalid evidence')
        self.assertEqual(metadata(Path(retired['settlement']))['rejected_sha256'], digest(invalid))
        self.factory('handoff', 'validate', p, 'author-1', '1', status=1)
        plan = self.root / 'plan.md'
        plan.write_text('AC1: verify the empty result through the CLI in slice-01.')
        evidence = self.factory('evidence', 'capture', self.record, plan, 'tests/plan/round-01/evidence/plan.md')
        original = self.publish(p, 'author', evidence, attempt=2, reserve=True)
        self.factory('run', 'resume-check', self.record)
        attempts = self.factory('assignment', 'reconcile', p)['assignments']
        self.assertEqual([item['status'] for item in attempts], ['settled', 'validated_outcome'])
        self.assertEqual(invalid.read_bytes(), raw)
        invalid.write_bytes(raw + b'changed')
        self.factory('run', 'resume-check', self.record, status=1)
        self.assertEqual(self.factory('handoff', 'validate', p, 'author-2', '2')['outcome']['evidence'], [evidence])
        invalid.write_bytes(raw)
        inputs = dict(self.design_inputs(p, evidence), evidence=[], slices=['slice-01', 'slice-02'])
        review = self.bound_review('tests', 'plan', 2, 'full', inputs, [original])
        self.approve_contract(review, 'plan')
        body = self.root / 'body.md'
        prepared = self.factory('dispatch', 'prepare', review, 'fresh-b', '--attempt', '2',
                                '--assignment', 'fresh-b-2', '--body', body)
        self.factory('artifact', 'verdict', prepared['dispatch'], '--verdict', 'APPROVED', '--body', body,
                     status=1, violation='invalid_evidence')  # Execution is not applicable only where the reviewer says so.
        self.assertFalse(Path(prepared['outcome']).exists())

    def approve_contract(self, review, scope):
        """Both seats approve a contract without execution, for exactly the decision the round registered."""
        assigned = metadata(review)
        for role, path in self.approve_round(review, None, reason='Contract only; no executable behavior').items():
            self.assertEqual(path, review.parent / 'review' / role / 'attempt-01/verdict.md')
            fields = metadata(path)
            self.assertEqual((fields['scope'], fields['approved_binding'], fields['approved_decision']),
                             (scope, assigned['binding'], assigned['decision']))
        self.check_round(review)

    def test_retire_unsafe_evidence_not_unsafe_originals(self):
        evidence = self.capture_evidence(self.round)
        link = self.delivery / 'linked'
        link.symlink_to(self.round.parent / 'evidence', target_is_directory=True)
        unsafe = [dict(evidence=None, reason='An implementation is never without it'),
                  *(dict(evidence={**evidence, 'path': path}) for path in ('linked/check.log', 'missing.log'))]
        for attempt, fields in enumerate(unsafe, 1):
            invalid = self.publish(self.round, 'author', **fields, attempt=attempt, accept=False, reserve=True)
            dispatch = invalid.with_name('dispatch.md')
            settle = ('dispatch', 'settle', dispatch, '--authorized', '--reason', 'Writer exited')
            self.factory('handoff', 'accept', self.round, f'author-{attempt}', str(attempt),
                         '--writer', metadata(invalid)['writer'], '--digest', digest(invalid), status=1)
            self.factory(*settle, '--never-launched', status=1)
            for original in (invalid, dispatch, Path(str(dispatch) + '.launch.json')):
                saved = original.rename(original.with_suffix('.saved'))
                original.symlink_to(saved)
                self.factory(*settle, status=1)
                original.unlink()
                saved.rename(original)
            raw = invalid.read_bytes()
            result = self.factory(*settle)
            self.assertEqual(metadata(Path(result['settlement']))['rejected_sha256'], digest(invalid))
            self.assertEqual(invalid.read_bytes(), raw)
        self.publish(self.round, 'author', evidence, attempt=4, reserve=True)
        self.factory('run', 'resume-check', self.record)

    def refuse_changed_verdict(self, outcome, args):
        """An unaccepted verdict is validated against its dispatch and its evidence."""
        original = outcome.read_bytes()
        self.factory('handoff', 'validate', *args)
        fields = metadata(outcome)
        body = outcome.read_text().split('---\n', 2)[2]
        for key, value in [('writer', 'other'), ('assignment', 'other'), ('attempt', 2),
                           ('decision', 'Different question'), ('binding', 'b' * 64),
                           ('approved_binding', 'b' * 64), ('approved_decision', 'Different question'),
                           ('status', 'BLOCKED'), ('verdict', 'REQUEST_CHANGES'), ('evidence', []),
                           ('evidence', [{**self.evidence, 'sha256': '0' * 64}])]:
            with self.subTest(field=key):
                outcome.write_text('---\n' + yaml.safe_dump({**fields, key: value}) + '---\n' + body)
                self.factory('handoff', 'validate', *args, status=1)
                if key == 'evidence':
                    self.factory('handoff', 'accept', *args, '--writer', fields['writer'],
                                 '--digest', digest(outcome), status=1)
        outcome.write_bytes(original)

    def test_a_changed_original_or_a_damaged_round_invalidates_an_approval(self):
        light = self.review_round()
        evidence = self.evidence
        verdict = self.approve_round(light, evidence)['independent']
        writer = metadata(verdict)['writer']
        args = (light, 'independent-1', '1')
        before = light.read_bytes()
        for original in (self.delivery / evidence['path'], verdict.with_name('dispatch.md'), verdict):
            with self.subTest(original=original):
                raw = original.read_bytes()
                original.write_bytes(raw + b'Changed after acceptance.\n')
                if original.name == 'dispatch.md':
                    refuses(self, 'dispatch_digest', launch_status, metadata(light)['assignments'][0])
                self.factory('handoff', 'validate', *args, status=1)
                self.factory('gate', 'check', light, '--binding', metadata(light)['binding'], status=1)
                if original == verdict:
                    self.factory('handoff', 'accept', *args, '--writer', writer,
                                 '--digest', digest(verdict), status=1)
                    self.assertEqual(light.read_bytes(), before)
                original.write_bytes(raw)
        self.check_round(light)
        # A malformed round is named as such before any assignment is looked up.
        fields = metadata(light)
        for key in ('decision', 'binding', 'mode', 'scope', 'round', 'assignments', 'prerequisites'):
            with self.subTest(key=key):
                damaged = fields.copy()
                del damaged[key]
                if key == 'prerequisites':
                    damaged.pop('accepted_producers', None)
                light.write_text('---\n' + yaml.safe_dump(damaged) + '---\n')
                for args in [('run', 'resume-check', self.record),
                             ('gate', 'check', light, '--binding', fields['binding'])]:
                    self.factory(*args, status=1, violation='invalid_round')

        prior = str(self.round)
        for broken in ('binding', 'verdicts'):
            ref = {'binding': 'a' * 64, 'verdicts': ['b' * 64]}
            ref[broken] = 'not-a-digest' if broken == 'binding' else ['not-a-digest']
            damaged = dict(fields, prerequisites={prior: ref})
            light.write_text('---\n' + yaml.safe_dump(damaged) + '---\n')
            self.factory('handoff', 'validate', light, 'independent-1', '1', status=1, violation='invalid_round')
