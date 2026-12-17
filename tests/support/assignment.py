"""The Assignment model's tests: a refusal assertion and the values they share."""
from contextlib import contextmanager
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure

SHA = 'a' * 64
UUID = '12345678-abcd-4def-8123-567812345678'


class ModelTest(unittest.TestCase):
    @contextmanager
    def refused(self, code, message=None):
        with self.assertRaises(Failure) as caught:
            yield
        self.assertEqual(caught.exception.code, code)
        if message is not None:
            self.assertIn(message, str(caught.exception))


def never():
    raise AssertionError('observed although the decision did not need it')
