"""Read-only Git workspace and delivery checks."""

import json
import os
from pathlib import PurePosixPath
import subprocess

from ..core import Failure, result


def command(root, *args, check=True):
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}
    try:
        proc = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Failure('command_failed', str(exc)) from exc
    if check and proc.returncode:
        raise Failure('git_error', proc.stderr.strip() or 'Command failed')
    return proc


def git(root, *args, check=True):
    return command(root, 'git', '--no-optional-locks', *args, check=check)


def revision(root, ref):
    if ref.startswith('-'):
        raise Failure('invalid_revision', 'Revision cannot begin with a dash')
    return git(root, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}').stdout.strip()


def paths(output):
    return [item for item in output.split('\0') if item]


def scope_paths(values):
    for value in values:
        path = PurePosixPath(value)
        if not value or path.is_absolute() or '..' in path.parts or value.startswith(':') or str(path) == '.':
            raise Failure('invalid_path', f'Expected a repository-relative literal path: {value}')
    return values


def in_scope(path, scope):
    return any(path == prefix.rstrip('/') or path.startswith(prefix.rstrip('/') + '/') for prefix in scope)


def violation(code, message):
    return {'code': code, 'message': message}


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
    problems = []
    if args.base:
        data['base'] = revision(args.root, args.base)
        ancestor = git(args.root, 'merge-base', '--is-ancestor', data['base'], data['head'], check=False)
        if ancestor.returncode not in (0, 1):
            raise Failure('git_error', ancestor.stderr.strip() or 'Unable to compare base')
        data['base_is_ancestor'] = ancestor.returncode == 0
        if ancestor.returncode:
            problems.append(violation('base_not_ancestor', 'Agreed base is not an ancestor of HEAD'))
    if not data['branch']:
        problems.append(violation('detached_head', 'A dedicated work branch is required'))
    if args.base and args.base == data['branch']:
        problems.append(violation('base_branch', 'Current branch is the agreed base'))
    scope = scope_paths(args.scope)
    changed = set(data['staged'] + data['unstaged'] + data['untracked'])
    data['outside_scope'] = sorted(p for p in changed if scope and not in_scope(p, scope))
    if data['outside_scope']:
        problems.append(violation('outside_scope', 'Worktree has changes outside the declared scope'))
    judgment = ['Confirm branch ownership, scope, worktree isolation and separate commit, push and PR authorizations']
    if not args.base:
        judgment.append('Identify and verify the agreed base')
    if not scope:
        judgment.append('Identify the approved scope and classify existing changes')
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
    problems = []
    if differences or missing:
        problems.append(violation('planning_content_mismatch', 'Approved artifacts are missing or differ on the planning base'))
    judgment = []
    merged = None
    if args.pr:
        raw = command(root, 'gh', 'pr', 'view', args.pr, '--json', 'state,mergedAt,baseRefName,headRefName,url').stdout
        try:
            merged = json.loads(raw)
        except ValueError as exc:
            raise Failure('invalid_pr_response', 'Cannot parse PR evidence') from exc
        if merged.get('state') != 'MERGED' or not merged.get('mergedAt'):
            problems.append(violation('planning_pr_not_merged', 'Planning PR is not merged'))
        judgment.append('Confirm the PR and its base correspond to the agreed planning repository and base')
    elif args.pr_evidence:
        judgment.append('Verify merged planning PR evidence and its relationship to the agreed planning base')
    else:
        problems.append(violation('planning_pr_proof_missing', 'Merged planning PR proof is required'))
    return result({'ticket': args.ticket, 'base': base, 'approved': approved, 'artifacts': artifacts,
                   'differences': differences, 'missing': missing, 'pr': merged,
                   'pr_evidence': args.pr_evidence}, judgment_required=judgment, violations=problems)


def checkpoint_check(args):
    staged = paths(git(args.root, 'diff', '--cached', '--name-only', '-z', '--no-renames').stdout)
    untracked = paths(git(args.root, 'ls-files', '--others', '--exclude-standard', '-z').stdout)
    scope = scope_paths(args.scope)
    outside = [p for p in staged if scope and not in_scope(p, scope)]
    evidence = [p for p in staged if p == '.sdlc/orchestrations' or p.startswith('.sdlc/orchestrations/')]
    problems = []
    if outside:
        problems.append(violation('outside_scope', 'Staged changes include paths outside the declared scope'))
    if evidence:
        problems.append(violation('run_evidence_staged', 'Local orchestration evidence must not be committed'))
    if args.red and args.all_commits_green:
        problems.append(violation('red_checkpoint', 'A standalone RED checkpoint conflicts with the all-commits-green policy'))
    judgment = ['Confirm milestone approval, commit authorization, and whether staged content belongs to scope']
    if not scope:
        judgment.append('Identify the approved scope')
    return result({'milestone': args.milestone, 'staged': staged, 'untracked': untracked,
                   'empty': not staged, 'outside_scope': outside, 'run_evidence': evidence,
                   'red': args.red, 'all_commits_green': args.all_commits_green},
                  judgment_required=judgment, violations=problems)


def delivery_check(args):
    data = inspect(args)
    base = revision(args.root, args.base)
    scope = scope_paths(args.scope)
    changed = paths(git(args.root, 'diff', '--name-only', '-z', '--no-renames', base, data['head']).stdout)
    history_paths = sorted(set(paths(git(args.root, 'log', '--format=', '--name-only', '--no-renames',
                                         '-z', '-m', base + '..' + data['head']).stdout)))
    outgoing = sorted(set(changed) | set(history_paths))
    data.update({'ticket': args.ticket, 'base': base, 'changed': changed, 'history_paths': history_paths,
                 'commits': git(args.root, 'log', '--format=%H', base + '..' + data['head']).stdout.splitlines(),
                 'outside_scope': [p for p in outgoing if scope and not in_scope(p, scope)],
                 'pr': None, 'push_authorized': args.push_authorized,
                 'pr_authorized': args.pr_authorized})
    if data['upstream']:
        counts = git(args.root, 'rev-list', '--left-right', '--count', 'HEAD...@{upstream}').stdout.split()
        data['ahead'], data['behind'] = map(int, counts)
    if args.pr:
        raw = command(args.root, 'gh', 'pr', 'view', args.pr,
                      '--json', 'state,url,headRefName,baseRefName,mergedAt').stdout
        try:
            data['pr'] = json.loads(raw)
        except ValueError as exc:
            raise Failure('invalid_pr_response', 'Cannot parse PR evidence') from exc
    problems = []
    if data['outside_scope']:
        problems.append(violation('outside_scope', 'Outgoing changes include paths outside the declared scope'))
    if any(p == '.sdlc/orchestrations' or p.startswith('.sdlc/orchestrations/') for p in outgoing):
        problems.append(violation('run_evidence_outgoing', 'Outgoing changes include local orchestration evidence'))
    judgment = ['Verify exact-revision approvals, GREEN checks, outgoing history, and separate publication authorizations',
                'Confirm actual pushed and PR states independently; local upstream is not proof of publication']
    if not scope:
        judgment.append('Identify the approved scope')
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
    action.set_defaults(handler=checkpoint_check)
    action = actions.add_parser('delivery-check')
    action.add_argument('ticket')
    action.add_argument('--base', required=True)
    action.add_argument('--scope', action='append', default=[])
    action.add_argument('--pr')
    action.add_argument('--push-authorized', action='store_true')
    action.add_argument('--pr-authorized', action='store_true')
    action.set_defaults(handler=delivery_check)
