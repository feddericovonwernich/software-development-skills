"""The repository's Markdown links: files and fragments resolve, and code is only an example."""
from pathlib import Path
import unittest

from guards.rules.code import repository
from guards.tests.repository_fixture import breaches, repository_copy


class MarkdownLinkRulesTest(unittest.TestCase):
    def setUp(self):
        repository_copy(self)

    def breaches(self, rule):
        return breaches(self, rule)

    def test_relative_links_resolve(self):
        (self.root / 'AGENTS.md').write_text('See [guide](resources/docs/factory-closure.md#checks), [web](https://x.dev)'
                                             ' and [anchor](#top).\nThen [old](skills/factory-maintenance/a/SKILL.md).\n')
        (self.root / '.agent/skills/a').mkdir()
        (self.root / '.agent/skills/a/SKILL.md').write_text('[up](../../../resources/skills/software-development)'
                                                            ' [gone](../../software-development/x.md)\n')
        (self.root / '.sdlc').mkdir()
        (self.root / '.sdlc/evidence.md').write_text('[local](missing.md)\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.relative_links_resolve(self.context)]
        self.assertEqual(found, [('.agent/skills/a/SKILL.md', 1), ('AGENTS.md', 2)])

    def test_link_anchors_resolve(self):
        (self.root / 'resources/docs/factory-records.md').write_text(
            '---\nname: records\n---\n# Factory records\n\n## Owner decisions, through the `ask`\n\n'
            '```sh\n# Not a heading\n```\n\n~~~\n# Ghost\n~~~\n\n````md\n```\n# Inner\n```\n````\n\n'
            '## CLI\n## CLI\n## [Run](guide.md) ##\n## _Lanes_ and snake_case\n\nSetext title\n---\n')
        (self.root / 'AGENTS.md').write_text(
            'See [ask](resources/docs/factory-records.md#owner-decisions-through-the-ask), [again](resources/docs/'
            'factory-records.md#cli-1), [run](resources/docs/factory-records.md#run "Run it"), [lanes](resources/docs/'
            'factory-records.md#lanes-and-snake_case), [setext](resources/docs/factory-records.md#setext-title) and'
            ' [here](#map).\n'
            '[fenced](resources/docs/factory-records.md#not-a-heading) [ghost](resources/docs/factory-records.md#ghost)'
            ' [inner](resources/docs/factory-records.md#inner) [titled](resources/docs/factory-records.md#gone "Gone")'
            ' [web](https://x.dev/a.md#b) [folder](resources/docs#x)\n'
            'An example: `[old](#removed)`.\n```md\n[old](#removed)\n```\n## Map\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.link_anchors_resolve(self.context)]
        self.assertEqual(found, [('AGENTS.md', 2)] * 4)

    def test_links_in_code_are_examples(self):
        (self.root / 'AGENTS.md').write_text('Write `[x](gone.md)`.\n~~~\n[y](gone.md)\n~~~\n[z](gone.md "t")\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.relative_links_resolve(self.context)]
        self.assertEqual(found, [('AGENTS.md', 5)])

    def test_markdown_blocks_and_literal_code(self):
        (self.root / 'resources/docs/worker.md').write_text(
            '# Qué documentar en `docs/<project>/`\n\n## `__init__` and __bold__\n\nA paragraph\n```\ncode\n```\n---\n\n'
            'Real setext\n===\n\n## [`Run`](guide.md) it\n')
        (self.root / 'AGENTS.md').write_text(
            'Text\n\n    [indented](#gone)\n\n- item\n\n    [listed](#gone)\n\nA span `that crosses\n[a line](#gone)` ends.\n\n'
            '[code](resources/docs/worker.md#qué-documentar-en-docsproject) [init](resources/docs/worker.md#__init__-and-bold)'
            ' [real](resources/docs/worker.md#real-setext)\n'
            '[stripped](resources/docs/worker.md#qué-documentar-en-docs) [phantom](resources/docs/worker.md#a-paragraph)\n\n'
            '[linked](resources/docs/worker.md#run-it) [leaked](resources/docs/worker.md#runguidemd-it)\n\n'
            '- one `open\n- [items](#gone) apart\n- two` close\n\n'
            '## A `heading\n[after](#gone) it`\n\n> A quote `with\n> [example](#gone)` inside\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.link_anchors_resolve(self.context)]
        self.assertEqual(found, [('AGENTS.md', 7), ('AGENTS.md', 13), ('AGENTS.md', 13), ('AGENTS.md', 15), ('AGENTS.md', 18), ('AGENTS.md', 22)])

    def test_vault_labels_start_paragraphs(self):
        templates = self.root / 'resources/obsidian-vault/tickets-system/templates'
        templates.mkdir(parents=True)
        (templates / 'ticket-template.md').write_text(
            '---\ntags:\n- ticket\nepic:\n---\n\nConstraints/Assumptions:\n- ...\nScope and ownership:\n- Role: Delivery\n\n'
            'Kept:\n- ...\n\nAfter a blank line:\nA paragraph\nStill a label:\n1. step\nOrdered too:\n'
            '- item\n  Indented, inside the item:\n\n```md\n- fenced\nNot read:\n```\n- item\nNot a label, it goes on\n\n'
            '- - -\nAfter a break:\n* * *\nAfter a star break:\n- item\n## Heading\nAfter a heading:\n\n'
            '- item\n  continued\nStill in the item:\n\n- ## Implementation\nAfter a heading item:\n'
            '- - nested item\nAfter a nested item:\n')
        (self.root / 'AGENTS.md').write_text('- item\nNot vault:\n')
        found = [(Path(path).relative_to(self.root).as_posix(), line)
                 for path, line, _ in repository.vault_labels_start_paragraphs(self.context)]
        self.assertEqual(found, [('resources/obsidian-vault/tickets-system/templates/ticket-template.md', line)
                                 for line in (9, 19, 40, 45)])
