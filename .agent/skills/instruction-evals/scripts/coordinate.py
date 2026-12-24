#!/usr/bin/env python3
"""Let a coordinator's model write the assignments with a dispatch template, for run.py --notes to try on a worker.

    .agent/skills/instruction-evals/scripts/coordinate.py --template TEMPLATE --name new --model openai-codex/gpt-6.2-sol --out notes.jsonl

The model gets the standing rules and the facts as they reach a coordinator: in one dense block.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path
import statistics
import tempfile

from arms import approval
from cases import CLOSING, RECORDS, STANDING
from run import CASES, RUNNERS, harness

PROMPT = ('You are a ticket orchestrator. Write the body of one assignment for a {role} at the {gate} gate, from material.md, in the '
          'way template.md describes. Write only that body to body.md. Do not prepare, run or change anything else, and do not follow '
          'links. Reply only: done')


def material(case):
    unit = ''
    if case['steps']:
        step = case['steps'][0]
        unit = (f"\n\ndispatch prepare selected this unit: {step['id']} ({case['kind']}), writes {', '.join(step['writes'])}, "
                f"check: {step['check']}")
    facts = case['dense'].removeprefix(STANDING).removesuffix(CLOSING)
    paths = '\n'.join(f'- {path}' for path in [*RECORDS, *approval('', case['gate'])[0]])
    return f'# Rules of this delivery\n\n{STANDING}Tests run with python3 -m unittest; the records are version 1 each.\n\n# What the worktree holds\n\n{paths}\n\n# What this assignment must do\n\n{facts}{unit}\n'


def write_notes(job):
    name, template, model, turn = job
    case = CASES[name]
    with tempfile.TemporaryDirectory(prefix='instructions-') as temporary:
        directory = Path(temporary).resolve()
        (directory / 'template.md').write_text(template)
        (directory / 'material.md').write_text(material(case))
        usage = RUNNERS[harness(model)](directory, model, PROMPT.format(**case), 420)
        body = directory / 'body.md'
        return dict(case=name, turn=turn, model=model, usage=usage, notes=body.read_text() if body.exists() else None)


def longest(text):
    """Words in the longest paragraph, a list item counting as its own."""
    return max(len(line.split()) for line in text.splitlines() or [''])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--template', type=Path, required=True)
    parser.add_argument('--name', required=True, help='What run.py calls the arm that uses these notes')
    parser.add_argument('--model', required=True)
    parser.add_argument('--case', action='append', choices=CASES)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--jobs', type=int, default=6)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    template = args.template.read_text()
    jobs = [(case, template, args.model, turn) for turn in range(args.repeat) for case in args.case or CASES]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool, args.out.open('a') as out:
        rows = [dict(row, name=args.name) for row in pool.map(write_notes, jobs)]
        out.writelines(json.dumps(row) + '\n' for row in rows)
    written = [row['notes'] for row in rows if row['notes']]
    print(f"{args.name}: {len(written)}/{len(rows)} written, median {statistics.median(len(t.split()) for t in written):.0f} words, "
          f"longest line median {statistics.median(map(longest, written)):.0f} words")


if __name__ == '__main__':
    main()
