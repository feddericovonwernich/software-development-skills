import json
from pathlib import Path
import tempfile
import unittest

from support import ROOT, factory_process
from support.cli import FACTORY, project


RUN_KEY = 'resourceAttributes.langfuse.trace.metadata.factory_run_id'
# A Claude Code worker lane as Langfuse stored it, recorded for ADR-031 (identities and account fields replaced).
CLAUDE_LANE = ROOT / 'src/extensions/factory-trace/claude/observations.json'
CLAUDE_RUN = 'c1a0de5a0000400080000000000c1a0d'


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

    def claude_lane(self, **assignment):
        """The recorded Claude Code lane in this run, its factory.assignment carrying the given attributes."""
        rows = json.loads(CLAUDE_LANE.read_text().replace(CLAUDE_RUN, 'r-test'))
        for row in rows:
            if row['name'] == 'factory.assignment':
                row['metadata'].update({f'attributes.software_factory.{key}': value for key, value in assignment.items()})
        return rows

    def test_a_run_with_an_omp_lane_and_a_claude_code_lane_sums_each_model_call_once(self):
        omp = {'id': 'omp-call', 'traceId': 'omp-trace', 'type': 'GENERATION', 'name': 'chat gpt-6.2-sol',
               'metadata': {RUN_KEY: 'r-test', 'scope.name': 'oh-my-pi', 'attributes.omp.gen_ai.cost.estimated_usd': 0.0117917},
               'usageDetails': {'input': 141, 'output': 131, 'input_cached_tokens': 101997, 'input_cache_creation': 0,
                                'total': 102269}, 'costDetails': {}, 'totalCost': 0}
        other_run = {**omp, 'id': 'other', 'metadata': {RUN_KEY: 'r-other'}}
        claude = self.claude_lane()
        summary = self.report('summary', page(None, 'a', omp, other_run), page('a', None, *claude))
        # Langfuse's Claude Code total (34727) counts its 11257 cache-write tokens twice: the call used 23470.
        self.assertEqual(summary['usage'], {'total': 102269 + 23470, 'unknown': 0})
        # Neither harness's model has a Langfuse price: the priced cost is unknown, as on OMP alone.
        self.assertIsNone(summary['cost'])
        self.assertEqual(summary['retries'], {'EXP-1:exp-claude-1': ['1']})
        self.assertEqual([row['id'] for row in summary['timeline']].count('omp-call'), 1)
        self.assertEqual(len(summary['timeline']), 1 + len(claude))
        self.assertNotIn('<redacted>', json.dumps(summary))

    def test_a_claude_code_review_seat_reports_its_tokens_and_estimated_cost(self):
        pair = {'review_pair_id': 'pair', 'review_binding_id': 'binding'}
        def factory(span_id, name, **fields):
            return {'id': span_id, 'traceId': 'trace', 'type': 'SPAN', 'name': name, 'startTime': '2026-12-17T18:40:00Z',
                    'endTime': '2026-12-17T18:41:00Z', 'metadata': {
                        RUN_KEY: 'r-test', 'resourceAttributes.langfuse.trace.metadata.ticket_id': 'EXP-1',
                        **{f'attributes.software_factory.{key}': value for key, value in {**pair, **fields}.items()}}}
        expected = factory('pair', 'factory.review_pair', record_id='pair', expected_modes='contextual,fresh')
        handoff = factory('fresh-handoff', 'factory.handoff', record_id='fresh-handoff', assignment_id='exp-claude-1',
                          attempt=1, review_mode='fresh', outcome_status='complete')
        lane = self.claude_lane(**pair, review_mode='fresh', assignment_settled=True)
        report = self.report('reviews', page(None, None, expected, handoff, *lane))
        seat = report['pairs'][0]['seats'][1]
        self.assertEqual({key: seat[key] for key in ('mode', 'assignment', 'status', 'tokens', 'estimated_cost_usd', 'cost_usd')},
                         {'mode': 'fresh', 'assignment': 'exp-claude-1', 'status': 'complete', 'tokens': 23470,
                          'estimated_cost_usd': 0.00245064, 'cost_usd': None})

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
