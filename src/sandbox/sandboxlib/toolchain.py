"""The image of a project: the factory's, with the Node and the package manager that the project declares (ADR-047).

A project supplies versions, and nothing else: no address, no instruction. This machine downloads each file from its
publisher and checks it before a build can see it.
"""
import base64
import hashlib
import io
import json
import re
import tarfile
import urllib.error
import urllib.parse
import urllib.request

from .host import LABEL, Refused, run

ORIGINS = ('https://nodejs.org/', 'https://registry.npmjs.org/')
IMAGE = 'software-factory-project'
EXACT = r'(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)'
LOCKS = {'package-lock.json': 'npm', 'npm-shrinkwrap.json': 'npm', 'pnpm-lock.yaml': 'pnpm', 'yarn.lock': 'yarn', 'bun.lock': 'bun',
         'bun.lockb': 'bun'}
HASHES = {'sha224': 56, 'sha256': 64, 'sha384': 96, 'sha512': 128}  # Their length as hexadecimal digits, as Corepack writes them.
INSTALL = {'pnpm': 'pnpm install --frozen-lockfile', 'npm': 'npm ci'}
BY_HAND = 'or build an image by hand and pass it with --image (handbook/containers.md)'
RECIPE = '''FROM {base}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libatomic1 \\
    && rm -rf /var/lib/apt/lists/*
ADD node.tar.gz /opt/
RUN ln -s /opt/node-v{node}-linux-x64/bin/node /opt/node-v{node}-linux-x64/bin/npm /opt/node-v{node}-linux-x64/bin/npx /usr/local/bin/ \\
    && test "$(node --version)" = v{node}
'''
PNPM = '''ADD pnpm.tgz /opt/pnpm/
RUN chmod -R a+rX /opt/pnpm && chmod 755 /opt/pnpm/package/{program} && ln -s /opt/pnpm/package/{program} /usr/local/bin/pnpm
'''
LAST = 'RUN test "$(cd / && {name} --version)" = {version}\n'


class _Within(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, answer, code, message, headers, address):
        if not address.startswith(ORIGINS):
            raise Refused(f'{request.full_url} sends elsewhere, to {ascii(address)}')
        return super().redirect_request(request, answer, code, message, headers, address)


def fetch(address):
    """The bytes at an address of the two publishers. This machine's proxies are used, as for everything it downloads."""
    if not address.startswith(ORIGINS):
        raise Refused(f'{address} is not an address of nodejs.org or of the npm registry')
    try:
        with urllib.request.build_opener(_Within).open(address, timeout=60) as answer:
            return answer.read()
    except (urllib.error.URLError, OSError) as reason:
        raise Refused(f'{address} could not be downloaded: {reason}') from None


# What a project declares

def _object(value):
    return value if isinstance(value, dict) else {}


def declared(files):
    """The Node, the manager and its hash that a commit declares; files are the texts of its top level, None for one without text.

    Returns (node, manager name or None, its exact version or None, hash or None).
    """
    try:
        package = json.loads(files['package.json']) if files.get('package.json') else {}
    except ValueError:
        raise Refused('package.json is not JSON') from None
    if not isinstance(package, dict):
        raise Refused('package.json is not an object')
    asked = {name: files[name].strip() for name in ('.nvmrc', '.node-version') if files.get(name)}
    if len({value.removeprefix('v') for value in asked.values()}) > 1:
        raise Refused(f'.nvmrc and .node-version ask for different versions of Node: {", ".join(map(ascii, asked.values()))}')
    where, node = next(iter(asked.items()), ('engines.node', _object(package.get('engines')).get('node')))
    if not node:
        raise Refused(f'the project declares no version of Node. Write it in .nvmrc and commit it, {BY_HAND}')
    if not re.fullmatch(rf'v?(?:{EXACT}|[0-9]+(?:\.[0-9]+)?)', str(node)):
        raise Refused(f'{where} asks for Node {ascii(node)}. Only an exact version, a major, or major and minor can be resolved. '
                      f'Write one in .nvmrc and commit it, {BY_HAND}')
    return (str(node).removeprefix('v'), *_manager(package, files))


def _manager(package, files):
    given, locks = package.get('packageManager'), sorted({LOCKS[name] for name in LOCKS if name in files})
    if given is None:
        if len(locks) > 1 or locks and locks != ['npm']:
            raise Refused(f'the project has a lock file of {" and of ".join(locks)} and does not say which manager and version it uses. '
                          f'Declare it as packageManager in package.json, {BY_HAND}')
        return ('npm' if locks else None), None, None
    found = re.fullmatch(rf'(pnpm|npm)@({EXACT})(?:\+(sha[0-9]+)\.([0-9a-f]+))?', str(given))
    if not found:
        raise Refused(f'packageManager is {ascii(given)}. Only pnpm and the npm of the declared Node, at an exact version, are known here; '
                      f'change it, {BY_HAND}')
    name, version, kind, digest = found.groups()
    if kind and len(digest) != HASHES.get(kind):
        raise Refused(f'packageManager has a hash that cannot be checked: {kind} with {len(digest)} digits. It takes a SHA-2 hash')
    if name == 'npm' and kind:
        raise Refused(f'packageManager gives npm a hash, and the npm used here comes inside Node. Remove the hash, {BY_HAND}')
    if locks and name not in locks:
        raise Refused(f'packageManager says {name}, and the only lock file is of {" and of ".join(locks)}; the two must agree')
    return name, version, (kind, digest) if kind else None


# Resolving and checking it

def _node(asked):
    """The exact version of Node, its npm, and its archive for this architecture, checked against the release's own list."""
    try:
        releases = {one['version'].removeprefix('v'): one for one in json.loads(fetch('https://nodejs.org/dist/index.json'))}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refused('the list of releases of nodejs.org says nothing usable') from None
    matching = [version for version in releases if re.fullmatch(EXACT, version) and (version == asked or version.startswith(f'{asked}.'))]
    if not matching:
        raise Refused(f'nodejs.org has no release {asked}')
    version = max(matching, key=lambda one: tuple(map(int, one.split('.'))))
    name = f'node-v{version}-linux-x64.tar.gz'
    checksums = fetch(f'https://nodejs.org/dist/v{version}/SHASUMS256.txt').decode(errors='replace')
    listed = re.findall(rf'(?m)^([0-9a-f]{{64}})  {re.escape(name)}$', checksums)
    if len(listed) != 1:
        raise Refused(f'Node {version} has no {name} in its list of checksums')
    archive = fetch(f'https://nodejs.org/dist/v{version}/{name}')
    if hashlib.sha256(archive).hexdigest() != listed[0]:
        raise Refused(f'{name} is not the file that its list of checksums names')
    npm = str(releases[version].get('npm'))
    if not re.fullmatch(EXACT, npm):
        raise Refused(f'the list of releases of nodejs.org does not say which npm Node {version} brings')
    return version, npm, archive


def _pnpm(version, declared_hash):
    """The archive of a pnpm, checked against the registry and the project's own hash, and its program."""
    try:
        listed = json.loads(fetch(f'https://registry.npmjs.org/pnpm/{version}'))['dist']['integrity']
        wanted = [base64.b64decode(one.removeprefix('sha512-'), validate=True) for one in listed.split() if one.startswith('sha512-')]
    except (ValueError, KeyError, TypeError, AttributeError):
        wanted = []
    if len(wanted) != 1:
        raise Refused(f'the npm registry has no usable checksum of pnpm {version}')
    archive = fetch(f'https://registry.npmjs.org/pnpm/-/pnpm-{version}.tgz')
    if hashlib.sha512(archive).digest() != wanted[0]:
        raise Refused(f'pnpm {version} is not the file that the npm registry names')
    if declared_hash and hashlib.new(declared_hash[0], archive).hexdigest() != declared_hash[1]:
        raise Refused(f'pnpm {version} is not the file whose hash packageManager declares')
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as opened:
            program = json.load(opened.extractfile('package/package.json'))['bin']['pnpm'].removeprefix('./')
    except (tarfile.TarError, OSError, ValueError, KeyError, TypeError, AttributeError):
        program = ''
    if not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*\.[a-z]+', program):
        raise Refused(f'pnpm {version} does not say where its program is')
    return archive, program


def _context(files):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as archive:
        for name, content in files.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(content), 0o644
            archive.addfile(entry, io.BytesIO(content))
    return data.getvalue()


def image(base, files):
    """Build the project's image from this checkout's, unless this machine has it. Returns its name and what it has."""
    asked, manager, version, declared_hash = declared(files)
    node, npm, archive = _node(asked)
    if manager == 'npm' and version and version != npm:
        raise Refused(f'packageManager asks for npm {version}, and Node {node} brings npm {npm}. Declare that one, {BY_HAND}')
    context = {'node.tar.gz': archive}
    recipe = RECIPE.format(base=base, node=node)
    if manager == 'pnpm':
        context['pnpm.tgz'], program = _pnpm(version, declared_hash)
        recipe += PNPM.format(program=program)
    if manager:
        recipe += LAST.format(name=manager, version=version or npm)
    digest = hashlib.sha256(json.dumps([recipe, *(hashlib.sha256(content).hexdigest() for content in context.values())]).encode()).hexdigest()[:16]
    tag, label = f'{IMAGE}:{digest}', f'{LABEL}-project-image={digest}'
    if not run('docker', 'image', 'ls', '--quiet', '--filter', f'label={label}', tag).strip():
        run('docker', 'build', '--label', label, '--tag', tag, '-', input=_context({'Dockerfile': recipe.encode(), **context}))
    return tag, f'Node {node}' + (f' and {manager} {version or npm}' if manager else ' and no package manager')
