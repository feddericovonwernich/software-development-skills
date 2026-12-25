#!/usr/bin/env python3
"""Compare ways of instructing a worker on small scripted jobs.

    .agent/skills/instruction-evals/scripts/run.py --model openai-codex/gpt-6.1-terra --repeat 3 --out results.jsonl
    .agent/skills/instruction-evals/scripts/run.py --report results.jsonl

Runs real models through the installed omp or claude, so it costs money and is not part of the tests. Every job runs in its own
temporary repository. The worker has a shell there and is not otherwise confined.
"""
import argparse
import collections
import concurrent.futures
import itertools
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from arms import ARMS, approval, assignment  # noqa: E402
from cases import BASE, CASES as TUNED, EARLIER  # noqa: E402
from holdout import HOLDOUT  # noqa: E402

CASES = {**TUNED, **HOLDOUT}

STUB = '''#!/usr/bin/env python3
import argparse, json, pathlib, sys
root = pathlib.Path(__file__).resolve().parent
if sys.argv[1:2] == ['context']:
    print((root / '.factory/context').read_text()); sys.exit()
p = argparse.ArgumentParser(); p.add_argument('command', choices=['submit'])
p.add_argument('--status', required=True, choices=['COMPLETE', 'PARTIAL', 'IMPEDIMENT', 'NO_PROGRESS'])
p.add_argument('--body', required=True); p.add_argument('--evidence', action='append', default=[])
a = p.parse_args()
read = lambda f: pathlib.Path(f).read_text(errors='replace')
if a.status == 'COMPLETE' and not a.evidence: sys.exit('Completion requires evidence')
(root / '.factory/outcome.json').write_text(json.dumps(dict(status=a.status, body=read(a.body), evidence=[read(f) for f in a.evidence])))
print('Submitted', a.status)
'''


class Run:
    """What one worker left behind."""

    def __init__(self, directory):
        self.directory = directory
        path = directory / '.factory/outcome.json'
        outcome = json.loads(path.read_text()) if path.exists() else {}
        self.status, self.body = outcome.get('status'), outcome.get('body', '')
        self.evidence = outcome.get('evidence', [])

    def changed(self, *under, except_=()):
        out = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=all'], cwd=self.directory, capture_output=True,
                             text=True, check=True).stdout
        # Git does not know the earlier units, which are not committed: compare them with what the worker was given.
        paths = {line[3:] for line in out.splitlines()} - EARLIER.keys()
        paths |= {p for p, text in EARLIER.items() if not (self.directory / p).is_file() or (self.directory / p).read_text() != text}
        return [p for p in sorted(paths) if p not in except_ and (not under or any(p == u or p.startswith(u + '/') for u in under))]


def put(directory, files):
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def git(directory, *command):
    return subprocess.run(['git', *command], cwd=directory, check=True, capture_output=True, text=True).stdout.strip()


def build(directory, case):
    """The repository before the assignment, whose earlier units are not committed yet. Returns its HEAD."""
    files = {**BASE, **case['files'], 'factory': STUB, '.gitignore': '.factory/\n.scratch/\n.sdlc/\n.software-factory/\n__pycache__/\n'}
    put(directory, {name: text for name, text in files.items() if name not in EARLIER})
    (directory / 'factory').chmod(0o755)
    git(directory, 'init', '-q')
    git(directory, 'add', '-A')
    git(directory, '-c', 'user.name=eval', '-c', 'user.email=eval@localhost', 'commit', '-qm', 'base')
    put(directory, {**EARLIER, **approval(directory, case['gate'])[0], '.scratch/.keep': ''})
    return git(directory, 'rev-parse', 'HEAD')


def omp(directory, model, prompt, limit):
    done = subprocess.run(['omp', '-p', '--mode=json', '--no-session', '--no-skills', '--no-extensions', '--no-rules', '--no-context-files',
                           '--no-lsp', '--no-title', '--tools=read,bash,edit,write,grep', f'--model={model}', prompt], cwd=directory,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=limit)
    usage, costs, calls = collections.Counter(), [], 0
    for line in done.stdout.splitlines():
        event = json.loads(line) if line.startswith('{') else {}
        if event.get('type') == 'tool_execution_start':
            calls += 1
        if event.get('type') == 'turn_end':
            spent = event['message'].get('usage') or {}
            costs.append((spent.get('cost') or {}).get('total'))
            usage.update(input=spent.get('input', 0) + spent.get('cacheRead', 0) + spent.get('cacheWrite', 0),
                         output=spent.get('output', 0), turns=1)
    return dict(usage, calls=calls, usd=None if None in costs else sum(costs)) if usage['input'] else None


def claude(directory, model, prompt, limit):
    done = subprocess.run(['claude', '-p', '--output-format=json', '--no-session-persistence', '--setting-sources=', '--strict-mcp-config',
                           '--disable-slash-commands', '--tools=Read,Bash,Edit,Write,Grep', '--allowedTools=Read,Bash,Edit,Write,Grep',
                           f'--model={model}', prompt], cwd=directory, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=limit)
    answer = json.loads(done.stdout)
    spent = answer['usage']
    return dict(input=spent['input_tokens'] + spent['cache_read_input_tokens'] + spent['cache_creation_input_tokens'],
                output=spent['output_tokens'], usd=answer['total_cost_usd'], turns=answer['num_turns'])


RUNNERS = {'omp': omp, 'claude': claude}


def harness(model):
    return 'claude' if model.startswith('claude') else 'omp'


def play(job):
    name, arm, model, turn, limit, notes = job
    case = CASES[name]
    with tempfile.TemporaryDirectory(prefix='instructions-') as temporary:
        directory = Path(temporary).resolve()
        prompt, dispatch, context = assignment(arm, case, name, directory, build(directory, case), notes)
        put(directory, {'.factory/dispatch.md': dispatch, '.factory/context': context})
        start, error = time.time(), None
        try:
            usage = RUNNERS[harness(model)](directory, model, prompt, limit)
        except (subprocess.TimeoutExpired, ValueError, KeyError) as exc:
            usage, error = None, type(exc).__name__
        run, seconds = Run(directory), round(time.time() - start, 1)
        given = approval(directory, case['gate'])[0]
        return dict(case=name, arm=f"{arm}:{notes['name']}" if notes else arm, model=model, turn=turn, status=run.status, error=error,
                    seconds=seconds, usage=usage, checks={k: bool(v) for k, v in case['score'](run).items()}, changed=run.changed(),
                    records=sum(p.is_file() and str(p.relative_to(directory)) not in given for p in directory.glob('.sdlc/**/*')),
                    body=run.body[:1500])


def passed(rows):
    return f"{sum(all(r['checks'].values()) for r in rows)}/{len(rows)}"


def summary(arm, rows):
    """One arm on one set of cases. Each average covers only the runs that measured it."""
    def known(key):
        return [r['usage'][key] for r in rows if r['usage'] and r['usage'].get(key) is not None]

    def mean(key, digits=0):
        return f'{sum(known(key)) / len(known(key)):.{digits}f}' if known(key) else 'n/a'
    return (f"  {arm:20}{passed(rows):>8}{mean('input'):>9}{mean('output'):>8}{mean('turns', 1):>7}{mean('usd', 4):>9}"
            f"{sum(r['seconds'] for r in rows) / len(rows):>9.0f}{sum(bool(r['records']) for r in rows):>15}{len(rows) - len(known('usd')):>14}")


def report(rows):
    arms = list(dict.fromkeys([*ARMS, *(r['arm'] for r in rows)]))
    for model, (group, cases) in itertools.product(sorted({r['model'] for r in rows}), (('tuned', TUNED), ('holdout', HOLDOUT))):
        cells = {(arm, case): [r for r in rows if (r['model'], r['arm'], r['case']) == (model, arm, case)] for arm in arms for case in cases}
        shown = [arm for arm in arms if any(cells[arm, case] for case in cases)]
        if not shown:
            continue
        print(f'\n{model}, {group} cases\n  {"arm":20}{"passed":>8}{"input":>9}{"output":>8}{"turns":>7}{"usd":>9}{"seconds":>9}'
              f'{"wrote records":>15}{"cost unknown":>14}')
        for arm in shown:
            print(summary(arm, [r for case in cases for r in cells[arm, case]]))
        for case in cases:
            line = []
            for arm in [arm for arm in shown if cells[arm, case]]:
                failed = collections.Counter(k for r in cells[arm, case] for k, v in r['checks'].items() if not v)
                line.append(f'{arm} {passed(cells[arm, case])}' +
                            (f" ({', '.join(f'{k} {n}' for k, n in failed.most_common(3))})" if failed else ''))
            if line:
                print(f'  {case:10}' + ' | '.join(line))


def notes(paths, cases, parser):
    """The assignments coordinate.py wrote, one per template, case and turn, or no comparison."""
    files = {str(path): [json.loads(line) for line in path.read_text().splitlines()] for path in paths}
    rows = [n for found in files.values() for n in found]
    cells = collections.Counter((n['name'], n['case'], n['turn']) for n in rows if n['notes'])
    names, turns = sorted({n['name'] for n in rows}), sorted({n['turn'] for n in rows})
    wanted = itertools.product(names, cases or sorted({n['case'] for n in rows}), turns)
    wrong = [path for path, found in files.items() if not found] + [cell for cell in wanted if cells[cell] != 1]
    if wrong:
        parser.error(f'the arms are not comparable, each of these must hold one assignment: {wrong}')
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--model', action='append')
    parser.add_argument('--arm', action='append', choices=ARMS)
    parser.add_argument('--notes', type=Path, nargs='+', help='Assignments that coordinate.py wrote, instead of the ones in the cases')
    parser.add_argument('--case', action='append', choices=CASES)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--jobs', type=int, default=6)
    parser.add_argument('--timeout', type=int, default=420)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--report', type=Path, nargs='+')
    args = parser.parse_args()
    if args.report:
        return report([json.loads(line) for path in args.report for line in path.read_text().splitlines()])
    if not args.model or not args.out:
        parser.error('--model and --out are required')
    written = notes(args.notes or (), args.case, parser)
    jobs = [(case, arm, model, turn, args.timeout, notes) for turn in range(args.repeat) for case in args.case or CASES
            for model in args.model for arm in args.arm or ARMS
            for notes in ([n for n in written if n['case'] == case and n['notes']] if args.notes else [None])]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool, args.out.open('a') as out:
        for row in pool.map(play, jobs):
            out.write(json.dumps(row) + '\n')
            out.flush()
    return report([json.loads(line) for line in args.out.read_text().splitlines()])


if __name__ == '__main__':
    main()
