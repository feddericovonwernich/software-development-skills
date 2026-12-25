"""A GitHub for tests: bare repositories behind a fake SSH transport, and a `gh` that keeps pull requests and checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

NAME = 'acme/app'

SSH = '''#!/bin/sh
for last; do :; done
cd {remotes} && eval "$last"
'''

GH = '''#!{python}
import json, subprocess, sys
from pathlib import Path
base = Path({base!r})
state = json.loads((base / 'github.json').read_text())
args = sys.argv[1:]
with (base / 'gh-calls').open('a') as calls:
    calls.write(json.dumps(args) + chr(10))

def git(*command):
    return subprocess.run(['git', '-C', str(base / 'remotes/{name}.git'), *command], capture_output=True, text=True, check=True).stdout.strip()

def tip(branch):
    listed = git('for-each-ref', '--format=%(objectname)', 'refs/heads/' + branch)
    return listed or None

def shown(pull):
    head = pull.get('merged_head') or tip(pull['branch'])
    repo = dict(full_name=pull.get('head_repository', {name!r}))
    return dict(number=pull['number'], html_url='https://github.com/{name}/pull/%d' % pull['number'], state=pull['state'],
                draft=pull.get('draft', False), merged_at=pull.get('merged_at'), merge_commit_sha=pull.get('merge_commit'),
                body=pull.get('body'), mergeable_state=pull.get('mergeable', 'clean'), head=dict(sha=head, ref=pull['branch'], repo=repo),
                base=dict(ref=pull['base'], sha=pull.get('base_sha') or tip(pull['base']), repo=dict(full_name={name!r})))

def save():
    (base / 'github.json').write_text(json.dumps(state))

def answer(value):
    print(json.dumps(value))
    sys.exit(0)

def refuse(message):
    print(message, file=sys.stderr)
    sys.exit(1)

during = state.pop('during', None)
if during and during['request'] in ' '.join(args):
    # Somebody else acts while the factory's command is between two requests.
    save()
    subprocess.run(during['run'], check=True, capture_output=True, text=True)
    state = json.loads((base / 'github.json').read_text())
elif during:
    state['during'] = during
if state.get('down'):
    refuse('error connecting to api.github.com')
if args[:2] == ['repo', 'view']:
    answer(dict(viewerDefaultMergeMethod=state.get('method', 'SQUASH')))
if args[:3] == ['pr', 'view', args[2]]:
    refuse('no such pull request')
assert args[0] == 'api' and args[1:3] == ['--hostname', 'github.com'], args
rest, method, fields = args[3:], 'GET', dict()
if rest[0] == '--method':
    method, rest = rest[1], rest[2:]
path, rest = rest[0], rest[1:]
while rest:
    assert rest[0] == '-f', rest
    key, _, value = rest[1].partition('=')
    fields[key], rest = value, rest[2:]
path, _, query = path.partition('?')
query = dict(item.split('=', 1) for item in query.split('&') if item)
parts = path.split('/')
assert parts[0] == 'repos' and '/'.join(parts[1:3]).lower() == {name!r}, path
parts = parts[3:]
def issue(one):
    return dict(number=one['number'], html_url='https://github.com/{name}/issues/%d' % one['number'], state=one.get('state', 'open'),
                body=one['body'], created_at=one.get('created_at', '2100-01-01T00:00:00Z'),
                **(dict(pull_request=dict()) if one.get('pull') else dict()))

if parts == ['issues'] and method == 'GET':
    assert query['state'] == 'all' and query['direction'] == 'desc', query
    size, page = int(query['per_page']), int(query['page'])
    if state.get('busy'):
        # More was created since than anybody can list.
        answer([issue(dict(number=9000, body='Another', pull=True))] * size)
    if state.get('late'):
        # The list does not show the newest issue yet.
        state['late'] -= 1
        save()
        answer([issue(one) for one in list(reversed(state.get('issues', [])))[1:]])
    answer([issue(one) for one in list(reversed(state.get('issues', [])))[size * (page - 1):size * page]])
if parts == ['issues'] and method == 'POST':
    how = state.pop('creating', None)
    if how == 'refused':
        save()
        refuse('gh: Validation Failed (HTTP 422)')
    if how != 'dropped':
        body = fields['body'].replace(state.pop('without', chr(0)), '')  # An issue that does not hold all that was sent.
        state.setdefault('issues', []).append(dict(number=len(state.get('issues', [])) + 1, title=fields['title'], body=body))
    save()
    if how in ('lost', 'dropped'):
        refuse('gh: Bad gateway (HTTP 502)')
    answer(issue(state['issues'][-1]))
if query.get('page', '1') != '1':
    answer([] if parts[-1] not in ('runs', 'check-runs', 'status') else dict(workflow_runs=[], check_runs=[], statuses=[]))
if not parts:
    answer(dict(full_name={name!r}, default_branch='main', private=state.get('private', False), has_issues=state.get('has_issues', True)))
if parts == ['pulls'] and method == 'POST':
    state['pulls'].append(dict(number=len(state['pulls']) + 1, state='open', branch=fields['head'], base=fields['base'],
                               title=fields['title'], body=fields['body']))
    save()
    answer(shown(state['pulls'][-1]))
if parts == ['pulls']:
    branch = query['head'].partition(':')[2]
    answer([shown(pull) for pull in state['pulls'] if pull['branch'] == branch])
if parts[0] == 'issues' and method == 'GET':
    answer(issue(next(one for one in state['issues'] if one['number'] == int(parts[1]))))
if parts[0] == 'pulls':
    pull = next(pull for pull in state['pulls'] if pull['number'] == int(parts[1]))
    if parts[2:] == ['reviews']:
        answer(pull.get('reviews', []))
    if parts[2:] == ['commits']:
        answer([dict(sha=sha) for sha in pull.get('commits', [])])
    if parts[2:] == ['merge']:
        assert method == 'PUT'
        if state.get('merge') == 'refuse':
            refuse('gh: Pull Request is not mergeable (HTTP 405)')
        head, base_sha = tip(pull['branch']), tip(pull['base'])
        if fields['sha'] != head:
            refuse('gh: Head branch was modified (HTTP 409)')
        if state.get('merge') == 'error':
            refuse('gh: Bad gateway (HTTP 502)')
        if state.get('merge') != 'lost':
            tree = git('merge-tree', '--write-tree', base_sha, head).split()[0]
            commit = git('-c', 'user.name=GitHub', '-c', 'user.email=github@example.invalid', 'commit-tree', tree, '-p', base_sha,
                         '-m', 'Merged')
            pull['commits'] = git('rev-list', head, '^' + base_sha).split()
            git('update-ref', 'refs/heads/' + pull['base'], commit)
            git('update-ref', 'refs/pull/%d/head' % pull['number'], head)
            pull.update(state='closed', merged_at='2026-12-23T00:00:00Z', merge_commit=commit, merged_head=head, base_sha=base_sha)
            save()
        if state.get('merge') == 'unanswered':
            refuse('Put "https://api.github.com/": EOF')
        answer(dict(merged=True))
    if method == 'PATCH':
        pull['body'] = fields['body']
        save()
    answer(shown(pull))
if parts == ['actions', 'runs']:
    found = state['runs'].get(query['head_sha'], state['runs'].get('*', []))
    answer(dict(workflow_runs=[dict(dict(check_suite_id=number, status='completed', conclusion='success'), **run)
                               for number, run in enumerate(found, 1)]))
if parts[0] == 'commits' and parts[2] == 'check-runs':
    assert query['filter'] == 'latest'
    found = state['checks'].get(parts[1], state['checks'].get('*', []))
    answer(dict(check_runs=[dict(dict(status='completed', conclusion='success', check_suite=dict(id=run.get('suite', 1)),
                                      app=dict(slug='github-actions')), **run) for run in found]))
if parts[0] == 'commits' and parts[2] == 'status':
    answer(dict(statuses=state.get('statuses', [])))
refuse('unexpected request ' + path)
'''


class GitHubFixture:
    """Mixed into a test case that has `base`, a temporary folder outside any checkout."""

    def install_github(self, *checkouts):
        """Give the checkouts one GitHub repository as origin, whose `main` is the first checkout's commit."""
        folder = self.base / 'hub'
        folder.mkdir()
        self.hub = folder
        remote = folder / f'remotes/{NAME}.git'
        remote.mkdir(parents=True)
        self._hub_git('init', '-q', '--bare', '-b', 'main', str(remote), at=folder)
        for name, body in (('ssh', SSH.format(remotes=folder / 'remotes')),
                           ('gh', GH.format(python=sys.executable, base=str(folder), name=NAME))):
            (folder / name).write_text(textwrap.dedent(body))
            (folder / name).chmod(0o755)
        self.enterContext(_environment(PATH=f"{folder}:{os.environ['PATH']}", GIT_SSH_COMMAND=str(folder / 'ssh'), GIT_SSH_VARIANT='simple'))
        self.save_github(dict(pulls=[], runs={'*': [dict(name='CI')]}, checks={'*': [dict(name='test')]}))
        for number, checkout in enumerate(checkouts):
            self._hub_git('remote', 'add', 'origin', f'git@github.com:{NAME}.git', at=checkout)
            if not number:
                self._hub_git('push', '-q', 'origin', 'HEAD:refs/heads/main', at=checkout)
            self._hub_git('fetch', '-q', 'origin', at=checkout)

    @staticmethod
    def _hub_git(*args, at):
        return subprocess.run(['git', *args], cwd=at, check=True, capture_output=True, text=True).stdout.strip()

    def github(self):
        return json.loads((self.hub / 'github.json').read_text())

    def save_github(self, state):
        (self.hub / 'github.json').write_text(json.dumps(state))

    def set_github(self, **values):
        self.save_github(dict(self.github(), **values))

    def set_pull(self, number, **values):
        state = self.github()
        state['pulls'][number - 1].update(values)
        self.save_github(state)

    def create_issue(self, body, **values):
        """An issue somebody creates in the repository: its URL."""
        issues = self.github().get('issues', [])
        issues.append(dict(number=len(issues) + 1, body=body, **values))
        self.set_github(issues=issues)
        return f'https://github.com/{NAME}/issues/{len(issues)}'

    def remote(self, *args):
        return self._hub_git(*args, at=self.hub / f'remotes/{NAME}.git')

    def gh_calls(self, word):
        path = self.hub / 'gh-calls'
        return [call for call in map(json.loads, path.read_text().splitlines()) if word in call] if path.exists() else []


def _environment(**values):
    from unittest.mock import patch
    return patch.dict(os.environ, values)
