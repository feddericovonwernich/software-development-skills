"""The write scope a worker declares, and what its workspace preflight refuses."""
from ....core import Failure


def scope_paths(values):
    """The declared scope, refused unless every entry is a repository-relative literal path."""
    for value in values:
        segments = value.split('/')
        if (not value or value.startswith('/') or '..' in segments or value.startswith(':')
                or all(segment in ('', '.') for segment in segments)):
            raise Failure('invalid_path', f'Expected a repository-relative literal path: {value}')
    return values


def in_scope(path, scope):
    """Whether a repository path lies in a declared scope entry or below it."""
    return any(path == prefix.rstrip('/') or path.startswith(prefix.rstrip('/') + '/') for prefix in scope)


def preflight_violations(branch, base, base_is_ancestor, outside_scope):
    """What a work branch's preflight refuses: an unrelated base, a detached HEAD, the base itself, out-of-scope changes."""
    problems = []
    if base and not base_is_ancestor:
        problems.append({'code': 'base_not_ancestor', 'message': 'Agreed base is not an ancestor of HEAD'})
    if not branch:
        problems.append({'code': 'detached_head', 'message': 'A dedicated work branch is required'})
    if base and base == branch:
        problems.append({'code': 'base_branch', 'message': 'Current branch is the agreed base'})
    if outside_scope:
        problems.append({'code': 'outside_scope', 'message': 'Worktree has changes outside the declared scope'})
    return problems


def preflight_judgment(base, scope):
    """What the coordinator still has to judge after a work branch's preflight."""
    judgment = ['Confirm branch ownership, scope, and worktree isolation; `permission check` says what the owner allows']
    if not base:
        judgment.append('Identify and verify the agreed base')
    if not scope:
        judgment.append('Identify the approved scope and classify existing changes')
    return judgment


RUN_EVIDENCE = '.sdlc/orchestrations'


def is_run_evidence(path):
    """Whether a repository path is local orchestration evidence, which is never committed or published."""
    return path == RUN_EVIDENCE or path.startswith(RUN_EVIDENCE + '/')


def planning_violations(mismatch, pr, pr_evidence):
    """What a planning base check refuses, and what it leaves to judgment.

    pr is the pull request as the host reported it, or None when none was named.
    """
    problems, judgment = [], []
    if mismatch:
        problems.append({'code': 'planning_content_mismatch',
                         'message': 'Approved artifacts are missing or differ on the planning base'})
    if pr is not None:
        if pr.get('state') != 'MERGED' or not pr.get('mergedAt'):
            problems.append({'code': 'planning_pr_not_merged', 'message': 'Planning PR is not merged'})
        judgment.append('Confirm the PR and its base correspond to the agreed planning repository and base')
    elif pr_evidence:
        judgment.append('Verify merged planning PR evidence and its relationship to the agreed planning base')
    else:
        problems.append({'code': 'planning_pr_proof_missing', 'message': 'Merged planning PR proof is required'})
    return problems, judgment


def checkpoint_violations(outside, evidence, red, all_commits_green, scope, permission=None):
    """What a milestone checkpoint refuses, and what it leaves to judgment.

    permission is the owner's standing answer for commits (ADR-045), or None outside a factory's delivery.
    """
    problems = []
    if outside:
        problems.append({'code': 'outside_scope', 'message': 'Staged changes include paths outside the declared scope'})
    if evidence:
        problems.append({'code': 'run_evidence_staged', 'message': 'Local orchestration evidence must not be committed'})
    if red and all_commits_green:
        problems.append({'code': 'red_checkpoint',
                         'message': 'A standalone RED checkpoint conflicts with the all-commits-green policy'})
    if permission and permission['answer'] == 'allowed':
        judgment = ['Confirm milestone approval and whether staged content belongs to scope']
    else:
        judgment = ['Confirm milestone approval, commit authorization, and whether staged content belongs to scope']
        if permission:
            judgment.append(f"The owner has not allowed this commit: {permission['reason']}. {permission['next']}")
    if not scope:
        judgment.append('Identify the approved scope')
    return problems, judgment


def delivery_violations(outside, scope):
    """What an outgoing delivery check refuses about its scope, and what it leaves to judgment.

    What no branch may carry out is `outgoing_violations`' and `workflow_violation`'s.
    """
    problems = []
    if outside:
        problems.append({'code': 'outside_scope', 'message': 'Outgoing changes include paths outside the declared scope'})
    judgment = ['Verify exact-revision approvals, GREEN checks and outgoing history; `permission check` says whether to push',
                'Confirm actual pushed and PR states independently; local upstream is not proof of publication']
    if not scope:
        judgment.append('Identify the approved scope')
    return problems, judgment
