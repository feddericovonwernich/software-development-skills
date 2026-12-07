#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

WRAPPER = Path(__file__).resolve().parents[1] / 'bin/software-factory-omp'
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
                       "'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT', 'OTEL_LOGS_EXPORTER', 'OTEL_METRICS_EXPORTER', 'OTEL_SDK_DISABLED', 'OTEL_TRACES_EXPORTER', 'OTEL_RESOURCE_ATTRIBUTES')}]))\n")
        omp.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('OTEL_')}
        self.env.update(HOME=str(root), XDG_STATE_HOME=str(root / 'state'), PATH=f"{bin_dir}:{os.environ['PATH']}", OTEL_SDK_DISABLED='true', OTEL_TRACES_EXPORTER='none', SOFTWARE_FACTORY_RUN_ID='a'*32)
        self.env.pop('SOFTWARE_FACTORY_TICKET_ID', None)
        self.env.pop('SOFTWARE_FACTORY_TRACEPARENT', None)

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
        self.assertEqual(args[3], '-e')
        self.assertTrue(args[4].endswith('/extensions/factory-trace/index.ts'))
        self.assertTrue(args[5].startswith('--config='))
        self.assertIn('otlpExportEnabled: true', Path(args[5][9:]).read_text())
        self.assertEqual(args[6:], ['--', 'message'])
        self.assertEqual(env, {
            'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': 'http://localhost:3037/api/public/otel/v1/traces',
            'OTEL_EXPORTER_OTLP_TRACES_HEADERS': 'Authorization=Basic%20c2VjcmV0,x-langfuse-ingestion-version=4',
            'OTEL_EXPORTER_OTLP_TRACES_PROTOCOL': 'http/protobuf',
            'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT': 'full',
            'OTEL_LOGS_EXPORTER': 'none',
            'OTEL_METRICS_EXPORTER': 'none',
            'OTEL_SDK_DISABLED': 'false',
            'OTEL_TRACES_EXPORTER': 'otlp',
            'OTEL_RESOURCE_ATTRIBUTES': (
                'langfuse.trace.metadata.factory_run_id=' + 'a'*32
                + ',software_factory.schema_version=1,software_factory.component=factory_orchestrator'
            ),
        })


if __name__ == '__main__':
    unittest.main()
