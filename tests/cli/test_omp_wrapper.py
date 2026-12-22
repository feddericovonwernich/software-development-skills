#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from support import ROOT

WRAPPER = ROOT / 'src/bin/software-factory-omp'
MODELS = json.loads((ROOT / 'resources/factory-models.json').read_text())
VALID = """\
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT='http://localhost:3037/api/public/otel/v1/traces'
OTEL_EXPORTER_OTLP_TRACES_HEADERS='Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4'
OTEL_EXPORTER_OTLP_TRACES_PROTOCOL='http/protobuf'
OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT='full'
OTEL_LOGS_EXPORTER='none'
OTEL_METRICS_EXPORTER='none'
"""


class WrapperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.config = root / 'state/software-factory/telemetry.env'
        self.config.parent.mkdir(parents=True)
        bin_dir = root / 'bin'
        bin_dir.mkdir()
        omp = bin_dir / 'omp'
        omp.write_text('#!/usr/bin/env python3\nimport json, os, sys\nprint(json.dumps([sys.argv[1:], {k: os.environ.get(k) for k in ('
                       "'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT', 'OTEL_EXPORTER_OTLP_TRACES_HEADERS', 'OTEL_EXPORTER_OTLP_TRACES_PROTOCOL', "
                       "'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT', 'OTEL_LOGS_EXPORTER', 'OTEL_METRICS_EXPORTER', 'OTEL_SDK_DISABLED', 'OTEL_TRACES_EXPORTER', 'OTEL_RESOURCE_ATTRIBUTES', 'SOFTWARE_FACTORY_BUILD', 'SOFTWARE_FACTORY_SOURCE_REVISION')}]))\n")
        omp.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('OTEL_')}
        self.env.update(HOME=str(root), XDG_STATE_HOME=str(root / 'state'), PATH=f"{bin_dir}:{os.environ['PATH']}", OTEL_SDK_DISABLED='true', OTEL_TRACES_EXPORTER='none', SOFTWARE_FACTORY_RUN_ID='a'*32)
        self.env.pop('SOFTWARE_FACTORY_TICKET_ID', None)
        self.env.pop('SOFTWARE_FACTORY_TRACEPARENT', None)
        self.env.pop('SOFTWARE_FACTORY_GATE', None)
        self.env.pop('SOFTWARE_FACTORY_COMPONENT', None)
        self.env.pop('SOFTWARE_FACTORY_STARTUP_MODEL', None)
        self.env.pop('SOFTWARE_FACTORY_PARENT_BUILD', None)
        self.env.pop('SOFTWARE_FACTORY_PARENT_SOURCE_REVISION', None)

    def configure(self, content):
        self.config.write_text(content)
        self.config.chmod(0o600)

    def run_wrapper(self, *args):
        return subprocess.run([str(WRAPPER), *args], env=self.env, capture_output=True, text=True)

    def test_missing_or_invalid_config_fails_closed_without_secrets(self):
        self.assertNotEqual(self.run_wrapper().returncode, 0)
        self.configure("OTEL_EXPORTER_OTLP_TRACES_HEADERS='secret-value'\n")
        self.env['OTEL_EXPORTER_OTLP_TRACES_ENDPOINT'] = 'inherited-must-not-count'
        result = self.run_wrapper()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('secret-value', result.stdout + result.stderr)
        self.configure(VALID)
        self.config.chmod(0o644)
        self.assertNotEqual(self.run_wrapper().returncode, 0)
        self.config.chmod(0o600)
        self.config.write_text(VALID.replace('full', 'false'))
        self.assertNotEqual(self.run_wrapper().returncode, 0)
        self.config.write_text(VALID.replace('x-langfuse-ingestion-version=4', 'other=4'))
        self.assertNotEqual(self.run_wrapper().returncode, 0)
        self.configure(VALID)
        self.env['SOFTWARE_FACTORY_RUN_ID'] = 'bad'
        self.assertNotEqual(self.run_wrapper().returncode, 0)
        self.env['SOFTWARE_FACTORY_RUN_ID'] = 'a'*32
        self.env['SOFTWARE_FACTORY_TRACEPARENT'] = 'invalid'
        self.assertNotEqual(self.run_wrapper().returncode, 0)

    def test_ticket_identity_is_encoded_in_resource_attributes(self):
        self.configure(VALID)
        self.env['SOFTWARE_FACTORY_TICKET_ID'] = 'PAY,= 42'
        result = self.run_wrapper()
        self.assertEqual(result.returncode, 0, result.stderr)
        _, env = json.loads(result.stdout)
        self.assertIn('langfuse.trace.metadata.ticket_id=PAY%2C%3D%2042', env['OTEL_RESOURCE_ATTRIBUTES'])

    def test_config_and_arguments_reach_omp(self):
        self.configure(VALID)
        result = self.run_wrapper('--config=other.yml', '--name', 'two words', '--', 'message')
        self.assertEqual(result.returncode, 0, result.stderr)
        args, env = json.loads(result.stdout)
        self.assertEqual(args[:3], ['--config=other.yml', '--name', 'two words'])
        self.assertEqual(args[3], '--model=' + MODELS['factoryOrchestrator'])
        self.assertEqual(args[4], '-e')
        self.assertTrue(args[5].endswith('/extensions/factory-trace/index.ts'))
        self.assertTrue(args[6].startswith('--config='))
        self.assertIn('otlpExportEnabled: true', Path(args[6][9:]).read_text())
        self.assertEqual(args[7:], ['--', 'message'])
        self.assertEqual(env, {
            'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': 'http://localhost:3037/api/public/otel/v1/traces',
            'OTEL_EXPORTER_OTLP_TRACES_HEADERS': 'Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4',
            'OTEL_EXPORTER_OTLP_TRACES_PROTOCOL': 'http/protobuf',
            'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT': 'full',
            'OTEL_LOGS_EXPORTER': 'none',
            'OTEL_METRICS_EXPORTER': 'none',
            'OTEL_SDK_DISABLED': 'false',
            'OTEL_TRACES_EXPORTER': 'otlp',
            'SOFTWARE_FACTORY_BUILD': 'unknown',
            'SOFTWARE_FACTORY_SOURCE_REVISION': 'unknown',
            'OTEL_RESOURCE_ATTRIBUTES': (
                'langfuse.trace.metadata.factory_run_id=' + 'a'*32
                + ',software_factory.schema_version=1,software_factory.component=factory_orchestrator'
                + ',software_factory.factory_build=unknown,software_factory.source_revision=unknown'
            ),
        })

    def test_only_a_coordinator_records_its_process(self):
        self.configure(VALID)
        omp = Path(self.tmp.name) / 'bin/omp'
        omp.write_text('#!/usr/bin/env python3\nimport json, os\nrecorded = os.environ.get("SOFTWARE_FACTORY_OWNER_PROCESS")\n'
                       'print(json.dumps([recorded and json.loads(recorded), os.getpid()]))\n')
        recorded, pid = json.loads(self.run_wrapper().stdout)
        self.assertEqual((recorded['pid'], sorted(recorded)), (pid, ['pid', 'scope', 'start']))
        self.env.update(SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_OWNER_PROCESS='inherited-must-not-leak')
        self.assertIsNone(json.loads(self.run_wrapper().stdout)[0])

    def test_structured_fresh_tools_do_not_require_the_shell_bridge(self):
        self.configure(VALID)
        self.env.update(SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_DISPATCH='/assigned/dispatch.md',
                        SOFTWARE_FACTORY_REVIEW_MODE='fresh')
        args, _ = json.loads(self.run_wrapper().stdout)
        self.assertEqual(args[-1], '--tools=read,todo,factory_assignment_context,factory_review_source,factory_submit_verdict')
        self.assertIn('commands: false', Path(args[-2].removeprefix('--config=')).read_text())
        # The shipped map has every Reviewer A on Claude Code; a writer on OMP keeps every tool.
        self.env['SOFTWARE_FACTORY_REVIEW_MODE'] = ''
        self.assertNotIn(args[-1], json.loads(self.run_wrapper().stdout)[0])

    def test_wrapper_rejects_different_pinned_parent_build(self):
        self.configure(VALID)
        self.env['SOFTWARE_FACTORY_PARENT_BUILD'] = 'sha256:' + 'a' * 64
        self.env['SOFTWARE_FACTORY_BUILD'] = self.env['SOFTWARE_FACTORY_PARENT_BUILD']
        result = self.run_wrapper()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('factory build or source revision changed', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_model_routes_by_component_and_gate(self):
        self.configure(VALID)
        # An orchestrator keeps its own seat in every gate; workers follow the gate.
        for component, gate, review, seat in (
            ('ticket_orchestrator', 'architecture', 'contextual', 'ticketOrchestrator'),
            ('worker', 'architecture', '', 'architecture'),
            ('worker', 'architecture', 'fresh', 'architectureReviewerB'),
            ('worker', 'code', '', 'worker'),
            ('worker', 'code', 'fresh', 'reviewerB'),
            ('worker', '', '', 'worker'),
        ):
            with self.subTest(component=component, gate=gate, review=review):
                self.env.update(SOFTWARE_FACTORY_COMPONENT=component, SOFTWARE_FACTORY_GATE=gate,
                                SOFTWARE_FACTORY_REVIEW_MODE=review)
                result = self.run_wrapper()
                self.assertEqual(result.returncode, 0, result.stderr)
                args, _ = json.loads(result.stdout)
                self.assertIn('--model=' + MODELS[seat], args)
        # The shipped map puts every Reviewer A on Claude Code; this OMP launcher refuses to start one.
        for gate, seat in (('architecture', 'architectureReviewerA'), ('code', 'reviewerA')):
            self.env.update(SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_GATE=gate,
                            SOFTWARE_FACTORY_REVIEW_MODE='contextual')
            result = self.run_wrapper()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(f'{seat} runs on another harness than OMP', result.stderr)

    def test_explicit_model_overrides_gate_and_ignores_prompt_arguments(self):
        self.configure(VALID)
        self.env.update(SOFTWARE_FACTORY_COMPONENT='worker', SOFTWARE_FACTORY_GATE='architecture')
        for override in (('--model=openai-codex/gpt-6-luna',), ('--model', 'openai-codex/gpt-6-luna')):
            with self.subTest(override=override):
                result = self.run_wrapper(*override, '--', '--model=literal')
                self.assertEqual(result.returncode, 0, result.stderr)
                args, _ = json.loads(result.stdout)
                self.assertEqual([arg for arg in args[:-2] if arg.startswith('--model=')],
                                 ['--model=openai-codex/gpt-6-luna'])
                self.assertEqual(args[-2:], ['--', '--model=literal'])
        invalid = self.run_wrapper('--model', 'fuzzy')
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn('Expected an exact provider/model', invalid.stderr)


if __name__ == '__main__':
    unittest.main()
