"""GitHub, read through `gh` for the repository a checkout's `origin` names. The one request that merges is `_effects`'."""
import json
import re

from ..core import Failure
from ._git import command, git

_REMOTE = re.compile(r'(?:https://(?:[^/@]+@)?|ssh://(?:[^/@]+@)?|(?:[^/@:]+@))([^/:]+)(?::\d+)?[:/]([^/]+)/([^/]+?)(?:\.git)?/?')
_PAGE = 100
_PAGES = 30


def origin(root):
    """The host and `OWNER/NAME` that this checkout fetches from and pushes to, refused when they are not one repository."""
    found = set()
    for option in ((), ('--push',)):
        for url in git(root, 'remote', 'get-url', '--all', *option, 'origin').stdout.split():
            match = _REMOTE.fullmatch(url)
            found.add((match[1].lower(), f'{match[2]}/{match[3]}') if match else None)
    if len(found) != 1 or None in found:
        # A remote can hold a credential, so its text is never shown.
        raise Failure('publication_remote', "The checkout's origin does not name one GitHub repository")
    return found.pop()


def api(root, host, path, *options):
    """One decoded answer of GitHub's REST API."""
    raw = command(root, 'gh', 'api', '--hostname', host, path, *options).stdout
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise Failure('invalid_github_response', f'Cannot read GitHub\'s answer to {path.partition("?")[0]}') from exc


def _all(root, host, path, key=None):
    items = []
    for page in range(1, _PAGES + 1):
        found = api(root, host, f'{path}{"&" if "?" in path else "?"}per_page={_PAGE}&page={page}')
        found = found[key] if key else found
        items += found
        if len(found) < _PAGE:
            return items
    raise Failure('github_incomplete', f'GitHub lists more than {_PAGE * _PAGES} results for {path.partition("?")[0]}')


def github_repository(root):
    """The repository behind `origin`: its host, its full name as GitHub writes it and its default branch."""
    host, name = origin(root)
    found = api(root, host, f'repos/{name}')
    return dict(host=host, name=found['full_name'], default=found['default_branch'],
                issues=found.get('has_issues', True), public=not found.get('private', False))


def default_merge_method(root, where):
    raw = command(root, 'gh', 'repo', 'view', f"{where['host']}/{where['name']}", '--json', 'viewerDefaultMergeMethod').stdout
    method = json.loads(raw)['viewerDefaultMergeMethod'].lower()
    if method not in ('merge', 'squash', 'rebase'):
        raise Failure('invalid_github_response', 'GitHub names no default merge method for this repository')
    return method


def remote_tip(root, branch):
    """The commit `origin` has at this branch now, or None."""
    listed = git(root, 'ls-remote', '--heads', 'origin', f'refs/heads/{branch}').stdout.split()
    return listed[0] if listed else None


def remote_default(root):
    """The default branch `origin` names now."""
    match = re.search(r'^ref: refs/heads/(\S+)\tHEAD$', git(root, 'ls-remote', '--symref', 'origin', 'HEAD').stdout, re.M)
    if not match:
        raise Failure('publication_remote', "The checkout's origin names no default branch")
    return match[1]


def _pull(item):
    return dict(number=item['number'], url=item['html_url'], state=item['state'], draft=bool(item.get('draft')),
                merged=bool(item.get('merged_at')), merge_commit=item.get('merge_commit_sha'),
                mergeable=item.get('mergeable_state') or 'unknown',
                head=item['head']['sha'], branch=item['head']['ref'], base=item['base']['ref'], base_sha=item['base']['sha'],
                body=item.get('body') or '', head_repository=(item['head'].get('repo') or {}).get('full_name'), repository=item['base']['repo']['full_name'])


def pulls_of(root, where, branch):
    """Every pull request, open or not, from this branch of this repository."""
    owner = where['name'].partition('/')[0]
    return [_pull(item) for item in _all(root, where['host'], f"repos/{where['name']}/pulls?state=all&head={owner}:{branch}")]


def pull_facts(root, where, number):
    """One pull request with GitHub's own verdict on merging it, and who asks for changes in their latest review."""
    path = f"repos/{where['name']}/pulls/{number}"
    latest = {}
    for review in _all(root, where['host'], path + '/reviews'):
        if review['state'] in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'):
            latest[(review.get('user') or {}).get('login', 'someone')] = review['state']
    # The verdict is read last: nothing else is asked between it and the caller's decision.
    return dict(_pull(api(root, where['host'], path)),
                changes_requested=sorted(name for name, state in latest.items() if state == 'CHANGES_REQUESTED'))


def pull_commits(root, where, number):
    """The commits a pull request carried. GitHub lists at most 250; a longer one names only those."""
    return [item['sha'] for item in _all(root, where['host'], f"repos/{where['name']}/pulls/{number}/commits")]


def _issue(item):
    return dict(url=item['html_url'], state=item['state'], body=item.get('body') or '', pull_request='pull_request' in item)


def created_issue(raw):
    """The number in GitHub's answer to a creation. One that cannot be read proves nothing about the issue."""
    try:
        return json.loads(raw)['number']
    except (ValueError, KeyError, TypeError) as exc:
        raise Failure('invalid_github_response', "Cannot read GitHub's answer to the new issue") from exc


def issue_facts(root, where, number):
    """One issue as GitHub has it now. GitHub also answers for a pull request there, and the facts say so."""
    return _issue(api(root, where['host'], f"repos/{where['name']}/issues/{number}"))


def _newest(root, where):
    """The pages of the repository's issues and pull requests, newest first, and None when there may be more to read."""
    for page in range(1, _PAGES + 1):
        found = api(root, where['host'], f"repos/{where['name']}/issues?state=all&sort=created&direction=desc&per_page={_PAGE}&page={page}")
        yield found
        if len(found) < _PAGE:
            return
    yield None


def issue_holding(root, where, text):
    """The newest issue whose body holds this text, open or not, or None; and whether the whole list was read. After the
    newest three thousand entries the search stops, and None then says nothing about the older ones."""
    for found in _newest(root, where):
        if found is None:
            return None, False
        match = next((issue for issue in map(_issue, found) if text in issue['body'] and not issue['pull_request']), None)
        if match:
            return match, True
    return None, True


def issues_since(root, where, since):
    """Every issue created since then, open or not, newest first; and whether the list reached back that far."""
    issues = []
    for found in _newest(root, where):
        if found is None:
            return issues, False
        issues += [_issue(item) for item in found if item['created_at'] >= since and 'pull_request' not in item]
        if any(item['created_at'] < since for item in found):
            break
    return issues, True


def _source(name):
    """A workflow's name as the source of a check: without the characters that end a source or mark another kind."""
    return name.replace('%', '%25').replace('/', '%2F').replace(':', '%3A')


def commit_checks(root, where, commit):
    """The latest checks on a commit, each named `SOURCE/NAME`, and its workflow runs.

    The source is the workflow of a GitHub Actions job, `app:SLUG` for any other check, or `status:` for a commit status. It
    ends at the first slash, so no two different checks have one name.
    """
    path = f"repos/{where['name']}"
    runs = _all(root, where['host'], f'{path}/actions/runs?head_sha={commit}', 'workflow_runs')
    suites = {run['check_suite_id']: run['name'] for run in runs}

    def source(run):
        suite = run['check_suite']['id']
        return _source(suites[suite]) if suite in suites else f"app:{run['app']['slug']}"
    checks = [dict(name=f"{source(run)}/{run['name']}",
                   state=run['conclusion'] if run['status'] == 'completed' else run['status'])
              for run in _all(root, where['host'], f'{path}/commits/{commit}/check-runs?filter=latest', 'check_runs')]
    checks += [dict(name=f"status:/{status['context']}", state=status['state'])
               for status in _all(root, where['host'], f'{path}/commits/{commit}/status', 'statuses')]
    return checks, [dict(name=run['name'], status=run['status'], conclusion=run['conclusion']) for run in runs]
