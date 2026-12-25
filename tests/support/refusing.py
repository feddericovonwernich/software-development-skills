"""A test case that asserts the code of a refusal."""
from pathlib import Path
import sys
import unittest

from support.cli import FACTORY

sys.path.insert(0, str(Path(FACTORY).parent))
from factorylib.core import Failure


class Refusing(unittest.TestCase):
    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(Failure) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return str(caught.exception)
