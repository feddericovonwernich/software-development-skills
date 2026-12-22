"""The documented-commands-take-real-options rule, on a copy of src/bin/factorylib and one shipped guide."""
from pathlib import Path
import shutil
import tempfile
import unittest

from guards import rules
from guards.rules.code import documented_commands

SOURCE = rules.ROOT / 'src/bin/factorylib'


class DocumentedCommandsRuleTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(SOURCE, self.root / 'src/bin/factorylib', ignore=shutil.ignore_patterns('__pycache__'))
        # The CLI's modules load the run-layout program beside factorylib when imported.
        shutil.copy2(rules.ROOT / 'src/bin/factory-run-layout', self.root / 'src/bin/factory-run-layout')
        self.guide = self.root / 'resources/docs/guide.md'
        self.guide.parent.mkdir(parents=True)

    def breaches(self, text):
        self.guide.write_text(text)
        return [(Path(path).relative_to(self.root).as_posix(), line, message.split(':')[0])
                for path, line, message in documented_commands.documented_commands_take_real_options(
                    rules.Context(root=self.root))]

    def test_a_guide_showing_an_option_the_command_dropped_is_refused(self):
        # Two guides kept `dispatch prepare --writer` after ADR-044 removed it.
        text = ('Prepare it:\n\n```bash\n"$F" --root "$ROOT" round create RECORD GATE 1 --mode full\n'
                '"$F" --root "$ROOT" dispatch prepare ROUND author --assignment KEY --attempt 1 '
                '--writer WRITER --body BODY\n```\n\nThen `assignment prepare-ticket TICKET --orchestrator NAME`.\n')
        self.assertEqual(self.breaches(text),
                         [('resources/docs/guide.md', 5, '`factory dispatch prepare` takes no --writer'),
                          ('resources/docs/guide.md', 8, '`factory assignment prepare-ticket` takes no --orchestrator')])
        # The guides' own layout: a command continued over lines with a backslash.
        text = ('```sh\n"$F" --root "$PWD" dispatch prepare ROUND_FILE author \\\n'
                '  --prerequisite compile --assignment author-1 --attempt 1 \\\n'
                '  --writer invented --body dispatch.md\n```\n')
        self.assertEqual(self.breaches(text), [('resources/docs/guide.md', 4, '`factory dispatch prepare` takes no --writer')])
        # An angle-bracket placeholder is a word, not a redirection that would end the command.
        text = ('`factory dispatch prepare <ROUND> author --writer W --body B`\n\n'
                '```sh\nfactory --root <WORKTREE> dispatch prepare <ROUND_FILE> author --writer W\n```\n')
        self.assertEqual(self.breaches(text), [('resources/docs/guide.md', 1, '`factory dispatch prepare` takes no --writer'),
                                               ('resources/docs/guide.md', 4, '`factory dispatch prepare` takes no --writer')])

    def test_real_options_alternatives_and_other_programs_are_accepted(self):
        text = ('`layout paths RECORD GATE ROUND [--scope plan|slice-NN] --role ROLE --attempt N [--worktree W]`, '
                '`factory runtime coordinator | jq --raw-output .data.name`, `herdr pane run --no-focus`, '
                '`--writer` alone, with no command, in prose, and a quoted value: '
                "`factory run route RECORD --mode full --reason 'Remove --writer from examples'`.\n"
                '```sh\nfactory run route RECORD \\\n  --reason="drop --writer" --mode full\n'
                'factory dispatch inspect "$DISPATCH"|jq --raw-output .data.name\n'
                'factory dispatch inspect "$DISPATCH">"$OUT" 2>&1 && jq --raw-output . "$OUT"\n```\n')
        self.assertEqual(self.breaches(text), [])


if __name__ == '__main__':
    unittest.main()
