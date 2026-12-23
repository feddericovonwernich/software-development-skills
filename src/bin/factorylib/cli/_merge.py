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


def github_state(root, where, number, head, branch, base, required):
    """What holds the merge on GitHub, and the checks their own workflow skipped."""
    found, skipped = check_problems(required, *runtime.commit_checks(root, where, head))
    # GitHub's verdict is read last: only it tells a blocked pull request from one an administrator could force.
    return pull_problems(runtime.pull_facts(root, where, number), head, where['name'], branch, base) + found, skipped


def merge(root, where, pull, head, branch, base, required, fence):
    """Merge this exact commit now. fence() asks the owner's permission again and holds it while the request leaves.

    required are the checks every earlier answer rested on; the owner may have named others meanwhile.
    """
    method = runtime.default_merge_method(root, where)
    held, _ = github_state(root, where, pull['number'], head, branch, base, required)
    if held:
        raise Failure('merge_refused', '; '.join(item['message'] for item in held))
    refused = None
    with fence() as permission:
        if permission['checks'] != required:
            raise Failure('permission_stale', 'The owner changed the checks a merge needs while this command ran; run it again')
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
    if refused is not None and refused.code == 'request_refused':
        raise Failure('merge_refused', f'GitHub refused the merge, and nothing was merged: {refused}')
    raise _uncertain(pull, refused or 'GitHub does not show it as merged')


def _uncertain(pull, reason):
    return Failure('merge_uncertain', f"The merge of pull request #{pull['number']} is not confirmed ({reason}). Look at its "
                                      'state with --check first. GitHub merges a commit once, and a repeat begins with that look')
