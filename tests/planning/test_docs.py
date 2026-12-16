"""docs validate checks architecture documents and their links."""
import json
import re

from support import ROOT
from support.cli import project
from support.inspection import InspectionFixture


class DocsValidationTest(InspectionFixture):
    def test_architecture_templates_validate_service_references_and_headings(self):
        templates = ROOT / 'resources/skills/software-development/project-architecture-design/references/templates'
        docs = self.root / 'obsidian-vault/docs/demo'
        docs.mkdir(parents=True)
        service = self.base / 'service'
        service.mkdir()
        (service / 'api.py').write_text('def serve(): return 42')
        args = ('docs', 'validate', 'demo', '--implementation-root', f'api={service}')
        for name, heading in [('adr', 'Decision'), ('interface-contract', 'Provider'), ('flow-doc', 'Trigger'),
                              ('module-readme', 'Interfaces'), ('project-architecture-overview', 'System Context')]:
            path = docs / (name + '.md')
            text = (templates / (name + '.template.md')).read_text()
            text = re.sub(r'\[\[docs/<project>/[^\]]+\]\]', '[[docs/demo/adr]]', text)
            text = re.sub(r'<path/to/[^>]+>', 'api:api.py', text)
            path.write_text(text.replace('## ' + heading + '\n', ''))
            self.assertIn('Missing ' + heading, json.dumps(self.inspect(*args, status=1)))
            path.write_text(text)
        self.inspect(*args)
        self.inspect('docs', 'validate', 'demo', status=1)
        (service / 'api.py').unlink()
        self.inspect(*args, status=1)

    def test_docs_missing_then_broken_and_repaired_wikilink(self):
        project(self.root)
        args = ('docs', 'validate', 'demo')
        self.inspect(*args, status=1)
        docs = self.root / 'obsidian-vault/docs/demo'
        docs.mkdir(parents=True)
        (docs / 'README.md').write_text('# Demo\n\n[[docs/demo/storage]]\n')
        broken = self.inspect(*args, status=1)
        self.assertIn('storage', json.dumps(broken['violations']))
        (docs / 'storage.md').write_text('# Storage\n\nDemo stores orders in SQLite.\n')
        self.assertTrue(self.inspect(*args)['judgment_required'])
