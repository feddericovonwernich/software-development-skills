"""Installations of a source snapshot into a project, and the source layouts the installer reads."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from support import ROOT


REPO = ROOT
SKILL = Path('skills/software-development/software-factory-orchestrator/SKILL.md')
REMOVED_SKILL = Path('skills/software-development/development-log-maintenance/SKILL.md')
POLICY = Path('obsidian-vault/tickets-system/REQUIREMENTS-CONSTITUTION.md')
# Where the source keeps what installations receive, by installed path. Earlier sources kept the
# installed layout; the installer still reads it.
SOURCES = {'bin/factory-models.json': 'resources/factory-models.json', 'bin': 'src/bin',
           'extensions': 'src/extensions', 'deploy': 'resources/deploy', 'docs': 'resources/docs',
           'obsidian-vault': 'resources/obsidian-vault', 'skills': 'resources/skills'}


def source_path(installed):
    """The source path of a file installed at .software-factory/<installed>, or at the project root for the vault."""
    installed = Path(installed).as_posix()
    for runtime, source in SOURCES.items():
        if installed == runtime or installed.startswith(runtime + '/'):
            return Path(source + installed[len(runtime):])
    return Path(installed)


def start_factory(launcher, home, *args, cwd=None, env=None, without=(), damaged=None):
    """Run a start-software-factory against stubbed tools under `home`; its result and the Herdr calls it made.

    `without` names the credential files its state directory lacks; `damaged` replaces a text of telemetry.env by another.
    """
    home = Path(home)
    state = home / 'state'
    config_dir = state / 'software-factory'
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / 'langfuse.env').write_text(
        "LANGFUSE_INIT_PROJECT_PUBLIC_KEY='pub'\n"
        "LANGFUSE_INIT_PROJECT_SECRET_KEY='sec'\n"
    )
    (config_dir / 'telemetry.env').write_text(
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT='http://localhost:3037/api/public/otel/v1/traces'\n"
        "OTEL_EXPORTER_OTLP_TRACES_HEADERS='Authorization=Basic%20cHViOnNlYw==,x-langfuse-ingestion-version=4'\n"
        "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL='http/protobuf'\n"
        "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT='full'\n"
        "OTEL_LOGS_EXPORTER='none'\n"
        "OTEL_METRICS_EXPORTER='none'\n"
    )
    if damaged:
        telemetry = config_dir / 'telemetry.env'
        telemetry.write_text(telemetry.read_text().replace(*damaged))
    for name in without:
        (config_dir / name).unlink()
    for path in config_dir.iterdir():
        path.chmod(0o600)
    log = home / 'herdr.log'
    stub_bin = home / 'stub bin'
    stub_bin.mkdir(exist_ok=True)
    log.unlink(missing_ok=True)
    for name, body in {
        # Langfuse's database answers that the keys exist; everything else succeeds in silence.
        'docker': f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{home}/docker.log"\ncase "$*" in *" psql "*) echo software-factory ;; esac\n',
        # Both harnesses' programs: the shipped map runs every Reviewer A on Claude Code (ADR-034), and the stubs
        # shadow any real one, so the test never depends on what the runner has installed.
        'omp': '#!/bin/sh\nexit 0\n',
        'claude': '#!/bin/sh\nexit 0\n',
        'bun': '#!/bin/sh\nexit 0\n',
        # A proxy of the caller's must not receive the credentials.
        'curl': '#!/bin/sh\ncase "$*" in *"--noproxy * "*) printf \'{"data": [{"id": "%s"}]}\' "$LANGFUSE_PROJECT" ;; *) echo "{}" ;; esac\n',
        'flock': '#!/bin/sh\nexit 0\n',
        'openssl': '#!/bin/sh\nprintf "%s" 0123456789abcdef0123456789abcdef\n',
        # Reads its input, as jq does (no SIGPIPE race), and answers the plain paths the launcher asks for.
        'jq': '#!/bin/sh\nexec python3 -c \'import json, sys\nvalue = json.load(sys.stdin)\n'
              'for key in sys.argv[1].replace("[0]", ".0").strip(".").split("."):\n'
              '    value = value.get(key) if isinstance(value, dict) else value[0] if isinstance(value, list) and value else None\n'
              'sys.stdout.write("" if value is None else str(value))\nsys.exit(value is None)\n\' "$2"\n',
        'herdr': f'''#!/bin/sh
printf '%s\n' "$*" >> "{log}"
env | sed -n 's/=inherited-secret$//p' >> "{home}/herdr.env"
case "$1 $2" in
  "server ") [ ! -e /proc/$$/fd/9 ] || echo 'server holds the launch lock' >> "{log}"; : > "{home}/herdr.up" ;;
  "workspace list") [ -z "$HERDR_STOPPED" ] || [ -e "{home}/herdr.up" ] || exit 1 ;;
  "workspace create") printf '%s\n' '{{"result":{{"root_pane":{{"pane_id":"test:pane"}}}}}}' ;;
  "agent get") exit 1 ;;
esac
exit 0
''',
    }.items():
        script = stub_bin / name
        script.write_text(body)
        script.chmod(0o755)
    result = subprocess.run(
        [str(launcher), *map(str, args)], stdin=subprocess.DEVNULL, cwd=cwd, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, timeout=30,
        env={**os.environ, 'HOME': str(home), 'XDG_STATE_HOME': str(state),
             'PATH': str(stub_bin) + os.pathsep + os.environ['PATH'], **(env or {})},
    )
    return result, log.read_text().splitlines() if log.exists() else []


class InstallFixture(unittest.TestCase):
    """A copy of the source and an empty project to install it into, with spaces in both paths."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='factory test ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source snapshot'
        shutil.copytree(REPO, self.source, ignore=shutil.ignore_patterns(
            '.git', 'node_modules', '__pycache__', '.software-factory'))
        self.target = self.root / 'project with spaces'
        self.target.mkdir()
        self.factory = self.target / '.software-factory'
        self.installer = self.src('bin/install-software-factory')

    def command(self, script, *args, env=None, cwd=None):
        return subprocess.run(
            [str(script), *map(str, args)], stdin=subprocess.DEVNULL, cwd=cwd,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=30, env={**os.environ, 'HOME': str(self.root), **(env or {})},
        )

    def src(self, installed):
        return self.source / source_path(installed)

    def install(self):
        result = self.command(self.installer, 'install', self.target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def update(self, *args):
        return self.command(self.factory / 'bin/install-software-factory',
                            'update', *args, '--source', self.source)

    def files(self):
        return {p.relative_to(self.target): p.read_bytes()
                for p in self.target.rglob('*') if p.is_file()}

    def assert_skill_link(self, name, harness='.omp'):
        link = self.target / harness / 'skills' / name
        self.assertTrue(link.is_symlink(), str(link))
        self.assertFalse(os.path.isabs(os.readlink(link)))
        self.assertEqual(link.resolve(),
                         (self.factory / 'skills/software-development' / name).resolve())

    def omp_skill_list(self):
        omp = shutil.which('omp')
        if not omp:
            self.skipTest('omp executable is unavailable')
        result = subprocess.run(
            [omp, 'skill', 'list', '--json'], cwd=self.target,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=30,
            env={**os.environ, 'HOME': str(self.root),
                 'XDG_CONFIG_HOME': str(self.root / 'config'),
                 'XDG_DATA_HOME': str(self.root / 'data')},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def earlier_layout(self, name, *, code_moved):
        """A copy of the source in the layout before #79, which kept everything at the top level, or with only
        the code moved to src/."""
        moves = {'resources/factory-models.json': 'bin/factory-models.json', 'resources/deploy': 'deploy',
                 'resources/docs': 'docs', 'resources/obsidian-vault': 'obsidian-vault', 'resources/skills': 'skills'}
        if code_moved:
            moves['resources/factory-models.json'] = 'src/bin/factory-models.json'
        else:
            moves.update({'src/bin': 'bin', 'src/extensions': 'extensions', 'src/verification': 'verification'})
        moved = self.root / name
        shutil.copytree(self.source, moved)
        # Folders first, so the models file lands in the bin/ that moved.
        for new in sorted(moves, key=lambda path: path.endswith('.json')):
            (moved / moves[new]).parent.mkdir(parents=True, exist_ok=True)
            (moved / new).rename(moved / moves[new])
        return moved

    def installed(self, target):
        manifest = json.loads((target / '.software-factory/.install-manifest.json').read_text())
        return manifest['files']
