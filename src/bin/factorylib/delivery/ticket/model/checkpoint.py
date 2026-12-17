"""The final commit a revision closure binds: the reviewed revision, or a test checkpoint over it (ADR-026).

A retained verification (ADR-022) proves a slice without a commit of its own, so the approved tests of
that slice are in no reviewed revision. The coordinator commits them, unchanged, over the reviewed
revision after the cumulative review. Closure accepts that commit, and only that: every approved test
must be committed, byte-identical, in the final commit, and nothing else may differ from the reviewed
revision. A file state is `(mode, sha256)`, or None for an absent path.
"""
from .closure import closure_failure


def approved_test_decisions(current):
    """The verified test decisions whose approved tests the final commit must hold, in dependency order.

    The whole-ticket tests, or each slice's tests in the approved plan's order. The plan approves no
    test bytes of its own.
    """
    plan = current.get(('tests', 'plan'))
    scopes = (plan['inspection']['inputs'].get('slices') or []) if plan else ['ticket']
    return [(scope, current['tests', scope]['inspection']['inputs']) for scope in scopes if ('tests', scope) in current]


def approved_tests(states):
    """The approved state of each test path, from each decision's states in dependency order.

    A later slice's tests are approved on the candidate the earlier slices left, so its state of a
    path replaces theirs.
    """
    merged = {}
    for state in states:
        merged.update(state)
    return merged


def final_commit(*, reviewed, revision, head, approved, clean, descends, changed, committed):
    """Refuse a final commit that is neither the reviewed revision nor a test checkpoint over it.

    `approved` maps each approved test path to its state. The observations are callables, asked only
    on the branch that needs them: `clean()` whether tracked files match HEAD; `descends()` whether
    HEAD descends from the reviewed revision; `changed()` HEAD's state of every path that differs from
    the reviewed revision; `committed(paths)` HEAD's state of each path.

    Returns {'checkpoint': bool}: whether HEAD is a test checkpoint rather than the reviewed revision.
    """
    if revision != head:
        raise closure_failure('Final commit does not match review and checkout HEAD')
    if not clean():
        raise closure_failure('Checkout has uncommitted changes to tracked files; the final commit must be clean')
    checkpoint = head != reviewed
    if checkpoint:
        if not descends():
            raise closure_failure(f'Final commit {head} is neither the reviewed revision {reviewed} nor a test '
                                  'checkpoint over it')
        for name, state in sorted(changed().items()):
            if name not in approved:
                raise closure_failure(f'Test checkpoint changes a path that is not an approved test: {name}')
            if state != approved[name]:
                raise closure_failure(f'Test checkpoint differs from the approved tests: {name}')
    for name, state in sorted(committed(sorted(approved)).items()):
        if state != approved[name]:
            if state is None:
                raise closure_failure(f'Approved tests are not committed in the final commit: {name}')
            raise closure_failure(f'Final commit differs from the approved tests: {name}')
    return {'checkpoint': checkpoint}
