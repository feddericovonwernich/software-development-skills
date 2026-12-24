"""Git observations of what a branch would publish: every outgoing commit, judged by Assignment's rules (ADR-045)."""
from . import _permissions
from .. import runtime
from ..delivery.assignment import credentials, outgoing_violations, workflow_violation
from ..planning import permission_record_project


def outgoing(root, planning, base, head, *, carried=()):
    """What each commit that head has and base has not changes, except the commits already carried into base."""
    commits = runtime.git(root, 'rev-list', '--reverse', head, f'^{base}', '--').stdout.split()
    texts = {}

    def text(oid):
        if oid not in texts:
            texts[oid] = runtime.blob(root, oid).decode('utf-8', 'replace')
        return texts[oid]
    changes = [change for commit in commits if commit not in carried for change in runtime.commit_changes(root, commit)]
    for change in changes:
        removed = change['oid'] is None
        change.update(removed=removed, credentials=set(), unpublished=False)
        if removed or change['mode'] == SUBMODULE:
            continue
        found = credentials(text(change['oid']))
        if found:
            before = set().union(*(credentials(text(oid)) for oid in change['parents'] if _is_blob(root, oid)))
            change['credentials'] = {kind for kind, _ in found - before}
        slug = permission_record_project(change['path'])
        if slug:
            change['unpublished'] = not _permissions.carries_published(_permissions.ledger(planning, slug), text(change['oid']))
    return changes


SUBMODULE = '160000'


def _is_blob(root, oid):
    return runtime.git(root, 'cat-file', '-t', oid, check=False).stdout.strip() == 'blob'


def findings(changes, checkout, branch):
    """Why these changes may not leave the checkout."""
    workflow = workflow_violation(changes, checkout, branch)
    return [*outgoing_violations(changes), *([workflow] if workflow else [])]
