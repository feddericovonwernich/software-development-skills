"""Feedback.

The Assignment's rules asked with plain values. The commands' behavioural tests cover them end to end;
these pin each rule on its own.
"""
import unittest

from support.assignment import ModelTest
from factorylib.delivery import assignment as model


class FeedbackTest(ModelTest):
    def test_sanitized_text(self):
        self.assertTrue(model.sanitized('Gate output was truncated'))
        for value in ('', ' ', 'two\nlines', 'two\rlines', 'cut...', 'token: abc', 'Bearer xyz', None):
            with self.subTest(value=value):
                self.assertFalse(model.sanitized(value))

    def test_entry_ids(self):
        self.assertEqual(model.entry_ids('a1:1, a2:3'), {'a1:1', 'a2:3'})
        for value in ('a1:1,a1:1', 'a1:0', 'a1'):
            with self.subTest(value=value), self.refused('invalid_feedback'):
                model.entry_ids(value)

    def test_authorized_assignments(self):
        row = {'assignment': 'a1', 'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author'}
        self.assertEqual(model.authorized_assignments({'assignments': [row]}),
                         {'a1': {'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author'}})
        for data, message in (([], 'assignments list'), ({}, 'assignments list'), ({'assignments': ['a1']}, 'incomplete'),
                              ({'assignments': [{**row, 'run': ''}]}, 'incomplete'),
                              ({'assignments': [{**row, 'assignment': 'a/1'}]}, 'identifier'),
                              ({'assignments': [row, row]}, 'Duplicate')):
            with self.subTest(data=data), self.refused('invalid_assignments', message):
                model.authorized_assignments(data)

    def test_feedback_entries(self):
        entry = {'id': 'a1:1', 'actor_role': 'w1/author', 'run': 'u', 'ticket': 't', 'observation': 'Slow gate',
                 'impact': 'Waited', 'affected_tool': 'factory'}
        fields = {'assignment': 'a1', 'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author'}
        invalid, duplicate = 'invalid_feedback', 'duplicate_feedback_id'
        for item, code in ((None, invalid), ({**entry, 'extra': 1}, invalid),
                           ({key: value for key, value in entry.items() if key != 'impact'}, invalid),
                           (entry, duplicate), ({**entry, 'id': 3}, duplicate), ({**entry, 'id': 'a2:3'}, duplicate),
                           ({**entry, 'id': 'a1:3', 'impact': 'secret=1'}, invalid),
                           ({**entry, 'id': 'a1:3', 'suggestion': 'secret=1'}, invalid),
                           ({**entry, 'id': 'a1:3', 'actor_role': 'w2/author'}, invalid),
                           ({**entry, 'id': 'a1:3', 'run': 'v'}, invalid), ({**entry, 'id': 'a1:3', 'ticket': 's'}, invalid)):
            with self.subTest(item=item):
                ids = set()
                # A refused entry never hides the ones after it.
                entries, violations = model.feedback_entries(
                    {**fields, 'entries': [entry, item, {**entry, 'id': 'a1:2', 'suggestion': 'Cache'}]}, 'a1', None, ids)
                self.assertEqual([(e['id'], e.get('suggestion')) for e in entries], [('a1:1', None), ('a1:2', 'Cache')])
                self.assertEqual(ids, {'a1:1', 'a1:2'})
                self.assertEqual([v['code'] for v in violations], [code])

    def test_feedback_comes_from_an_authorized_assignment(self):
        fields = {'assignment': 'a1', 'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author', 'entries': [{}]}
        row = {'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author'}
        self.assertEqual(model.feedback_entries(fields, 'a1', {'a1': row}, set())[1][0]['message'], 'Invalid feedback entry')
        identity = ('invalid_feedback', 'Invalid assignment identity')
        unauthorized = ('unauthorized_feedback', 'Feedback assignment is not authorized')
        missing = ('invalid_feedback', 'Feedback entries are missing')
        for changed, stem, authorized, (code, message) in (
                ({}, 'a2', None, identity), ({'writer': 3}, 'a1', None, identity), ({'run': ''}, 'a1', None, identity),
                ({'assignment': 'a 1'}, 'a 1', None, identity), ({}, 'a1', {}, unauthorized),
                ({}, 'a1', {'a1': {**row, 'writer': 'w2'}}, unauthorized), ({'entries': []}, 'a1', None, missing),
                ({'entries': {'id': 'a1:1'}}, 'a1', None, missing)):
            with self.subTest(changed=changed, stem=stem, authorized=authorized):
                self.assertEqual(model.feedback_entries({**fields, **changed}, stem, authorized, set()),
                                 ([], [{'code': code, 'message': message}]))


if __name__ == '__main__':
    unittest.main()
