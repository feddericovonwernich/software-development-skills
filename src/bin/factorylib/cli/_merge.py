"""The merge of one pull request, whoever decided it: GitHub's state, the request, and what came of it (ADR-045)."""
from .. import runtime
from ..core import Failure, result
from ..delivery.ticket import check_problems, problem, pull_problems


def gather(problems, observe, *args):
    """Add what one observation finds. A fact that cannot be established is a problem of its own, never a pass."""
    try:
        problems += observe(*args)
    except (Failure, OSError, KeyError) as exc:
        problems.append(problem(getattr(exc, 'code', 'fact_missing'), str(exc) or 'A fact is missing'))


def refusal(found):
    """The refusal of an action that is not allowed now, with the same answer that --check gives."""
    missing = [] if found['permission'] == 'allowed' else [
        problem('permission_required', f"{found['action']}: {found['reason']}. {found['next']}")]
    return result(found, violations=missing + found['problems'])


def github_state(root, where, number, head, required):
    """What holds the merge on GitHub, and the checks their own workflow skipped."""
    problems = pull_problems(runtime.pull_facts(root, where, number), head)
    found, skipped = check_problems(required, *runtime.commit_checks(root, where, head))
    return problems + found, skipped


def merge(root, where, pull, head, base, permitted):
    """Merge this exact commit now. permitted() asks the owner's permission again just before the request."""
    method = runtime.default_merge_method(root, where)
    permitted()
    # GitHub's verdict is the only thing that tells a blocked pull request from one an administrator could force.
    held = pull_problems(runtime.pull_facts(root, where, pull['number']), head)
    if held:
        raise Failure('merge_refused', '; '.join(item['message'] for item in held))
    refused = None
    try:
        runtime.merge_pull_request(root, where, pull['number'], head, method)
    except Failure as exc:
        refused = exc
    try:
        after = runtime.pull_facts(root, where, pull['number'])
    except Failure as exc:
        raise _uncertain(pull, exc) from exc
    if after['merged']:
        if after['head'] != head or after['base'] != base:
            raise Failure('merge_differs', f"Pull request #{pull['number']} was merged at {after['head'][:12]} into {after['base']}; "
                                           'tell the owner')
        return dict(state='merged', method=method, merge_commit=after['merge_commit'])
    if refused is not None and refused.code == 'git_error':
        raise Failure('merge_refused', f'GitHub refused the merge, and nothing was merged: {refused}')
    raise _uncertain(pull, refused or 'GitHub does not show it as merged')


def _uncertain(pull, reason):
    return Failure('merge_uncertain', f"The merge of pull request #{pull['number']} is not confirmed ({reason}). Do not repeat it "
                                      'before this command, with --check, shows its state')
