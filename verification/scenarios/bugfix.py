"""VF-002: CSV Reports. Only FILES belong in the installed project."""

VERSION = 'VF-002:1'
SCRIPT = 'report.py'
FILES = {
    'README.md': '''# CSV Reports

Run `python3 report.py` with a UTF-8 CSV file on standard input. The first
nonblank record is the header. Ignore blank lines, not records with empty
fields. Print `Rows: N` then `Columns: M`, each on its own line. N counts
data records; M is the header width. Empty input gives zero for both.
Use standard CSV quoting, including embedded newlines. Run the offline
suite with `python3 -m unittest` (Python 3, standard library only).
''',
    SCRIPT: '''import csv
import sys


def summarize(stream):
    records = (row for row in csv.reader(stream) if row)
    header = next(records, [])
    return int(bool(header)) + sum(1 for row in records), len(header)


if __name__ == '__main__':
    rows, columns = summarize(sys.stdin)
    print(f'Rows: {rows}')
    print(f'Columns: {columns}')
''',
    'test_report.py': '''from io import StringIO
import unittest

from report import summarize


class ReportTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(summarize(StringIO('')), (0, 0))

    def test_quoted_column(self):
        self.assertEqual(summarize(StringIO('"last, first",region\\n'))[1], 2)
''',
}

CASES = (
    ('empty', '', 'Rows: 0\nColumns: 0\n'),
    ('blank', '\r\n\n', 'Rows: 0\nColumns: 0\n'),
    ('header', 'name,region', 'Rows: 0\nColumns: 2\n'),
    ('ordinary', 'id,name\n1,A\n2,B\n', 'Rows: 2\nColumns: 2\n'),
    ('quoted', '\r\n"a,b",item,note\r\n1,東京,"first\r\nsecond"\r\n\r\n,,\r\n', 'Rows: 2\nColumns: 3\n'),
    ('repeated', 'city\ncity\nZürich', 'Rows: 2\nColumns: 1\n'),
)


def reproduced(results):
    import base64

    for case in results:
        expected = case['expected']
        if case['case'] not in ('empty', 'blank'):
            count, columns = expected.splitlines()
            expected = f'Rows: {int(count.split()[1]) + 1}\n{columns}\n'
        if case['returncode'] != 0 or base64.b64decode(case['stdout_base64']) != expected.encode():
            return False
    return True


def prompt():
    return ('Our CSV report generator incorrectly counts the header as a data row. '
            'Please fix it without changing the existing output format and add a regression test.')
