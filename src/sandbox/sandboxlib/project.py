"""Bringing a project of this machine into a factory. It only reads the checkout, and runs nothing of it (ADR-047)."""
import contextlib
import io
import os
from pathlib import Path
import re
import runpy
import signal
import stat
import subprocess
import sys
import tarfile
from types import SimpleNamespace

from . import signs, toolchain
from .host import INTERRUPTIONS, SOURCE, Interrupted, Refused, factory_of, run

UPDATE_GUIDE = 'handbook/install-and-update.md'
RECOVERY = '.software-factory/bin/factorylib/cli/_restart.py'
NAMES = 20
WORK, LOCK = '/factory/work', '/factory/home/.bring.lock'
# Everything happens in a folder beside the final place, which one rename publishes. A leftover of an earlier attempt goes first.
STAGE = f'''set -e
umask 022
mkdir -p {WORK}
cd {WORK}
if [ -e "$1" ] || [ -L "$1" ]; then echo "{WORK}/$1 already exists; move it away, or give the folder another name" >&2; exit 1; fi
rm -rf ".bring-$1"
mkdir ".bring-$1"
cat > ".bring-$1/bundle"
git init -q --object-format="$2" --initial-branch=factory-sandbox/none ".bring-$1/project"
cd ".bring-$1/project"
git fetch -q ../bundle '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*'
rm ../bundle
git for-each-ref --format='%(objectname) %(refname)' refs/heads refs/tags
'''
CHECKOUT = f'cd {WORK}/".bring-$1/project" && git checkout -q "$2" --'
UNPACK = f'cd {WORK}/".bring-$1/project" && tar -xf -'
EXCLUDE = f'''set -e
cd {WORK}/".bring-$1/project"
cat >> .git/info/exclude
git check-ignore -q .sdlc/orchestrations/run || printf '/.sdlc/\n' >> .git/info/exclude
git check-ignore -q .sdlc/orchestrations/run
'''
INSTALL_FACTORY = f'''set -e
cd {WORK}/".bring-$1"
mkdir source
tar -xf - -C source
source/src/bin/install-software-factory install project --source source >&2
rm -rf source
'''
ORIGIN = f'''set -e
cd {WORK}/".bring-$1/project"
git remote add origin "$2"
GIT_TERMINAL_PROMPT=0 git fetch -q origin >&2
git remote set-head origin --auto > /dev/null
git symbolic-ref --short refs/remotes/origin/HEAD
git for-each-ref --format='%(refname:short)' refs/heads | while read -r branch; do
    missing=$(git rev-list --count "refs/heads/$branch" --not --remotes=origin)
    if [ "$missing" != 0 ]; then echo "$branch $missing"; fi
done
'''
LEAVE = f'cd {WORK}/".bring-$1/project" && shift && .software-factory/bin/factory recovery leave "$@"'
# `mv --no-clobber` says nothing when it moves nothing, so what is left tells.
PUBLISH = f'''set -e
cd {WORK}
sync
mv --no-clobber --no-target-directory ".bring-$1/project" "$1"
if [ -e ".bring-$1/project" ]; then echo "somebody made {WORK}/$1 meanwhile" >&2; exit 1; fi
rmdir ".bring-$1"
'''
DISCARD = f'rm -rf {WORK}/".bring-$1"'


def _command(container, script, *given):
    """One step in the factory. An interruption here does not end the step there, so each waits for the one before it."""
    return ['docker', 'exec', '--interactive', '--user', 'factory', container, 'flock', LOCK, 'sh', '-c', script, 'sh', *given]


def _inside(container, script, *given, **options):
    return run(*_command(container, script, *given), **options)


@contextlib.contextmanager
def _whole():
    """Let a short step end before an interruption: it either happened or it did not."""
    before = {number: signal.signal(number, signal.SIG_IGN) for number in INTERRUPTIONS}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


# Reading the checkout

def _read(root, *args, **options):
    try:
        return signs.text(root, *args, **options)
    except signs.Unreadable as reason:
        raise Refused(str(reason)) from None


def _setting(root, name):
    return _read(root, 'config', '--get', name, check=False)


def _quiet(root):
    """Options that keep every configured filter of the checkout from running."""
    names = {line.rpartition('.')[0] for line in _read(root, 'config', '--name-only', '--get-regexp', r'^filter\.', check=False).splitlines()}
    return [part for name in sorted(names) for key, value in (('clean', ''), ('smudge', ''), ('process', ''), ('required', 'false'))
            for part in ('-c', f'{name}.{key}={value}')]


def _listed(root, *args):
    return [name for name in signs.git(root, *_quiet(root), *args).decode(errors='surrogateescape').split('\0') if name]


def _references(root):
    return sorted(_read(root, 'for-each-ref', '--format=%(objectname) %(refname)', 'refs/heads', 'refs/tags').splitlines())


def _origin(address):
    """An origin that the factory's own login can reach, without what may be a secret in it; None for any other."""
    found = (re.fullmatch(r'https://(?:[^/@]*@)?([A-Za-z0-9.-]+(?::[0-9]+)?/[^?#\s]+)(?:[?#].*)?', address)
             or re.fullmatch(r'(?:ssh://)?(?:[^/@]*@)?(github\.com(?::[0-9]+/|[:/])[^?#\s]+)(?:[?#].*)?', address))
    if not found:
        return None
    return f"https://{re.sub(r'^github[.]com(?::[0-9]+/|:)', 'github.com/', found[1])}"


def inspect(path):
    """What travels of a checkout, or why it cannot. Nothing is written."""
    root = Path(path).expanduser().resolve()
    if not root.is_dir() or signs.text(root, 'rev-parse', '--is-inside-work-tree', check=False) != 'true':
        raise Refused(f'{root} is not the checkout of a Git project')
    if Path(_read(root, 'rev-parse', '--show-toplevel')) != root:
        raise Refused(f"{root} is inside a project; give the project's own folder, {_read(root, 'rev-parse', '--show-toplevel')}")
    if _read(root, 'rev-parse', '--is-shallow-repository') != 'false':
        raise Refused(f'{root} has only part of its history (a shallow clone). Use `git fetch --unshallow` there first')
    if _setting(root, 'extensions.partialClone') or _read(root, 'config', '--get-regexp', r'^remote\..*\.promisor$', check=False):
        raise Refused(f'{root} is a partial clone, which lacks objects. Bring a complete clone')
    branch = _read(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False)
    head = _read(root, 'rev-parse', '--verify', '--quiet', 'HEAD', check=False)
    if not branch or not head:
        raise Refused(f'{root} has no branch with a commit checked out; check one out first')
    folder = root.name
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._-]*', folder):
        raise Refused(f'{ascii(folder)} cannot be the name of the folder in the factory: use letters, digits, dots, hyphens and underscores')
    top = _listed(root, 'ls-tree', '-z', '--name-only', 'HEAD')
    text = ('package.json', '.nvmrc', '.node-version')
    files = {name: _read(root, 'cat-file', 'blob', f'HEAD:{name}') if name in text else '' for name in top if name in text or name in toolchain.LOCKS}
    return SimpleNamespace(root=root, folder=folder, branch=branch, head=head, files=files, references=_references(root),
                           common=Path(_read(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')))


def _installer():
    return SimpleNamespace(**runpy.run_path(str(SOURCE / 'bin/install-software-factory')))


def _installation(project):
    """The installed factory: its files that Git does not track as (name, path), those changed since, and all it manages."""
    installer, root = _installer(), project.root
    if not os.path.lexists(root / '.software-factory'):
        return SimpleNamespace(travels=None, changed=[], managed=set())
    tracked = set(_listed(root, 'ls-files', '-z'))
    damaged = f'the factory installed in {root} is damaged: {{}}. Repair it there first ({UPDATE_GUIDE})'
    try:
        manifest = installer.load_manifest(root)
        path = root / installer.MANIFEST
        if installer.MANIFEST in tracked and path.read_bytes() != signs.git(root, 'cat-file', 'blob', f'HEAD:{installer.MANIFEST}'):
            raise Refused(damaged.format('its manifest is not the committed one'))
        travels, changed = [] if installer.MANIFEST in tracked else [(installer.MANIFEST, root / installer.MANIFEST)], []
        for name, entry in sorted(manifest['files'].items()):
            path = installer.safe_path(root, name)
            if name in tracked:
                continue
            if 'target' in entry:
                if not path.is_symlink() or os.readlink(path) != entry['target']:
                    raise Refused(damaged.format(f'{name} is not its link'))
            elif not path.is_file():
                raise Refused(damaged.format(f'{name} is missing'))
            elif installer.digest(path.read_bytes()) != entry['sha256']:
                changed.append(name)
            travels.append((name, path))
    except (installer.InstallError, signs.Unreadable, OSError, ValueError) as reason:
        raise Refused(damaged.format(reason)) from None
    return SimpleNamespace(travels=travels, changed=changed, managed={installer.MANIFEST, *manifest['files']})


def _some(names):
    names = [ascii(str(name))[1:-1] for name in names]
    return ', '.join(names[:NAMES]) + (f' and {len(names) - NAMES} more' if len(names) > NAMES else '')


def _stays(project, managed):
    """Lines about what does not travel, by name and without contents."""
    lines = []
    for tree in signs.worktrees(project.root):
        listed = _listed(tree, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all', '--ignore-submodules=all')
        changed = [line[3:] for line in listed if not line[3:].startswith('.sdlc/')
                   and not (line.startswith('??') and tree == project.root and line[3:] in managed)]
        if changed:
            lines.append(f'not committed in {tree}: {_some(changed)}')
        hidden = [line[2:] for line in _listed(tree, 'ls-files', '-v', '-z') if line[0].islower() or line[0] == 'S']
        if hidden:
            lines.append(f'files that Git was told not to watch in {tree}, whose changes it does not show: {_some(hidden)}')
        if not _read(tree, 'symbolic-ref', '--quiet', 'HEAD', check=False):
            alone = _read(tree, 'rev-list', '--count', 'HEAD', '--not', '--branches', '--tags', check=False)
            if alone not in ('', '0'):
                lines.append(f'{alone} commits that only the detached worktree {tree} holds')
    ignored = ('ls-files', '-z', '--others', '--ignored', '--exclude-standard')
    shared = {name.split('/')[0] for name in managed}  # Where the factory's files travel and others may not.
    tops = {name.split('/')[0] for name in _listed(project.root, *ignored, '--directory')}
    others = {name for name in _listed(project.root, *ignored, '--', *sorted(shared & tops)) if name not in managed} if shared & tops else set()
    if left := sorted((tops - shared - {'.sdlc'}) | others):
        lines.append(f'ignored files and folders: {_some(left)}')
    stashes = _read(project.root, 'rev-list', '--walk-reflogs', '--count', 'refs/stash', '--', check=False)
    if stashes not in ('', '0'):
        lines.append(f'{stashes} stashes')
    modules = [line.split('\t', 1)[1] for line in _listed(project.root, 'ls-tree', '-r', '-z', 'HEAD') if line.startswith('160000')]
    if modules:
        lines.append(f'the contents of submodules: {_some(modules)}')
    if b'filter=lfs' in signs.git(project.root, 'grep', '-h', 'filter=lfs', 'HEAD', '--', '.gitattributes', '**/.gitattributes', check=False):
        lines.append('the contents of files that Git LFS keeps')
    hooks = [path.name for path in sorted((project.common / 'hooks').glob('*')) if not path.name.endswith('.sample')]
    lines.append('the local configuration of Git' + (f' and its hooks: {_some(hooks)}' if hooks else ''))
    lines.append("the factory's private records, .sdlc/ and .git/software-factory/")
    return lines


def _unpublished(project):
    """The branches with commits that no remote had when this checkout last saw it."""
    branches = [line.split(' ', 1)[1].removeprefix('refs/heads/') for line in project.references if ' refs/heads/' in line]
    counts = {name: _read(project.root, 'rev-list', '--count', f'refs/heads/{name}', '--not', '--remotes') for name in branches}
    return [f'{name} ({count} commits)' for name, count in counts.items() if count != '0']


# Work under way

def unfinished(project, leave):
    """The tickets to note as left behind, once the owner said that their work ends here."""
    try:
        found = signs.signs(project.root)
    except signs.Unreadable as reason:
        raise Refused(f'{reason}. It is not known whether work is under way there, so nothing is brought') from None
    if found['refused']:
        raise Refused(f"resolve this where it happened first, because it cannot be left: {'; '.join(found['refused'])}")
    seen = [*found['runs'], *(f"{ticket}: {'; '.join(entry['found'])}" for ticket, entry in found['tickets'].items())]
    if seen and not leave:
        shown = '\n  '.join(seen)
        raise Refused(f'{project.root} has work that is not finished:\n  {shown}\nFinish it there. Or, if you end it there and nobody goes on '
                      'with it, repeat this with --leave-runs: each ticket then waits in the factory for `factory ticket restart`')
    return found


# Moving it

def _bundle(project, container):
    """Send every branch and tag, and have the factory say which it got."""
    command = _command(container, STAGE, project.folder, _read(project.root, 'rev-parse', '--show-object-format'))
    with subprocess.Popen(['git', '-C', str(project.root), *signs.SAFE, 'bundle', 'create', '--quiet', '-', '--branches', '--tags'],
                          stdout=subprocess.PIPE, env=signs.environment()) as made:
        with subprocess.Popen(command, stdin=made.stdout, stdout=subprocess.PIPE) as received:
            made.stdout.close()
            try:
                listed, _ = received.communicate()
            except BaseException:
                made.terminate()
                received.terminate()
                raise
    if made.returncode or received.returncode:
        raise Refused('the history could not be copied; see the error above')
    if sorted(listed.decode(errors='surrogateescape').split('\n')[:-1]) != project.references:
        raise Refused('a branch or a tag moved while it was copied; repeat this once nobody works there')


def _archive(entries):
    """A tar of (name, path) files and links."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as archive:
        for name, path in entries:
            entry = tarfile.TarInfo(name)
            if path.is_symlink():
                entry.type, entry.linkname = tarfile.SYMTYPE, os.readlink(path)
                archive.addfile(entry)
            else:
                content = path.read_bytes()
                entry.size, entry.mode = len(content), stat.S_IMODE(path.stat().st_mode) & 0o777
                archive.addfile(entry, io.BytesIO(content))
    return data.getvalue()


def _factory_source():
    """What this checkout's installer needs to install the factory."""
    checkout = SOURCE.parent
    for base in ('src/bin', 'src/extensions', 'resources'):
        for folder, folders, names in os.walk(checkout / base):
            folders[:] = [name for name in folders if name not in ('node_modules', '__pycache__') and not name.startswith('.')]
            yield from ((str((Path(folder) / name).relative_to(checkout)), Path(folder) / name) for name in names)


def _left(container, project, found):
    for ticket, entry in found['tickets'].items():
        named = [part for name, tip in entry['branches'] for part in ('--branch', f'{name}={tip}')]
        _inside(container, LEAVE, project.folder, ticket, *named, '--found', '; '.join(entry['found'])[:2000])


def _fetch_origin(container, project):
    """Lines about the remote, as the factory sees it."""
    address = _setting(project.root, 'remote.origin.url')
    if not address:
        return ['it has no origin, so nothing can be pushed']
    reachable = _origin(address)
    if not reachable:
        return ["its origin is not HTTPS or GitHub, so the factory's login cannot use it, and it was not set"]
    try:
        default, *missing = _inside(container, ORIGIN, project.folder, reachable).splitlines()
    except Refused:
        return [f'origin is {reachable}, but the factory could not read it. The history is whole. Which branches it lacks, and which is '
                'its default branch, is not known: use `git fetch` and `git remote set-head origin --auto` there before a run starts']
    return [f'origin is {reachable}, whose default branch is {default.removeprefix("origin/")}',
            *(f'origin lacks {count} commits of {name}, which the lanes of the factory can push'
              for name, count in (line.rsplit(' ', 1) for line in missing))]


def bring(name, path, leave=False, project=None):
    project = project or inspect(path)
    found = unfinished(project, leave)
    installed = _installation(project)
    if found['tickets'] and installed.managed and RECOVERY not in installed.managed:
        raise Refused(f'the factory installed in {project.root} cannot hold a ticket that was left behind. Update it first, as the guide says '
                      f'for an update with a run open: resources/docs/recovery/upgrades.md')
    container, _ = factory_of(name)
    unpublished = _unpublished(project)
    print(f'It takes every branch and tag of {project.root}, with {project.branch} checked out'
          + (f'. Not on a remote when it was last seen: {_some(unpublished)}' if unpublished else ''))
    if installed.changed:
        print(f'Files of the installed factory that were changed here travel changed: {_some(installed.changed)}')
    print('\n'.join(['It does not take:', *(f'  {line}' for line in _stays(project, installed.managed))]), flush=True)
    try:
        _bundle(project, container)
        _inside(container, CHECKOUT, project.folder, project.branch)
        if installed.travels is None:
            _inside(container, INSTALL_FACTORY, project.folder, input=_archive(_factory_source()))
        else:
            _inside(container, UNPACK, project.folder, input=_archive(installed.travels))
        exclude = project.common / 'info/exclude'
        _inside(container, EXCLUDE, project.folder, input=exclude.read_bytes() if exclude.is_file() and not exclude.is_symlink() else b'')
        remote = _fetch_origin(container, project)
        _left(container, project, found)
        if signs.signs(project.root) != found or _references(project.root) != project.references:
            raise Refused(f'{project.root} changed while it was copied; repeat this once nobody works there')
        with _whole():
            _inside(container, PUBLISH, project.folder)
    except signs.Unreadable as reason:
        raise Refused(f'{reason}; nothing was brought') from None
    finally:
        with _whole():
            _inside(container, DISCARD, project.folder)
    fresh = ['the factory of this checkout was installed there; commit it or have Git ignore it'] if installed.travels is None else []
    print('\n'.join([f'{project.folder} is in {name}, at {WORK}/{project.folder}', *fresh, *remote, *(
        f'{ticket} was left behind; `factory ticket restart` lets it start again' for ticket in found['tickets'])]), flush=True)
    return dependencies(name, container, project)


def dependencies(name, container, project):
    """Install what the lock file names, at the project's final place. The project stays if it fails."""
    place = f'{WORK}/{project.folder}'
    if 'package.json' not in project.files:
        return 'It declares no dependencies that are installed here'
    try:
        _, manager, version, _ = toolchain.declared(project.files)
    except Refused as reason:
        return f'Its dependencies are not installed: {reason}'
    if not manager or not set(project.files) & set(toolchain.LOCKS):
        return 'Its dependencies are not installed: it has no lock file'
    has = _inside(container, 'cd / && "$1" --version || true', manager).strip()
    if not has or version and has != version:
        return (f'Its dependencies are not installed: it uses {manager} {version or ""}'.rstrip()
                + f', and this factory has {f"{manager} {has}" if has else "none"}')
    step = toolchain.INSTALL[manager]
    try:
        failed = subprocess.run(_command(container, 'cd "$1" && exec sh -c "$2"', place, step), stdin=subprocess.DEVNULL,
                                stdout=sys.stderr).returncode
    except Interrupted:
        failed = True
    if failed:
        raise Refused(f"{project.folder} is in {name}, without its dependencies. Repeat that step with `factory-sandbox attach {name} -- "
                      f"sh -c 'cd {place} && {step}'`")
    return f'Its dependencies are installed with {step}'
