"""Whether a factory in a container can use its models, asked before any lane starts (ADR-042)."""
from argparse import Namespace
import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from support import ROOT
from support.claude import REFUSED_TOKENS, TOKEN
from support.cli import FACTORY

sys.path.insert(0, str(FACTORY.parent))
from factorylib import runtime
from factorylib.cli import _lanes, runtime as commands
from factorylib.core import Failure
from factorylib.runtime import _logins

MODELS = {'omp': ['openai-codex/a', 'openai-codex/b'], 'claude': ['claude-opus-5-5']}
CLAUDE = f'''#!{sys.executable}
import json, os, pathlib
given = os.environ.get('CLAUDE_CODE_OAUTH_TOKEN'), os.environ.get('ANTHROPIC_API_KEY')
answer = json.loads(pathlib.Path(__file__).with_name('answer').read_text())
print(json.dumps(answer) if given == ({TOKEN!r}, None) else 'wrong login')
'''


class Gateway(BaseHTTPRequestHandler):
    def do_GET(self):
        known = self.headers['Authorization'] == 'Bearer the-client' and self.path == '/v1/models'
        self.send_response(self.server.status if known else 401)
        self.end_headers()
        self.wfile.write(json.dumps(dict(data=[dict(id=model) for model in self.server.models])
                                    if self.server.models is not None else {}).encode())

    def log_message(self, *_):
        pass


class LoginsTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.gateway = ThreadingHTTPServer(('127.0.0.1', 0), Gateway)
        self.gateway.models, self.gateway.status = MODELS['omp'], 200
        threading.Thread(target=self.gateway.serve_forever, daemon=True).start()
        self.addCleanup(self.gateway.server_close)
        self.addCleanup(self.gateway.shutdown)
        self.enterContext(patch.object(_logins, 'GATEWAY', f'http://127.0.0.1:{self.gateway.server_port}'))
        self.enterContext(patch.object(runtime, 'IDENTITY', self.home))
        self.named = self.enterContext(patch.object(_lanes, 'models', return_value=MODELS))
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), PATH=f'{self.home}:{os.environ["PATH"]}',
                                     ANTHROPIC_API_KEY='inherited', http_proxy='http://127.0.0.1:1'))
        self.write('claude', CLAUDE, 0o755)
        self.client()
        self.token()
        self.answers(is_error=False, result='OK')

    def write(self, name, text, mode=0o600):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.write_text(text)
        path.chmod(mode)
        return path

    def client(self, token='the-client'):
        return self.write('.omp/agent/models.yml', f'providers:\n  openai-codex:\n    apiKey: {token}\n')

    def token(self, text=TOKEN, days=0, mode=0o600):
        day = datetime.date.today() - datetime.timedelta(days)
        return self.write('.config/software-factory/claude.token', f'{text}\n{day}\n', mode)

    def answers(self, **answer):
        self.write('answer', json.dumps(answer))

    def refused(self, reason):
        with self.assertRaisesRegex(Failure, reason) as refusal:
            commands.logins(Namespace(root=ROOT))
        self.assertNotIn('sk-ant', str(refusal.exception))

    def test_each_refusal_names_what_the_host_has_to_do(self):
        self.gateway.models = MODELS['omp'][:1]
        self.refused('does not let this factory use openai-codex/b.*factory-sandbox models')
        self.gateway.models = []
        self.refused('omp auth-broker login openai-codex')
        self.gateway.models = None
        self.refused('does not answer.*factory-sandbox start')
        self.gateway.models = []
        for status in (401, 403):
            self.gateway.status = status
            self.refused('does not know this factory.*factory-sandbox login')
        self.gateway.status = 502
        self.refused('does not answer.*factory-sandbox start')
        self.client('another')
        self.refused('does not know this factory.*factory-sandbox login')
        for text in ('', '{', 'providers: []'):
            self.write('.omp/agent/models.yml', text)
            self.refused('does not know this factory')
        self.client()
        with patch.object(_logins, 'GATEWAY', 'http://127.0.0.1:1'):
            self.refused('does not answer.*factory-sandbox start')
        self.named.return_value = {'omp': ['local/a', 'openai-codex/a']}
        self.refused('Change local/a in bin/factory-models.json')

    def test_claude_distinguishes_missing_or_refused_tokens_from_warnings_and_a_clean_start(self):
        self.assertEqual(commands.logins(Namespace(root=ROOT)), dict(models=MODELS, warnings=[]))
        for text, mode in REFUSED_TOKENS:
            with self.subTest(text=text, mode=mode):
                self.token().unlink()
                self.write('.config/software-factory/claude.token', text, mode)
                self.refused('no token.*factory-sandbox login')
        self.token().unlink()
        self.refused('no token')
        self.token()
        self.answers(is_error=True, api_error_status=401, result='bad')
        self.refused('refuses the token.*factory-sandbox login')

        self.answers(is_error=True, api_error_status=429, result='limit reached')
        self.token(days=340)
        limit, old = commands.logins(Namespace(root=ROOT))['warnings']
        self.assertIn('limit reached', limit)
        self.assertIn('340 days old', old)
        self.write('answer', '"')
        self.assertIn('no answer', commands.logins(Namespace(root=ROOT))['warnings'][0])

    def test_only_the_harnesses_of_the_map_are_asked(self):
        self.token().unlink()
        self.named.return_value = {'omp': MODELS['omp']}
        commands.logins(Namespace(root=ROOT))
        self.token()
        self.client('another')
        self.named.return_value = {'claude': MODELS['claude']}
        commands.logins(Namespace(root=ROOT))

    def test_outside_a_container_nothing_is_asked(self):
        with patch.object(runtime, 'IDENTITY', self.home / 'none'):
            self.refused('Outside a container')


if __name__ == '__main__':
    unittest.main()
