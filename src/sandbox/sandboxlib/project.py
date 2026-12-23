"""Bringing a project of this machine into a factory. It only reads the checkout, and runs nothing of it (ADR-047)."""
import contextlib
import fcntl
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
import tempfile
from types import SimpleNamespace

from . import records, signs, toolchain
from .host import INTERRUPTIONS, SOURCE, Interrupted, Refused, factory_of, run, state_folder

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
# With the modes as they are here, which the installer compares before an update.
UNPACK = f'cd {WORK}/".bring-$1/project" && tar -xpf -'
EXCLUDE = f'''set -e
cd {WORK}/".bring-$1/project"
cat >> .git/info/exclude
printf '\n' >> .git/info/exclude
git check-ignore -q .sdlc/orchestrations/run || printf '/.sdlc/\n' >> .git/info/exclude
if ! git check-ignore -q .sdlc/orchestrations/run; then echo 'the project keeps .sdlc/ in Git, where the records of runs go' >&2; exit 1; fi
'''
INSTALL_FACTORY = f'''set -e
cd {WORK}/".bring-$1"
mkdir source
tar -xpf - -C source
source/src/bin/install-software-factory install project --source source >&2
rm -rf source
'''
ORIGIN = f'''set -e
cd {WORK}/".bring-$1/project"
git remote add origin "$2"
GIT_TERMINAL_PROMPT=0 timeout 600 git fetch -q origin >&2
GIT_TERMINAL_PROMPT=0 timeout 60 git remote set-head origin --auto > /dev/null
git symbolic-ref --short refs/remotes/origin/HEAD
git for-each-ref --format='%(refname:lstrip=2)' refs/heads | while read -r branch; do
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
def _alone():
    """One project at a time: two commands for the same folder would work in the same place there."""
    with (state_folder() / 'bring.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('another project is being brought from this machine; repeat this when that has ended') from None
        yield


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


def _place(root):
    """The branch that is checked out, None if none is, and its commit."""
    # `--short` would add to the name of a branch that is also a tag's.
    return (_read(root, 'symbolic-ref', '--quiet', 'HEAD', check=False).removeprefix('refs/heads/'),
            _read(root, 'rev-parse', '--verify', '--quiet', 'HEAD', check=False))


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
    branch, head = _place(root)
    if not branch or not head:
        raise Refused(f'{root} has no branch with a commit checked out; check one out first')
    folder = root.name
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9._-]*', folder):
        raise Refused(f'{ascii(folder)} cannot be the name of the folder in the factory: use letters, digits, dots, hyphens and underscores')
    top = _listed(root, 'ls-tree', '-z', '--name-only', head)
    text = ('package.json', '.nvmrc', '.node-version')
    files = {name: _read(root, 'cat-file', 'blob', f'{head}:{name}') if name in text else '' for name in top if name in text or name in toolchain.LOCKS}
    return SimpleNamespace(root=root, folder=folder, branch=branch, head=head, files=files, references=_references(root),
                           common=Path(_read(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')))


def _require_same(project):
    """Refuse a checkout that moved since inspect() saw it: what was read of it, and any image made for it, is of that commit."""
    if (_place(project.root), _references(project.root)) != ((project.branch, project.head), project.references):
        raise Refused(f'{project.root} changed while it was brought: another branch or commit is there now. Repeat this once nobody works there')


def _installer():
    return SimpleNamespace(**runpy.run_path(str(SOURCE / 'bin/install-software-factory')))


def _committed(project):
    """The files of the commit that travels: name to (mode, object)."""
    listed = (line.split('\t', 1) for line in _listed(project.root, 'ls-tree', '-r', '-z', project.head))
    return {name: (kind.split()[0], kind.split()[2]) for kind, name in listed}


def _installation(project):
    """The installed factory: what is sent of it as (name, path or bytes, mode), its files changed since, and all it manages.

    Sent are the files that the commit lacks. One that it has goes too when only its mode would be lost: Git keeps one bit of it.
    """
    installer, root = _installer(), project.root
    if not os.path.lexists(root / '.software-factory'):
        return SimpleNamespace(travels=None, changed=[], managed=set(), sent=set())
    tracked = _committed(project)
    damaged = f'the factory installed in {root} is damaged: {{}}. Repair it there first ({UPDATE_GUIDE})'
    try:
        manifest = installer.load_manifest(root)
        path = root / installer.MANIFEST
        if installer.MANIFEST in tracked and path.read_bytes() != signs.git(root, 'cat-file', 'blob', f'{project.head}:{installer.MANIFEST}'):
            raise Refused(damaged.format('its manifest is not the committed one'))
        travels, changed = [] if installer.MANIFEST in tracked else [(installer.MANIFEST, path, None)], []
        both = [name for name, entry in sorted(manifest['files'].items()) if name in tracked and 'target' not in entry]
        for name, content in zip(both, signs.contents(root, [tracked[name][1] for name in both])):
            entry = manifest['files'][name]
            if installer.digest(content) != entry['sha256']:
                changed.append(name)
            elif entry['mode'] != int(tracked[name][0][-3:], 8) and bool(entry['mode'] & 0o100) == tracked[name][0].endswith('755'):
                travels.append((name, content, entry['mode']))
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
            travels.append((name, path, None))
    except (installer.InstallError, signs.Unreadable, OSError, ValueError) as reason:
        raise Refused(damaged.format(reason)) from None
    managed = {installer.MANIFEST, *manifest['files']}
    return SimpleNamespace(travels=travels, changed=changed, managed=managed, sent=managed - set(tracked))


def _some(names):
    names = [ascii(str(name))[1:-1] for name in names]
    return ', '.join(names[:NAMES]) + (f' and {len(names) - NAMES} more' if len(names) > NAMES else '')


def _stays(project, sent):
    """Lines about what does not travel, by name and without contents. sent are the installed files that go apart from Git."""
    lines = []
    for tree in signs.worktrees(project.root):
        own = sent if tree == project.root else set()
        listed = _listed(tree, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all', '--ignore-submodules=all')
        changed = [line[3:] for line in listed if not line[3:].startswith('.sdlc/')
                   and line[3:] not in own]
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
        shared = sorted({name.split('/')[0] for name in own})  # Where the factory's files travel and others may not.
        left = [name for name in _listed(tree, *ignored, '--directory') if name.split('/')[0] not in ('.sdlc', *shared)]
        left += [name for name in _listed(tree, *ignored, '--', *shared) if name not in own] if shared else []
        if left:  # Files first: a folder is seldom one that somebody has to copy.
            lines.append(f'ignored files and folders in {tree}: {_some(sorted(left, key=lambda name: (name.endswith("/"), name)))}')
    stashes = _read(project.root, 'rev-list', '--walk-reflogs', '--count', 'refs/stash', '--', check=False)
    if stashes not in ('', '0'):
        lines.append(f'{stashes} stashes')
    others = [name for name in _read(project.root, 'for-each-ref', '--format=%(refname)').splitlines()
              if not name.startswith(('refs/heads/', 'refs/tags/', 'refs/remotes/')) and name != 'refs/stash']
    if others:
        lines.append(f'references that are no branch and no tag, such as notes: {_some(others)}')
    modules = [name for name, (mode, _) in _committed(project).items() if mode == '160000']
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
        found = signs.signs(project.root, **records.readers())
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
    names = tempfile.TemporaryFile()  # Their full names: with `--branches --tags` Git leaves out a branch and a tag of the same name.
    names.write(''.join(f'{line.split(" ", 1)[1]}\n' for line in project.references).encode(errors='surrogateescape'))
    names.seek(0)
    with names, subprocess.Popen(['git', '-C', str(project.root), *signs.SAFE, 'bundle', 'create', '--quiet', '-', '--stdin'],
                                 stdin=names, stdout=subprocess.PIPE, env=signs.environment()) as made:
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
        raise Refused('a branch or a tag moved while it was brought. Repeat this once nobody works there')


def _archive(entries):
    """A tar of files and links, each given as its name, its path or bytes, and its mode if that is not the one it has here."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as archive:
        for name, source, mode in entries:
            entry = tarfile.TarInfo(name)
            if isinstance(source, Path) and source.is_symlink():
                entry.type, entry.linkname = tarfile.SYMTYPE, os.readlink(source)
                archive.addfile(entry)
            else:
                content = source.read_bytes() if isinstance(source, Path) else source
                entry.size, entry.mode = len(content), mode or stat.S_IMODE(source.stat().st_mode) & 0o777
                archive.addfile(entry, io.BytesIO(content))
    return data.getvalue()


def _factory_source():
    """What this checkout's installer needs to install the factory: only files that Git tracks here, so nothing private goes along."""
    checkout = SOURCE.parent
    for name in _listed(checkout, 'ls-files', '-z', '--', 'src/bin', 'src/extensions', 'resources'):
        if os.path.lexists(checkout / name):
            yield name, checkout / name, None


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


def ready(project, leave):
    """What the project itself can refuse, asked before anything is made: its unfinished work and its installed factory."""
    _require_same(project)
    found = unfinished(project, leave)
    installed = _installation(project)
    if found['tickets'] and installed.managed and RECOVERY not in installed.managed:
        raise Refused(f'the factory installed in {project.root} cannot hold a ticket that was left behind. Update it first, as the guide says '
                      f'for an update with a run open: resources/docs/recovery/upgrades.md')
    return found, installed


def bring(name, project, leave=False):
    """Bring a project as inspect() saw it. One that changed since is refused."""
    with _alone():
        container = _move(name, project, *ready(project, leave))
    return dependencies(name, container, project)


def _move(name, project, found, installed):
    container, _ = factory_of(name)
    unpublished = _unpublished(project)
    print(f'It takes every branch and tag of {project.root}, with {project.branch} checked out'
          + (f'. Not on a remote when it was last seen: {_some(unpublished)}' if unpublished else ''))
    if installed.changed:
        print(f'Files of the installed factory that were changed here travel changed: {_some(installed.changed)}')
    print('\n'.join(['It does not take:', *(f'  {line}' for line in _stays(project, installed.sent))]), flush=True)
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
        if signs.signs(project.root, **records.readers()) != found:
            raise Refused(f'the work under way in {project.root} changed while it was brought. Repeat this once nobody works there')
        _require_same(project)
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
    return container


def dependencies(name, container, project):
    """Install what the lock file names, at the project's final place. The project stays if it fails."""
    place = f'{WORK}/{project.folder}'
    if 'package.json' not in project.files:
        return 'It declares no dependencies that are installed here'
    try:
        asked, manager, version, _ = toolchain.declared(project.files)
    except Refused as reason:
        return f'Its dependencies are not installed: {reason}'
    if not manager or not set(project.files) & set(toolchain.LOCKS):
        return 'Its dependencies are not installed: it has no lock file'
    node, has = _inside(container, 'cd /; node --version || echo none; "$1" --version || echo none', manager).split()[:2]
    for tool, wanted, there in (('node', asked, node.removeprefix('v')), (manager, version, has)):
        if there == 'none' or wanted and there != wanted and not (tool == 'node' and there.startswith(f'{wanted}.')):
            return (f'Its dependencies are not installed: it uses {tool} {wanted or ""}'.rstrip()
                    + f', and this factory has {there}. `factory-sandbox image --project` builds an image that has it, for a new factory')
    step = toolchain.INSTALL[manager]
    try:
        failed = subprocess.run(_command(container, 'cd "$1" && exec sh -c "$2"', place, step), stdin=subprocess.DEVNULL,
                                stdout=sys.stderr).returncode
    except Interrupted:
        failed = True
    if failed:
        raise Refused(f"{project.folder} is in {name}, without its dependencies. An interrupted step can go on there; this repeats it once that "
                      f"has ended: `factory-sandbox attach {name} -- flock {LOCK} sh -c 'cd {place} && {step}'`")
    return f'Its dependencies are installed with {step}'
