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
        for value in ('', ' ', 'two\nlines', 'cut...', 'token: abc', 'Bearer xyz', None):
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
        for data, message in (({}, 'assignments list'), ({'assignments': [{**row, 'run': ''}]}, 'incomplete'),
                              ({'assignments': [{**row, 'assignment': 'a/1'}]}, 'identifier'),
                              ({'assignments': [row, row]}, 'Duplicate')):
            with self.subTest(message=message), self.refused('invalid_assignments', message):
                model.authorized_assignments(data)

    def test_feedback_entries(self):
        entry = {'id': 'a1:1', 'actor_role': 'w1/author', 'run': 'u', 'ticket': 't', 'observation': 'Slow gate',
                 'impact': 'Waited', 'affected_tool': 'factory'}
        fields = {'assignment': 'a1', 'writer': 'w1', 'run': 'u', 'ticket': 't', 'role': 'author',
                  'entries': [entry, {**entry, 'suggestion': 'Cache'}, {**entry, 'id': 'a1:2', 'suggestion': 'Cache'},
                              {**entry, 'id': 'a1:3', 'impact': 'secret=1'}, {**entry, 'id': 'a1:4', 'extra': 1}]}
        ids = set()
        entries, violations = model.feedback_entries(fields, 'a1', None, ids)
        self.assertEqual([e['id'] for e in entries], ['a1:1', 'a1:2'])
        self.assertEqual(entries[1]['suggestion'], 'Cache')
        self.assertEqual(ids, {'a1:1', 'a1:2'})
        self.assertEqual([v['code'] for v in violations], ['duplicate_feedback_id', 'invalid_feedback', 'invalid_feedback'])
        other = {'a1': {'writer': 'w2', 'run': 'u', 'ticket': 't', 'role': 'author'}}
        for stem, authorized, code, message in (('a2', None, 'invalid_feedback', 'Invalid assignment identity'),
                                                ('a1', other, 'unauthorized_feedback',
                                                 'Feedback assignment is not authorized')):
            with self.subTest(stem=stem):
                self.assertEqual(model.feedback_entries(fields, stem, authorized, set()),
                                 ([], [{'code': code, 'message': message}]))
        self.assertEqual(model.feedback_entries({**fields, 'entries': []}, 'a1', None, set())[1][0]['message'],
                         'Feedback entries are missing')


if __name__ == '__main__':
    unittest.main()
