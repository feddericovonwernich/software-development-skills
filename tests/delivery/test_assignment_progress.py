"""Progress: what a submission is worth and the worktree progress it is measured by.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import SHA, ModelTest
from factorylib.delivery import assignment as model


class ProgressTest(ModelTest):
    def test_status_follows_the_disposition(self):
        self.assertEqual(model.status_of('COMPLETE'), 'COMPLETE')
        for disposition in ('PARTIAL', 'IMPEDIMENT', 'NO_PROGRESS'):
            self.assertEqual(model.status_of(disposition), 'BLOCKED')

    def test_a_submission_asks_for_one_disposition(self):
        impediment = dict(category='environment', operation='Run', observation='Refused', impact='No check', resolution='Grant it')
        for fields, asked in (({'status': 'COMPLETE'}, ('COMPLETE', None)), ({'status': 'BLOCKED'}, ('NO_PROGRESS', None)),
                              ({'status': 'BLOCKED', 'impediment': {**impediment, 'impact': ' No check\n'}}, ('IMPEDIMENT', impediment)),
                              ({'status': 'BLOCKED', 'disposition': 'PARTIAL', 'handoff': {}}, ('PARTIAL', None))):
            with self.subTest(fields=fields):
                self.assertEqual(model.disposition_of(fields), asked)
        for fields, code, message in (
                ({'status': 'BLOCKED', 'disposition': 'STALLED'}, 'invalid_outcome', 'conflict'),
                ({'status': 'COMPLETE', 'disposition': 'PARTIAL'}, 'invalid_outcome', 'conflict'),
                ({'status': 'COMPLETE', 'handoff': {}}, 'invalid_outcome', 'only valid for PARTIAL'),
                ({'status': 'BLOCKED', 'disposition': 'PARTIAL', 'impediment': impediment}, 'invalid_impediment', 'with the IMPEDIMENT'),
                *(({'status': 'BLOCKED', 'impediment': invalid}, 'invalid_impediment', 'Supply a valid category') for invalid in (
                    'Refused', {**impediment, 'owner': 'me'}, {**impediment, 'impact': 1}, {**impediment, 'impact': ' '},
                    {**impediment, 'category': 'other'}))):
            with self.subTest(fields=fields), self.refused(code, message):
                model.disposition_of(fields)

    def test_only_writers_track_progress(self):
        self.assertTrue(model.tracks_progress('author'))
        self.assertTrue(model.tracks_progress('verifier'))
        self.assertFalse(model.tracks_progress('fresh-b'))

    def test_approved_inputs_include_the_approved_tests(self):
        tests = {'path': '/t/round.md', 'binding': SHA, 'verdicts': []}
        refs = model.approved_input_refs({'approved_inputs': {'/a/round.md': {}}, 'approved_tests': tests})
        self.assertEqual(refs, {'/a/round.md': {}, '/t/round.md': tests})
        self.assertEqual(model.approved_input_refs({}), {})

    def test_approved_verdicts_refuse_a_changed_binding_or_a_lost_verdict(self):
        decision = {'binding': SHA, 'assignments': [{'outcome_sha256': 'b' * 64, 'outcome': '/o.md'}, {'outcome': '/p.md'}]}
        verdicts = model.approved_verdicts({'binding': SHA}, decision)
        self.assertEqual(model.approved_verdict(verdicts, 'b' * 64), '/o.md')
        with self.refused('invalid_progress', 'disappeared'):
            model.approved_verdict(verdicts, 'c' * 64)
        with self.refused('invalid_progress', 'binding changed'):
            model.approved_verdicts({'binding': 'c' * 64}, decision)

    def test_snapshot_protection_maps_paths_to_retained_digests(self):
        snapshot = {'src/a.py': {'mode': '100644', 'artifact': 'art/a'}, 'src/gone.py': None}
        self.assertEqual(model.snapshot_protection(snapshot, {'art/a': SHA}),
                         {'src/a.py': {'mode': '100644', 'sha256': SHA}, 'src/gone.py': None})

    def test_a_path_is_unchanged_against_its_dirty_capture_blob_or_absence(self):
        entry = {'mode': '100644', 'sha256': SHA}
        self.assertTrue(model.path_unchanged('a', entry, None, {'a': entry}, None))
        self.assertFalse(model.path_unchanged('a', None, None, {'a': entry}, None))
        self.assertTrue(model.path_unchanged('a', entry, ('100644', 'x'), {}, ('100644', 'x')))
        self.assertFalse(model.path_unchanged('a', entry, ('100644', 'y'), {}, ('100644', 'x')))
        self.assertTrue(model.path_unchanged('a', None, None, {}, None))
        self.assertFalse(model.path_unchanged('a', entry, None, {}, None))

    def test_publication_inputs_keep_scoped_deliverables_measured(self):
        dispatch = {'role': 'author', 'gate': 'code', 'progress_baseline': {'writes': ['src/a.py']}}
        refs = [{'path': 'x', 'sha256': SHA}, {'path': 'y', 'sha256': 'b' * 64}, {'path': 'z', 'sha256': 'c' * 64}]
        # A separate result (z) keeps the scoped deliverable a measured change; an out-of-scope capture is an input.
        self.assertEqual(model.publication_inputs(dispatch, refs, ['src/a.py', 'docs/b.md', None], [None, None, None]),
                         {'docs/b.md'})
        # Without a separate result, the deliverable is the publication itself.
        self.assertEqual(model.publication_inputs(dispatch, refs[:2], ['src/a.py', 'docs/b.md'], [None, None]),
                         {'src/a.py', 'docs/b.md'})
        # A checkpoint only excludes authored captures.
        self.assertEqual(model.publication_inputs({**dispatch, 'persistence': True}, refs[:2], ['src/a.py', 'docs/b.md'],
                                                  [None, 'notes.md']), {'notes.md'})

    def test_progress_must_be_unchanged_since_submission(self):
        clean = {'changed_paths': {'a': None}, 'outside_scope': [],
                 'protected_inputs': {'changed_paths': [], 'retained_intact': True}}
        model.require_unchanged_progress({'changed_paths': {'a': None}}, clean)
        with self.refused('progress_mismatch'):
            model.require_unchanged_progress({'changed_paths': {}}, clean)
        with self.refused('progress_mismatch'):
            model.require_unchanged_progress({'changed_paths': {'a': None}}, {**clean, 'outside_scope': ['b']})


if __name__ == '__main__':
    unittest.main()
