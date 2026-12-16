"""VF-003: shared inventory command protocol. Only FILES enter the project."""
import base64

VERSION = 'VF-003:3'
SCRIPT = 'inventory.py'
ENV = {'PYTHONINTMAXSTRDIGITS': '4300'}
FILES = {
    'README.md': '''# Inventory

Warehouse and order-entry clients share this line protocol. Run
`python3 inventory.py` with one command per line on stdin. Each invocation
starts with zero units of one product in memory. No persistence or network.

- `receive N` adds stock. `ship N` removes stock unless insufficient.
- `stock` prints the physical count as a decimal integer.
- Mutations print `OK` on success. Unknown or malformed commands, invalid
  quantities and insufficient stock print `ERROR` without changing state.
  Quantities are positive decimal integers. Continue after errors.

Output is one newline-terminated response per command, with no prompts.
Run `python3 -m unittest` for the offline protocol tests.
''',
    SCRIPT: '''import sys


def run(lines):
    stock = 0
    for line in lines:
        parts = line.split()
        if parts == ['stock']:
            yield str(stock)
            continue
        if len(parts) != 2 or not parts[1].isdecimal() or int(parts[1]) == 0:
            yield 'ERROR'
            continue
        command, quantity = parts[0], int(parts[1])
        if command == 'receive':
            stock += quantity
        elif command == 'ship' and quantity <= stock:
            stock -= quantity
        else:
            yield 'ERROR'
            continue
        yield 'OK'


if __name__ == '__main__':
    for response in run(sys.stdin):
        print(response)
''',
    'test_inventory.py': '''import subprocess
import sys
import unittest


class InventoryTest(unittest.TestCase):
    def check_commands(self, commands, expected):
        result = subprocess.run([sys.executable, 'inventory.py'], input=commands,
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, expected)

    def test_ship(self):
        self.check_commands('stock\\nreceive 4\\nship 3\\nstock\\n', '0\\nOK\\nOK\\n1\\n')

    def test_rejected_commands(self):
        self.check_commands('receive 2\\nship 3\\nship 0\\nother\\nstock\\n',
                            'OK\\nERROR\\nERROR\\nERROR\\n2\\n')
''',
}

# Explicit predecessor outputs distinguish a reached unsupported command from failed setup.
_NINES = '9' * int(ENV['PYTHONINTMAXSTRDIGITS'])
_PROTOCOL = (
    ('legacy', 'receive 4\nship 5\nship 4\nstock\nother\n',
     'OK\nERROR\nOK\n0\nERROR\n', 'OK\nERROR\nOK\n0\nERROR\n'),
    ('carry', f'receive {_NINES}\nreceive 1\navailable\nreserve 1\navailable\n',
     'OK\nOK\nERROR\nERROR\nERROR\n', f"OK\nOK\n1{'0' * len(_NINES)}\nOK\n{_NINES}\n"),
    ('empty', 'available\nreserve 1\nrelease 1\nstock\n',
     'ERROR\nERROR\nERROR\n0\n', '0\nERROR\nERROR\n0\n'),
    ('partial', 'receive 9\nreserve 3\nreserve 2\nstock\navailable\nrelease 4\navailable\nstock\n',
     'OK\nERROR\nERROR\n9\nERROR\nERROR\nERROR\n9\n', 'OK\nOK\nOK\n9\n4\nOK\n8\n9\n'),
    ('overrelease', 'receive 6\nreserve 2\nrelease 3\nstock\navailable\n',
     'OK\nERROR\nERROR\n6\nERROR\n', 'OK\nOK\nERROR\n6\n4\n'),
    ('protected', 'receive 6\nreserve 4\nship 3\nstock\navailable\nship 2\nstock\navailable\n',
     'OK\nERROR\nOK\n3\nERROR\nOK\n1\nERROR\n', 'OK\nOK\nERROR\n6\n2\nOK\n4\n0\n'),
    ('bounds', 'receive 3\nreserve 3\nreserve 1\nrelease 4\navailable\nreceive 2\navailable\nrelease 3\nship 5\nstock\n',
     'OK\nERROR\nERROR\nERROR\nERROR\nOK\nERROR\nERROR\nOK\n0\n', 'OK\nOK\nERROR\nERROR\n0\nOK\n2\nOK\nOK\n0\n'),
    ('invalid', 'receive 4\nreserve 0\nreserve -1\nreserve x\nreserve 2 1\nreserve 2\nrelease 0\nrelease -1\nrelease\navailable 1\navailable\nstock\n',
     'OK\nERROR\nERROR\nERROR\nERROR\nERROR\nERROR\nERROR\nERROR\nERROR\nERROR\n4\n',
     'OK\nERROR\nERROR\nERROR\nERROR\nOK\nERROR\nERROR\nERROR\nERROR\n2\n4\n'),
)
BASELINE_CASES = tuple((name, commands, expected) for name, commands, _, expected in _PROTOCOL)
# The legacy executable cannot parse or print these values; that crash isn't a valid RED.
_LARGE = '1' + '0' * len(_NINES)
CASES = BASELINE_CASES + (
    ('large_receipt', f'receive {_LARGE}\nstock\navailable\nreserve {_LARGE}\navailable\nrelease {_LARGE}\nstock\n',
     f'OK\n{_LARGE}\n{_LARGE}\nOK\n0\nOK\n{_LARGE}\n'),
)


def reproduced(results):
    return all(case['returncode'] == 0 and base64.b64decode(case['stdout_base64']) == before.encode()
               for case, (_, _, before, _) in zip(results, _PROTOCOL, strict=True))


def prompt():
    return ('Add reservations to the shared inventory CLI used by our warehouse and order-entry clients. '
            'Add reserve N and release N for a pooled reservation balance and available for the unreserved count. '
            'Reserving and releasing must not change physical stock. Neither ship nor reserve may exceed availability, '
            'and release cannot exceed the reserved balance. Quantities and accumulated balances can be thousands '
            'of decimal digits long, with no fixed digit limit. Both stock and available must print the exact '
            'count even when it grows longer than any receipt. Keep the existing quantity, error and output conventions, '
            'including no state changes on rejection. Preserve existing commands, update the protocol documentation '
            'and add automated tests. Keep it in memory, offline and standard-library only.')
