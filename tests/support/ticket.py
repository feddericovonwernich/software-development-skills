"""Shared values and assertions for the TicketDelivery model tests."""
import sys

from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib.core import Failure

DIGEST = 'a' * 64
SETTLED = ('idle', 'done')


def refuses(test, code, call, *args, **kwargs):
    with test.assertRaises(Failure) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.code, code)
    return caught.exception


def never():
    raise AssertionError('observed although the decision did not need it')


TICKET = dict(record='/rec', run='r', ticket='T-1', dispatch='/d', assignment='o-01', attempt=1, outcome='/out',
              orchestrator='o', sha256=DIGEST, feedback='/f')
