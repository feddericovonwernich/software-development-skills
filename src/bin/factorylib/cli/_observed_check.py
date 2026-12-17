"""A check counts only when the factory observed it run (ADR-023).

`dispatch prepare --check FILE` binds the check; `factory assignment run-check DISPATCH` runs it,
retains its output and writes a receipt beside the dispatch; publication asks the Assignment whether
the latest receipt is fresh proof (`check_receipt_proof`). This module observes and acts only.
"""

from contextlib import contextmanager
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import secrets
import tempfile

from .._layout import layout, validation_pass
from .._records import publish
from ..core import Failure, parse_input
from ..delivery.assignment import (
    check_binding, check_receipt_path, check_receipt_proof, check_receipt_sequences, check_receipt_text, digest_of,
    implementation, junit_summary, named_tests, read_check_receipt,
)
from ..runtime import git, run_bound

# A JUnit report larger than this is not read; the run then has no readable report.
_REPORT_LIMIT = 16 * 1024 * 1024


def bind(metadata, path):
    """Bind the check in the coordinator's JSON file to an implementation dispatch, and return its body section."""
    path = Path(path).absolute()
    if path.resolve() != path or not path.is_file():
        raise Failure('unsafe_path', 'The check must be a regular file, not a symlink')
    try:
        raw = parse_input(path.read_text(encoding='utf-8'))
    except (UnicodeError, ValueError) as exc:
        raise Failure('invalid_check', 'The check must be a JSON object') from exc
    approved = set(metadata.get('progress_baseline', {}).get('protected', {}))
    metadata['check'] = check = check_binding(raw, implementation=implementation(metadata), approved=approved)
    return ('\n\n## Observed check\n\n'
            'This dispatch binds a check. Run it with `factory_run_check`; only a run the factory observed proves '
            f"it. Report: JUnit at `{check['report']['path']}`. Do not run it in place of the factory or copy its "
            'output; publication attaches the observed run to your outcome.\n')


def _paths(tree, dispatch):
    from .round import layout_args
    return layout(*layout_args(dispatch['record'], dispatch['gate'], dispatch['round'], dispatch['scope']),
                  '--role', dispatch['role'], '--attempt', str(dispatch['attempt']), '--worktree', str(tree))


def _head(tree):
    head = git(tree, 'rev-parse', '--verify', 'HEAD', check=False)
    return head.stdout.strip() if head.returncode == 0 else None


def candidate(tree, dispatch):
    """The digest of the candidate's current bytes: HEAD and every product path that differs from it.

    Uncommitted and untracked product paths count; the bound report path does not.
    """
    from ._progress import _candidates, _file
    head = _head(tree)
    report = dispatch['check']['report']['path']
    names = sorted(_candidates(tree, head, dispatch['progress_baseline']['writes']) - {report})
    return digest_of({'head': head, 'paths': {name: _file(tree, name)[0] for name in names}})


def _tests(tree, dispatch):
    from ._progress import _file
    protected = dispatch['progress_baseline']['protected']
    return digest_of({name: _file(tree, name)[0] for name in named_tests(dispatch['check']['test'], protected)})


def _digest(root, ref):
    path = root / ref['path']
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        return None
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _copy(root, evidence, receipt):
    """The receipt's retained evidence copy, when it exists with the receipt's bytes."""
    ref = {'path': (Path(evidence) / receipt['sha256'] / Path(receipt['path']).name).relative_to(root).as_posix(),
           'sha256': receipt['sha256']}
    return ref if _digest(root, ref) == ref['sha256'] else None


def observation(tree, dispatch):
    """(latest check receipt, what is observed now) for check_receipt_proof."""
    from . import execution
    paths = _paths(tree, dispatch)
    root = Path(layout('open', dispatch['record'], '--worktree', str(tree))['delivery_root'])
    path = paths['dispatch']
    receipts = [read_check_receipt(path, sequence) for sequence in check_receipt_sequences(path)]
    latest = receipts[-1] if receipts else None
    info = execution.inspect(path)
    observed = {'dispatch_sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                'execution_id': info.get('execution_id'), 'generation': info.get('generation'),
                'candidate': candidate(tree, dispatch),
                'earlier_nonces': [item['fields']['nonce'] for item in receipts[:-1] if 'fields' in item],
                'outputs': {}, 'report_summary': None, 'copy': None}
    fields = (latest or {}).get('fields')
    if isinstance(fields, dict):
        report = fields.get('report') if isinstance(fields.get('report'), dict) else {}
        refs = [phase.get('output') for phase in fields.get('phases') or () if isinstance(phase, dict)]
        for ref in [*refs, report.get('retained')]:
            if isinstance(ref, dict) and isinstance(ref.get('path'), str):
                observed['outputs'][ref['path']] = _digest(root, ref)
        retained = report.get('retained')
        if isinstance(retained, dict) and observed['outputs'].get(retained.get('path')) == retained.get('sha256'):
            observed['report_summary'] = junit_summary((root / retained['path']).read_bytes())
        observed['copy'] = _copy(root, paths['evidence'], latest)
    return latest, observed


def _report(tree, check):
    """The bound report path in the worktree, cleared of any earlier report."""
    name = check['report']['path']
    target = tree / name
    if target.parent.resolve() != target.parent or target.is_symlink():
        raise Failure('unsafe_path', 'The report path must not pass through a symlink')
    if git(tree, '--literal-pathspecs', 'ls-files', '-z', '--', name).stdout:
        raise Failure('invalid_check', 'The report path is tracked product; bind a path the run may write')
    if target.exists():
        if not target.is_file():
            raise Failure('invalid_check', 'The report path is not a regular file')
        target.unlink()  # An earlier report is never this run's.
    return target


def _retain(tree, root, paths, source):
    from ._submission import _retain as retain
    ref = retain(tree, root, paths, source)
    return {'path': ref['path'], 'sha256': ref['sha256']}


def _phases(tree, root, paths, check, scratch):
    phases = []
    for name in ('setup', 'test'):
        argv = check[name]
        if argv is None:
            continue
        log = scratch / f'{name}.log'
        observed = run_bound(argv, tree, check['timeout_seconds'], log)
        phases.append({'name': name, 'argv': argv, 'exit_code': observed['exit_code'],
                       'timed_out': observed['timed_out'], 'output': _retain(tree, root, paths, log)})
        if observed['exit_code'] != 0:
            break  # A failed setup leaves nothing to test.
    return phases


def _collect(tree, root, paths, target, scratch):
    """The retained report and its summary, moving it out of the worktree."""
    if target.is_symlink() or not target.is_file():
        return {'retained': None, 'summary': None}
    with target.open('rb') as stream:
        raw = stream.read(_REPORT_LIMIT + 1)
    target.unlink()
    if len(raw) > _REPORT_LIMIT:
        return {'retained': None, 'summary': None}
    copy = scratch / target.name
    copy.write_bytes(raw)
    return {'retained': _retain(tree, root, paths, copy), 'summary': junit_summary(raw)}


@contextmanager
def _serialized(dispatch):
    """Hold this dispatch's run lock: one observed run of a dispatch at a time.

    The runs share the bound report path, so one run's cleanup would remove another's report. The lock is its
    own file beside the dispatch, not the execution fence, and is always taken before the fence.
    """
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        descriptor = os.open(f'{dispatch}.check.lock', flags, 0o644)
    except OSError as exc:
        if exc.errno != errno.ELOOP:
            raise
        raise Failure('unsafe_path', 'The check run lock must not be a symlink') from exc
    with os.fdopen(descriptor, 'rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # Released when the descriptor closes.
        with validation_pass():
            yield


def run_check(args):
    """Run the bound check once, retain its output, and record the receipt."""
    from . import execution
    from ._submission import registered
    dispatch, paths, root = registered(args)
    check = dispatch.get('check')
    if not check:
        raise Failure('no_check', 'This dispatch binds no check')
    tree = Path(args.root)
    path = paths['dispatch']
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    with _serialized(path):  # Through execution, retention, report removal and publication.
        target = _report(tree, check)
        tests = _tests(tree, dispatch)
        before = candidate(tree, dispatch)
        with tempfile.TemporaryDirectory(prefix='factory-check-') as scratch:
            scratch = Path(scratch)
            phases = _phases(tree, root, paths, check, scratch)
            report = {'format': check['report']['format'], 'path': check['report']['path'],
                      **_collect(tree, root, paths, target, scratch)}
            after = candidate(tree, dispatch)
            with execution.fenced(path):
                info = execution.inspect(path)
                while True:
                    sequence = max(check_receipt_sequences(path), default=0) + 1
                    receipt = check_receipt_path(path, sequence)
                    text = check_receipt_text({
                        'dispatch_sha256': digest, 'execution_id': info.get('execution_id'),
                        'generation': info.get('generation'), 'sequence': sequence, 'nonce': secrets.token_hex(16),
                        'check': check, 'candidate_before': before, 'candidate_after': after, 'tests_sha256': tests,
                        'phases': phases, 'report': report})
                    try:
                        publish(receipt, text)
                        break
                    except FileExistsError:
                        continue  # Another run took this number.
                copy = scratch / receipt.name
                copy.write_text(text, encoding='utf-8')
                _retain(tree, root, paths, copy)
        decision = check_receipt_proof(dispatch, *observation(tree, dispatch))
        return {'receipt': str(receipt), 'sequence': sequence, 'sha256': hashlib.sha256(text.encode()).hexdigest(),
                'passed': decision['fresh'], 'cause': decision['cause'], 'action': decision['action'],
                'reason': decision['reason'], 'summary': report['summary'],
                'phases': [{key: phase[key] for key in ('name', 'exit_code', 'timed_out', 'output')}
                           for phase in phases],
                'evidence': decision['evidence']}


def register(actions):
    action = actions.add_parser('run-check', help='Run the check this dispatch binds, as the factory observes it')
    action.add_argument('dispatch', type=Path)
    action.set_defaults(handler=run_check)
