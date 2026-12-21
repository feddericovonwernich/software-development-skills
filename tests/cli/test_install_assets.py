#!/usr/bin/env python3
"""Installed assets and the vault: copies, updates and reinstalls that keep local changes."""
import os
from pathlib import Path
import shutil
import unittest

from support.install import REPO, InstallFixture, POLICY, REMOVED_SKILL, SKILL


class InstallAssetTest(InstallFixture):
    def test_install_copies_required_assets_and_rerun_preserves_changes(self):
        self.install()
        modules = (Path('bin/factorylib') / path.relative_to(self.src('bin/factorylib'))
                   for path in self.src('bin/factorylib').rglob('*.py'))
        for path in (Path('bin/start-software-factory'), Path('bin/factory'),
                     Path('bin/factory-run-layout'), *modules,
                     *(Path('docs') / guide.relative_to(self.src('docs')) for guide in self.src('docs').rglob('*.md')),
                     Path('deploy/langfuse/compose.yml'), Path('deploy/omp/telemetry.yml'), Path('deploy/omp/fresh.yml'),
                     Path('extensions/factory-trace/index.ts'), SKILL):
            with self.subTest(path=path):
                self.assertEqual((self.factory / path).read_bytes(),
                                 (self.src(path)).read_bytes())
        for path in (POLICY, Path('obsidian-vault/docs/PROJECT-DOCS-GUIDE.md'),
                     Path('obsidian-vault/tickets-system/templates/ticket-template.md')):
            with self.subTest(path=path):
                self.assertEqual((self.target / path).read_bytes(),
                                 (self.src(path)).read_bytes())
        self.assertTrue((self.factory / '.install-manifest.json').is_file())
        self.assertTrue(os.access(self.factory / 'bin/install-software-factory', os.X_OK))
        owned = self.factory / SKILL
        owned.write_text('local changes\n')
        note = self.target / 'obsidian-vault/my project note.md'
        note.write_text('user data\n')
        before = self.files()
        self.command(self.installer, 'install', self.target)
        self.assertEqual(self.files(), before)

    def test_update_adds_changes_and_removes_assets_without_touching_notes(self):
        self.install()
        note = self.target / 'obsidian-vault/my project note.md'
        note.write_text('user data\n')
        (self.src(SKILL)).write_text('updated skill\n')
        (self.src(REMOVED_SKILL)).unlink()
        new = SKILL.parent / 'new-reference.txt'
        (self.src(new)).write_text('new reference\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.factory / SKILL).read_text(), 'updated skill\n')
        self.assertFalse((self.factory / REMOVED_SKILL).exists())
        self.assertEqual((self.factory / new).read_text(), 'new reference\n')
        self.assertEqual(note.read_text(), 'user data\n')

    def test_update_refuses_modified_or_deleted_owned_files_atomically(self):
        for modification in ('modified', 'deleted'):
            with self.subTest(modification=modification):
                # Each case starts from a fresh installation and source snapshot.
                if self.factory.exists():
                    shutil.rmtree(self.target)
                    self.target.mkdir()
                (self.src(SKILL)).write_text('original skill\n')
                self.install()
                owned = self.factory / SKILL
                if modification == 'modified':
                    owned.write_text('local edit\n')
                else:
                    owned.unlink()
                (self.src(SKILL)).write_text('upstream edit\n')
                new = SKILL.parent / 'new-reference.txt'
                (self.src(new)).write_text('new reference\n')
                before = self.files()
                result = self.update()
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.files(), before)
                (self.src(new)).unlink()

    def test_update_refusal_names_every_modified_asset(self):
        # #183: a project formatter rewrote every vault file the factory manages, and each run named only one.
        self.install()
        changed = (Path('obsidian-vault/docs/PROJECT-DOCS-GUIDE.md'),
                   Path('obsidian-vault/tickets-system/templates/ticket-template.md'))
        for path in changed:
            (self.target / path).write_text((self.target / path).read_text() + '\n')
        (self.src(SKILL)).write_text('upstream edit\n')
        before = self.files()
        result = self.update()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for path in changed:
            self.assertIn(path.as_posix(), result.stderr)
        self.assertIn('restore each file as the installed release wrote it', result.stderr)
        self.assertRegex(result.stderr, r'https://github\.com/[\w.-]+/[\w.-]+/blob/main/handbook/install-and-update\.md'
                                        r'#formatters-and-linters')
        self.assertIn('\n## Formatters and linters\n', (REPO / 'handbook/install-and-update.md').read_text())
        self.assertEqual(self.files(), before)

    def test_update_refuses_collision_with_unowned_file_atomically(self):
        self.install()
        new = SKILL.parent / 'new-reference.txt'
        (self.factory / new).write_text('local data\n')
        (self.src(new)).write_text('upstream data\n')
        (self.src(SKILL)).write_text('upstream change\n')
        before = self.files()
        result = self.update()
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_install_preserves_existing_vault_and_updates_other_assets(self):
        existing = self.target / POLICY
        existing.parent.mkdir(parents=True)
        existing.write_text('project policy\n')
        note = self.target / 'obsidian-vault/my project note.md'
        note.write_text('user data\n')
        self.install()
        self.assertEqual(existing.read_text(), 'project policy\n')
        self.assertTrue((self.target / 'obsidian-vault/tickets-system/templates/ticket-template.md').is_file())
        existing.write_text('edited project policy\n')
        (self.src(POLICY)).write_text('new upstream policy\n')
        (self.src(SKILL)).write_text('updated skill\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(existing.read_text(), 'edited project policy\n')
        self.assertEqual(note.read_text(), 'user data\n')
        self.assertEqual((self.factory / SKILL).read_text(), 'updated skill\n')

    def test_install_preserves_symlinked_existing_vault(self):
        vault = self.root / 'external vault'
        vault.mkdir()
        (vault / 'note.md').write_text('user data\n')
        (self.target / 'obsidian-vault').symlink_to(vault, target_is_directory=True)
        self.install()
        self.assertEqual((vault / 'note.md').read_text(), 'user data\n')
        self.assertEqual(sorted(p.name for p in vault.iterdir()), ['note.md'])
        self.assertTrue((self.factory / SKILL).is_file())

    def test_update_preserves_new_conflicting_vault_template(self):
        self.install()
        template = Path('obsidian-vault/tickets-system/templates/project-specific.md')
        (self.target / template).write_text('project template\n')
        (self.src(template)).write_text('upstream template\n')
        (self.src(SKILL)).write_text('updated skill\n')
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.target / template).read_text(), 'project template\n')
        self.assertEqual((self.factory / SKILL).read_text(), 'updated skill\n')

    def test_install_preserves_unmanaged_factory_directory(self):
        self.factory.mkdir()
        local = self.factory / 'local-note'
        local.write_text('user data\n')
        result = self.command(self.installer, 'install', self.target)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(local.read_text(), 'user data\n')

    def test_reinstall_existing_factory_is_safe_noop(self):
        self.install()
        before = self.files()
        result = self.command(self.installer, 'install', self.target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_reinstall_preserves_modified_managed_vault(self):
        self.install()
        existing = self.target / POLICY
        existing.write_text('edited project policy\n')
        result = self.command(self.installer, 'install', self.target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Preserving existing vault changes', result.stderr)
        self.assertIn('restore each file', result.stderr)
        self.assertEqual(existing.read_text(), 'edited project policy\n')


if __name__ == '__main__':
    unittest.main()
