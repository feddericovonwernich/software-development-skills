"""The image of a project, from the versions it declares (src/sandbox/sandboxlib/toolchain.py, ADR-047)."""
import base64
import hashlib
import io
import json
import sys
import tarfile
import unittest
from unittest.mock import patch

from support import ROOT

sys.path.insert(0, str(ROOT / 'src/sandbox'))
from sandboxlib import toolchain
from sandboxlib.host import Refused


def packed(**package):
    data, content = io.BytesIO(), json.dumps(package).encode()
    with tarfile.open(fileobj=data, mode='w:gz') as archive:
        entry = tarfile.TarInfo('package/package.json')
        entry.size = len(content)
        archive.addfile(entry, io.BytesIO(content))
    return data.getvalue()


PNPM = packed(bin=dict(pnpm='bin/pnpm.cjs'))
NODES = {'24.14.1': '11.9.0', '24.9.0': '11.6.0', '26.1.0': '12.0.0'}


class ToolchainTest(unittest.TestCase):
    def setUp(self):
        self.web = {'https://nodejs.org/dist/index.json': json.dumps([dict(version=f'v{one}', npm=npm) for one, npm in NODES.items()]).encode(),
                    'https://registry.npmjs.org/pnpm/10.4.1': self.registered(PNPM),
                    'https://registry.npmjs.org/pnpm/-/pnpm-10.4.1.tgz': PNPM}
        for one in NODES:
            name = f'node-v{one}-linux-x64.tar.gz'
            self.web[f'https://nodejs.org/dist/v{one}/{name}'] = one.encode()
            self.web[f'https://nodejs.org/dist/v{one}/SHASUMS256.txt'] = f'{hashlib.sha256(one.encode()).hexdigest()}  {name}\n'.encode()
        self.calls, self.built = [], None
        self.enterContext(patch.object(toolchain, 'fetch', self.fetch))
        self.enterContext(patch.object(toolchain, 'run', self.docker))

    @staticmethod
    def registered(archive):
        digest = base64.b64encode(hashlib.sha512(archive).digest()).decode()
        return json.dumps(dict(dist=dict(integrity=f'sha512-{digest}', tarball='https://elsewhere.example/pnpm.tgz'))).encode()

    def fetch(self, address):
        if address not in self.web:
            raise Refused(f'{address} could not be downloaded')
        return self.web[address]

    def docker(self, *args, input=None):
        self.calls.append(args)
        if args[1] == 'build':
            with tarfile.open(fileobj=io.BytesIO(input)) as archive:
                self.built = {one.name: archive.extractfile(one).read() for one in archive}
        return ''

    def image(self, package=None, **files):
        given = {name.replace('_', '.', 1) if name.startswith('_') else name: text for name, text in files.items()}
        return toolchain.image('base:1', {**given, **({'package.json': json.dumps(package)} if package is not None else {})})

    def refused(self, reason, package=None, **files):
        with self.assertRaisesRegex(Refused, reason):
            self.image(package, **files)
        self.assertIsNone(self.built)

    def test_the_declared_versions_are_checked_and_built(self):
        tag, tools = self.image(dict(packageManager='pnpm@10.4.1'), _nvmrc='v24.14.1\n', **{'pnpm-lock.yaml': ''})
        self.assertEqual(tools, 'Node 24.14.1 and pnpm 10.4.1')
        recipe = self.built['Dockerfile'].decode()
        for part in ('FROM base:1', 'libatomic1', 'test "$(node --version)" = v24.14.1', '/opt/pnpm/package/bin/pnpm.cjs', 'pnpm --version)" = 10.4.1'):
            self.assertIn(part, recipe)
        self.assertEqual((self.built['node.tar.gz'], self.built['pnpm.tgz']), (b'24.14.1', PNPM))
        self.assertNotIn('elsewhere', recipe)
        self.assertEqual(self.image(dict(packageManager='pnpm@10.4.1'), _nvmrc='24.14.1', **{'pnpm-lock.yaml': ''})[0], tag)
        self.assertNotEqual(self.image(dict(packageManager='pnpm@10.4.1'), _nvmrc='26', **{'pnpm-lock.yaml': ''})[0], tag)

    def test_a_major_or_a_minor_is_resolved_and_shown(self):
        for asked, found in (('24', '24.14.1'), ('v24.9', '24.9.0'), ('26.1.0', '26.1.0')):
            with self.subTest(asked=asked):
                self.assertEqual(self.image(dict(engines=dict(node=asked)))[1], f'Node {found} and no package manager')
        for locks in (['package-lock.json'], ['npm-shrinkwrap.json'], ['package-lock.json', 'npm-shrinkwrap.json']):
            self.assertIn('npm 11.9.0', self.image(dict(), _nvmrc='24', **{name: '' for name in locks})[1])
        self.assertIn('npm 11.9.0', self.image(dict(packageManager='npm@11.9.0'), _nvmrc='24', **{'package-lock.json': ''})[1])

    def test_a_hash_of_the_project_is_checked_too(self):
        for kind in ('sha512', 'sha224'):
            digest = hashlib.new(kind, PNPM).hexdigest()
            self.image(dict(packageManager=f'pnpm@10.4.1+{kind}.{digest}'), _nvmrc='24')
            self.built = None
            self.refused('whose hash packageManager declares', dict(packageManager=f'pnpm@10.4.1+{kind}.{"0" * len(digest)}'), _nvmrc='24')

    def test_what_it_does_not_know_is_refused_by_name(self):
        pnpm = dict(packageManager='pnpm@10.4.1')
        for reason, package, files in (
                ('declares no version of Node', None, {}), ('declares no version', dict(), {}), ("Node 'lts/\\*'", dict(), dict(_nvmrc='lts/*')),
                ("Node '>=24'", dict(engines=dict(node='>=24')), {}), ('has no release 99', dict(), dict(_nvmrc='99')),
                ("is 'yarn@4.0.0'", dict(packageManager='yarn@4.0.0'), dict(_nvmrc='24')), ("is 'bun@1.2.0'", dict(packageManager='bun@1.2.0'), dict(_nvmrc='24')),
                ("is 'pnpm@10'", dict(packageManager='pnpm@10'), dict(_nvmrc='24')), ("is 'pnpm@https", dict(packageManager='pnpm@https://x/y.tgz'), dict(_nvmrc='24')),
                ('sha1 with', dict(packageManager='pnpm@10.4.1+sha1.' + 'a' * 40), dict(_nvmrc='24')), ('with 10 digits', dict(packageManager='pnpm@10.4.1+sha512.' + 'a' * 10), dict(_nvmrc='24')),
                ('asks for npm 9.0.0', dict(packageManager='npm@9.0.0'), dict(_nvmrc='24')), ('gives npm a hash', dict(packageManager='npm@11.9.0+sha256.' + 'a' * 64), dict(_nvmrc='24')),
                ('lock file of npm and of pnpm', dict(), {'_nvmrc': '24', 'package-lock.json': '', 'pnpm-lock.yaml': ''}), ('lock file of yarn', dict(), {'_nvmrc': '24', 'yarn.lock': ''}),
                ('only lock file is of npm', pnpm, {'_nvmrc': '24', 'package-lock.json': ''}), ('could not be downloaded', dict(packageManager='pnpm@9.9.9'), dict(_nvmrc='24'))):
            with self.subTest(reason=reason):
                self.refused(reason if reason != 'could not be downloaded' else 'could not be downloaded', package, **files)
        with self.assertRaisesRegex(Refused, 'different versions'):
            toolchain.declared({'.nvmrc': '24', '.node-version': '26'})
        with self.assertRaisesRegex(Refused, 'not JSON'):
            toolchain.declared({'package.json': '{', '.nvmrc': '24'})

    def test_a_file_that_its_publisher_does_not_name_never_reaches_a_build(self):
        good = dict(self.web)
        for address, content, reason in (
                ('https://nodejs.org/dist/v24.14.1/node-v24.14.1-linux-x64.tar.gz', b'other', 'not the file that its list'),
                ('https://nodejs.org/dist/v24.14.1/SHASUMS256.txt', b'', 'in its list of checksums'), ('https://nodejs.org/dist/index.json', b'<html>', 'nothing usable'),
                ('https://registry.npmjs.org/pnpm/-/pnpm-10.4.1.tgz', packed(bin=dict(pnpm='x.js')), 'not the file that the npm registry'),
                ('https://registry.npmjs.org/pnpm/10.4.1', b'{"dist": {"integrity": "sha1-x"}}', 'no usable checksum')):
            with self.subTest(address=address):
                self.web = {**good, address: content}
                self.refused(reason, dict(packageManager='pnpm@10.4.1'), _nvmrc='24')
        for npm in ('11', '1.2.3\nRUN true', None):
            self.web = {**good, 'https://nodejs.org/dist/index.json': json.dumps([dict(version='v24.14.1', npm=npm)]).encode()}
            with self.subTest(npm=npm):
                self.refused('which npm Node 24.14.1 brings', dict(), **{'_nvmrc': '24', 'package-lock.json': ''})
        for program in ('../../bin/sh', '/bin/sh', 'a b.js', '$(id).js'):
            archive = packed(bin=dict(pnpm=program))
            self.web = {**good, 'https://registry.npmjs.org/pnpm/10.4.1': self.registered(archive), 'https://registry.npmjs.org/pnpm/-/pnpm-10.4.1.tgz': archive}
            with self.subTest(program=program):
                self.refused('where its program is', dict(packageManager='pnpm@10.4.1'), _nvmrc='24')


class DownloadTest(unittest.TestCase):
    def test_only_the_two_publishers_are_asked_also_after_a_redirection(self):
        for address in ('https://nodejs.org.example/x', 'http://nodejs.org/x', 'file:///etc/passwd'):
            with self.assertRaisesRegex(Refused, 'not an address of'):
                toolchain.fetch(address)
        request = toolchain.urllib.request.Request('https://nodejs.org/dist/index.json')
        follow = toolchain._Within().redirect_request
        with self.assertRaisesRegex(Refused, 'sends elsewhere'):
            follow(request, None, 302, 'Found', {}, 'https://elsewhere.example/x')
        self.assertEqual(follow(request, None, 302, 'Found', {}, 'https://nodejs.org/y').full_url, 'https://nodejs.org/y')


if __name__ == '__main__':
    unittest.main()
