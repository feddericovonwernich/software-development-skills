import json
from pathlib import Path
import tempfile
import unittest

from support import factory_process
from support.cli import FACTORY, project


RUN_KEY = 'resourceAttributes.langfuse.trace.metadata.factory_run_id'


def page(request, cursor, *rows):
    meta = {} if cursor is None else {'cursor': cursor}
    return json.dumps({'request_cursor': request, 'meta': meta, 'data': rows})


class FactoryProjectionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='factory projection ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        project(self.root)

    def report(self, action, *lines, status=0):
        pages = self.root / 'raw pages.ndjson'
        pages.write_text('\n'.join(lines) + '\n')
        result = factory_process.run(
            [FACTORY, '--root', self.root, 'telemetry', action, '--run', 'r-test', '--pages', pages],
            cwd=self.root, capture_output=True, text=True, timeout=10,
        )
        output = result.stdout + result.stderr
        self.assertNotIn('private-payload', output)
        self.assertNotIn('Traceback', output)
        self.assertEqual(result.returncode, status, output)
        report = json.loads(result.stdout)
        self.assertIs(report['ok'], status == 0)
        self.assertEqual(bool(report['violations']), status != 0)
        return report['data']

    def test_raw_pages_are_projected_through_empty_continuation(self):
        generation = {
            'id': 'gen', 'traceId': 'trace', 'type': 'GENERATION', 'name': 'private-payload-name',
            'input': {'prompt': 'private-payload-input'}, 'output': 'private-payload-output',
            'metadata': {RUN_KEY: 'r-test', 'attributes.omp.preview': 'private-payload-preview'},
            'usageDetails': {'total': 17}, 'totalCost': 0, 'costDetails': {},
        }
        pair = {
            'id': 'pair', 'traceId': 'trace', 'type': 'SPAN', 'name': 'factory.review_pair',
            'metadata': {
                RUN_KEY: 'r-test', 'unrelated': 'private-payload-metadata',
                'attributes.software_factory.record_id': 'record-1',
                'attributes.software_factory.review_pair_id': 'pair-1',
                'attributes.software_factory.review_binding_id': 'binding-1',
                'attributes.software_factory.expected_modes': 'contextual,fresh',
            },
        }
        pages = (page(None, 'a', generation), page('a', 'b'), page('b', None, pair))
        self.report('summary', *pages)
        self.assertEqual(self.report('reviews', *pages)['expected_pairs'], 1)

    def test_summary_cost_and_generation_deduplication(self):
        def generation(record_id, cost_marker):
            row = {
                "id": record_id, "traceId": "trace", "type": "GENERATION",
                "metadata": {RUN_KEY: "r-test"},
                "usageDetails": {"total": 17},
            }
            if cost_marker is not None:
                row.update(totalCost=cost_marker, costDetails={"total": cost_marker})
            return row

        known = generation("gen-known", 0.25)
        missing = generation("gen-missing", None)
        # Replayed generation IDs count once, including usage and priced cost.
        summary = self.report("summary", page(None, None, known, known))
        self.assertEqual(summary["usage"], {"total": 17, "unknown": 0})
        self.assertEqual(summary["cost"], 0.25)

        summary = self.report("summary", page(None, None, known, missing))
        self.assertEqual(summary["cost"], None)
        self.assertEqual(summary["usage"], {"total": 34, "unknown": 0})

    def test_rejects_invalid_exports_without_disclosing_raw_content(self):
        first = page(None, 'a')
        cases = {
            'incomplete': [first],
            'gap': [first, page('b', None)],
            'repeated cursor': [first, page('a', 'a'), page('a', None)],
            'after terminal': [page(None, None), page(None, None)],
            'missing request cursor': ['{"data": [], "meta": {}}'],
            'malformed page': ['{"request_cursor": null, "data": "private-payload", "meta": {}}'],
            'invalid JSON': [first, '{"private-payload":'],
        }
        for action in ('summary', 'reviews'):
            for name, lines in cases.items():
                with self.subTest(action=action, case=name):
                    self.report(action, *lines, status=1)
