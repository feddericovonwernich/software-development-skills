"""What a branch may carry out of the checkout (ADR-045). Pure: the paths and contents of its outgoing commits in.

Every outgoing commit counts, not only the final difference: what a later commit removes is still published. A finding
names the commit, the path and the kind, never the value.
"""
import re

from .workspace import is_run_evidence

WORKFLOWS = '.github/workflows/'
# Formats that are credentials wherever they appear. The scan knows formats, not every secret.
CREDENTIALS = {
    'private key': r'-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----',
    'GitHub token': r'\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})',
    'AWS access key': r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b',
    'Anthropic key': r'\bsk-ant-[A-Za-z0-9_-]{20,}',
    'OpenAI key': r'\bsk-(?:proj-|svcacct-)[A-Za-z0-9_-]{20,}',
    'Langfuse key': r'\bsk-lf-[0-9a-f-]{36}\b',
    'Slack token': r'\bxox[abeoprs]-[A-Za-z0-9-]{10,}',
    'Google API key': r'\bAIza[0-9A-Za-z_-]{35}\b',
    'npm token': r'\bnpm_[A-Za-z0-9]{36}\b',
    'Stripe live key': r'\b[rs]k_live_[A-Za-z0-9]{20,}',
}
_CREDENTIAL_FILES = {'.env', '.netrc', '.git-credentials', '.pypirc', 'id_rsa', 'id_ed25519', 'credentials.json'}
_EXAMPLES = ('.example', '.sample', '.template', '.dist')


def credential_file(path):
    """Whether a file's name alone says that it holds credentials."""
    name = path.rsplit('/', 1)[-1].lower()
    return (name in _CREDENTIAL_FILES or name.endswith(('.p12', '.pfx'))
            or name.startswith('.env.') and not name.endswith(_EXAMPLES))


def credentials(text):
    """The credentials a text holds, as {(kind, value)}, to compare two versions of a file; values are never reported."""
    return {(kind, found) for kind, pattern in CREDENTIALS.items() for found in re.findall(pattern, text)}


def outgoing_violations(changes):
    """What the outgoing commits of a branch may not carry.

    changes lists each path a commit changes: `commit`, `path`, `removed`, the `credentials` kinds the commit adds to it
    and `unpublished`, whether it is a permission record the ledger did not publish.
    """
    found = []

    def report(code, change, message):
        found.append(dict(code=code, commit=change['commit'], path=change['path'],
                          message=f"{message}: {change['path']} in commit {change['commit'][:12]}"))
    for change in changes:
        if change['removed']:
            continue
        if is_run_evidence(change['path']):
            report('run_evidence_outgoing', change, 'Local orchestration evidence is never published')
        if credential_file(change['path']):
            report('credential_outgoing', change, 'A credentials file')
        for kind in sorted(change['credentials']):
            report('credential_outgoing', change, f'What looks like a credential ({kind})')
        if change['unpublished']:
            report('permission_record_outgoing', change, 'A version of the permission record that the owner did not approve')
    return found


def workflow_violation(changes, checkout, branch):
    """The refusal of a push that changes GitHub workflows, or None. The factory's login has no `workflow` scope."""
    files = sorted({change['path'] for change in changes if change['path'].startswith(WORKFLOWS)})
    if not files:
        return None
    return dict(code='workflow_files', files=files, checkout=checkout, branch=branch, message=(
        f"This branch changes GitHub workflows ({', '.join(files)}). GitHub refuses that push from the factory's login, which "
        f'has no workflow scope and must not be given it. The owner pushes the branch {branch} from {checkout} with their own '
        'login, and merges its pull request'))
