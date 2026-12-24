"""Read-only Git workspace and delivery checks."""

import os
from pathlib import Path

from . import _outgoing, _permissions
from .._layout import layout
from ..core import Failure, result
from ..delivery.assignment import (
    checkpoint_violations, delivery_violations, in_scope, is_run_evidence, planning_violations, preflight_judgment,
    preflight_violations, scope_paths,
)
from ..runtime import git, paths, pull_request, revision


def inspect(args):
    root = args.root
    top = git(root, 'rev-parse', '--show-toplevel').stdout.strip()
    head = revision(root, 'HEAD')
    branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False).stdout.strip() or None
    staged = paths(git(root, 'diff', '--cached', '--name-only', '-z', '--no-renames').stdout)
    unstaged = paths(git(root, 'diff', '--name-only', '-z', '--no-renames').stdout)
    untracked = paths(git(root, 'ls-files', '--others', '--exclude-standard', '-z').stdout)
    worktrees = git(root, 'worktree', 'list', '--porcelain').stdout
    upstream = git(root, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}', check=False)
    return {'root': top, 'head': head, 'branch': branch, 'upstream': upstream.stdout.strip() or None,
            'staged': staged, 'unstaged': unstaged, 'untracked': untracked, 'worktrees': worktrees}


def preflight(args):
    data = inspect(args)
    data['ticket'] = args.ticket
    if args.base:
        data['base'] = revision(args.root, args.base)
        ancestor = git(args.root, 'merge-base', '--is-ancestor', data['base'], data['head'], check=False)
        if ancestor.returncode not in (0, 1):
            raise Failure('git_error', ancestor.stderr.strip() or 'Unable to compare base')
        data['base_is_ancestor'] = ancestor.returncode == 0
    scope = scope_paths(args.scope)
    changed = set(data['staged'] + data['unstaged'] + data['untracked'])
    data['outside_scope'] = sorted(p for p in changed if scope and not in_scope(p, scope))
    problems = preflight_violations(data['branch'], args.base, data.get('base_is_ancestor'), data['outside_scope'])
    judgment = preflight_judgment(args.base, scope)
    return result(data, judgment_required=judgment, violations=problems)


def planning_check(args):
    root = args.root
    base, approved = revision(root, args.base), revision(root, args.approved)
    artifacts = scope_paths(args.artifact)
    differences = paths(git(root, '--literal-pathspecs', 'diff', '--name-only', '-z', '--no-renames',
                            approved, base, '--', *artifacts).stdout)
    missing = []
    for path in artifacts:
        for commit in (approved, base):
            if git(root, 'cat-file', '-e', f'{commit}:{path}', check=False).returncode:
                missing.append({'revision': commit, 'path': path})
    merged = pull_request(root, args.pr, 'state,mergedAt,baseRefName,headRefName,url') if args.pr else None
    problems, judgment = planning_violations(bool(differences or missing), merged, args.pr_evidence)
    return result({'ticket': args.ticket, 'base': base, 'approved': approved, 'artifacts': artifacts,
                   'differences': differences, 'missing': missing, 'pr': merged,
                   'pr_evidence': args.pr_evidence}, judgment_required=judgment, violations=problems)


def _delivery_record(path=None):
    path = path or os.environ.get('SOFTWARE_FACTORY_DELIVERY_RECORD')
    return layout('open', str(Path(path).absolute())) if path else None


def _commit_permission(record):
    """The owner's standing answer for the delivery this lane belongs to, or None outside one."""
    opened = _delivery_record(record)
    return _permissions.pinned(opened, 'commit') if opened else None


def checkpoint_check(args):
    staged = paths(git(args.root, 'diff', '--cached', '--name-only', '-z', '--no-renames').stdout)
    untracked = paths(git(args.root, 'ls-files', '--others', '--exclude-standard', '-z').stdout)
    scope = scope_paths(args.scope)
    outside = [p for p in staged if scope and not in_scope(p, scope)]
    evidence = [p for p in staged if is_run_evidence(p)]
    permission = _commit_permission(args.record)
    problems, judgment = checkpoint_violations(outside, evidence, args.red, args.all_commits_green, scope, permission)
    return result({'permission': permission, 'milestone': args.milestone, 'staged': staged, 'untracked': untracked,
                   'empty': not staged, 'outside_scope': outside, 'run_evidence': evidence,
                   'red': args.red, 'all_commits_green': args.all_commits_green},
                  judgment_required=judgment, violations=problems)


def delivery_check(args):
    data = inspect(args)
    base = revision(args.root, args.base)
    scope = scope_paths(args.scope)
    changed = paths(git(args.root, 'diff', '--name-only', '-z', '--no-renames', base, data['head']).stdout)
    opened = _delivery_record()
    changes = _outgoing.outgoing(args.root, Path(opened['planning_root']) if opened else args.root, base, data['head'])
    history_paths = sorted({change['path'] for change in changes})
    outgoing = sorted(set(changed) | set(history_paths))
    data.update({'ticket': args.ticket, 'base': base, 'changed': changed, 'history_paths': history_paths,
                 'commits': git(args.root, 'log', '--format=%H', base + '..' + data['head']).stdout.splitlines(),
                 'outside_scope': [p for p in outgoing if scope and not in_scope(p, scope)],
                 'pr': None})
    if data['upstream']:
        counts = git(args.root, 'rev-list', '--left-right', '--count', 'HEAD...@{upstream}').stdout.split()
        data['ahead'], data['behind'] = map(int, counts)
    if args.pr:
        data['pr'] = pull_request(args.root, args.pr, 'state,url,headRefName,baseRefName,mergedAt')
    problems, judgment = delivery_violations(data['outside_scope'], scope)
    problems += _outgoing.findings(changes, str(args.root), data['branch'])
    return result(data, judgment_required=judgment, violations=problems)


def register(parser):
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser('inspect')
    action.set_defaults(handler=inspect)
    action = actions.add_parser('preflight')
    action.add_argument('ticket')
    action.add_argument('--base')
    action.add_argument('--scope', action='append', default=[])
    action.set_defaults(handler=preflight)
    action = actions.add_parser('planning-check')
    action.add_argument('ticket')
    action.add_argument('--base', required=True)
    action.add_argument('--approved', required=True)
    action.add_argument('--artifact', action='append', required=True)
    proof = action.add_mutually_exclusive_group()
    proof.add_argument('--pr')
    proof.add_argument('--pr-evidence')
    action.set_defaults(handler=planning_check)
    action = actions.add_parser('checkpoint-check')
    action.add_argument('--milestone', required=True)
    action.add_argument('--scope', action='append', default=[])
    action.add_argument('--red', action='store_true')
    action.add_argument('--all-commits-green', action='store_true')
    action.add_argument('--record', help="the pinned delivery whose permission to commit counts; by default this lane's")
    action.set_defaults(handler=checkpoint_check)
    action = actions.add_parser('delivery-check')
    action.add_argument('ticket')
    action.add_argument('--base', required=True)
    action.add_argument('--scope', action='append', default=[])
    action.add_argument('--pr')
    action.set_defaults(handler=delivery_check)
