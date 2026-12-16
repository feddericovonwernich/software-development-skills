"""Run bin/factory inside the test process, as `subprocess.run` would run it.

Starting Python and importing the CLI costs more than most operations, and the
suite makes thousands of calls. `run` takes the same arguments and returns the
same CompletedProcess as `subprocess.run`, but executes bin/factory in this
process with its own argv, environment, working directory and output.

Any bin/factory with an adjacent factorylib/ qualifies: the source checkout or
an installed copy, including older revisions installed by upgrade fixtures.

It falls back to a real process when in-process execution could change what is
tested: other commands (such as crash-injection wrappers), calls from a thread
other than the main one (concurrency tests rely on separate processes and
locks), and every call when FACTORY_TESTS_SUBPROCESS=1.

Each installation runs with its own copy of factorylib, keyed by the identity
of its files so that an upgrade in place loads the new code. Patches a test
applies to the modules it imported never reach a CLI run, just as they never
reached a subprocess.
"""
from collections import OrderedDict
import contextlib
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import traceback
from unittest.mock import patch

FACTORY = Path(__file__).resolve().parents[1] / 'bin/factory'
_SUPPORTED = {'cwd', 'env', 'capture_output', 'stdout', 'stderr', 'text', 'timeout', 'check'}
_LOADED = OrderedDict()  # installation identity -> (bin/factory module, its factorylib modules)
_KEEP = 8


def forced_subprocess():
    return os.environ.get('FACTORY_TESTS_SUBPROCESS') == '1'


def _entry(args):
    """The bin/factory this command runs, if it is one."""
    if not args:
        return None
    path = Path(os.fspath(args[0]))
    if path.name != 'factory' or not path.is_absolute() or not path.is_file() or path.is_symlink():
        return None
    return path if (path.parent / 'factorylib/core.py').is_file() else None


def _in_process(args, options):
    return (not forced_subprocess() and threading.current_thread() is threading.main_thread()
            and options.keys() <= _SUPPORTED and _entry(args) is not None)


def _identity(entry):
    """Every file an in-process run would load, as it is on disk now."""
    files = [entry, entry.with_name('factory-run-layout'), *sorted(entry.with_name('factorylib').rglob('*.py'))]
    stats = []
    for path in files:
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        stats.append((str(path), info.st_ino, info.st_size, info.st_mtime_ns))
    return tuple(stats)


def _factorylib():
    return {name: sys.modules.pop(name) for name in list(sys.modules)
            if name == 'factorylib' or name.startswith('factorylib.')}


@contextlib.contextmanager
def _cli_modules(entry):
    """Swap this installation's factorylib into sys.modules for one call."""
    key = _identity(entry)
    theirs = _factorylib()
    module, ours = _LOADED.pop(key, (None, {}))
    sys.modules.update(ours)
    try:
        if module is None:
            with patch.object(sys, 'path', [str(entry.parent), *sys.path]):
                loader = importlib.machinery.SourceFileLoader('factory_cli_inprocess', str(entry))
                module = importlib.util.module_from_spec(
                    importlib.util.spec_from_loader('factory_cli_inprocess', loader))
                loader.exec_module(module)
        yield module
    finally:
        _LOADED[key] = module, _factorylib()
        while len(_LOADED) > _KEEP:
            _LOADED.popitem(last=False)
        sys.modules.update(theirs)


@contextlib.contextmanager
def _redirected(fd, stream_name):
    """Capture a file descriptor (for child processes) and its Python stream."""
    with tempfile.TemporaryFile() as raw, io.StringIO() as text:
        saved = os.dup(fd)
        stream = getattr(sys, stream_name)
        stream.flush()
        os.dup2(raw.fileno(), fd)
        setattr(sys, stream_name, text)
        captured = []
        try:
            yield captured
        finally:
            setattr(sys, stream_name, stream)
            os.dup2(saved, fd)
            os.close(saved)
            raw.seek(0)
            # Child processes finish before the CLI prints its report.
            captured.append(raw.read() + text.getvalue().encode())


def _execute(args, cwd, env):
    argv = [os.fspath(arg) for arg in args]
    previous = os.getcwd()
    with _cli_modules(_entry(args)) as cli, patch.dict(os.environ, env if env is not None else {}, clear=env is not None), \
            patch.object(sys, 'argv', argv), _redirected(1, 'stdout') as out, _redirected(2, 'stderr') as err:
        try:
            if cwd is not None:
                os.chdir(cwd)
            try:
                status = cli.main()
            except SystemExit as exc:  # argparse help
                status = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
            except BaseException:
                traceback.print_exc()
                status = 1
        finally:
            os.chdir(previous)
    return status, out[0], err[0]


def run(args, *, check=False, **options):
    """subprocess.run for bin/factory, in process when that cannot change the result."""
    if not _in_process(args, options):
        return subprocess.run(args, check=check, **options)
    status, out, err = _execute(args, options.get('cwd'), options.get('env'))
    capture = options.get('capture_output', False)
    text = options.get('text', False)
    result_out = result_err = None
    for data, target, attr in ((out, options.get('stdout'), 'out'), (err, options.get('stderr'), 'err')):
        if target is subprocess.DEVNULL:
            value = None
        elif capture or target is subprocess.PIPE:
            value = data.decode() if text else data
        elif target is subprocess.STDOUT and attr == 'err':
            result_out = (result_out or ('' if text else b'')) + (data.decode() if text else data)
            continue
        else:
            sink = target if target is not None else getattr(sys, f'std{attr}')
            if hasattr(sink, 'buffer'):
                sink.buffer.write(data)
            elif hasattr(sink, 'mode') and 'b' in sink.mode:
                sink.write(data)
            else:
                sink.write(data.decode())
            value = None
        if attr == 'out':
            result_out = value
        else:
            result_err = value
    result = subprocess.CompletedProcess(args, status, result_out, result_err)
    if check:
        result.check_returncode()
    return result


def check_output(args, **options):
    """subprocess.check_output for bin/factory, in process when possible."""
    return run(args, check=True, stdout=subprocess.PIPE, **options).stdout


class _Subprocess:
    """A stand-in for the subprocess module whose bin/factory calls run in process."""
    run = staticmethod(run)
    check_output = staticmethod(check_output)

    def __getattr__(self, name):
        return getattr(subprocess, name)


def routed(*modules):
    """Route these modules' bin/factory calls through `run`, without changing them.

    For test fixtures that reuse helper code, such as the external verifier's,
    which must keep starting real processes when it runs on its own.
    """
    stack = contextlib.ExitStack()
    for module in modules:
        stack.enter_context(patch.object(module, 'subprocess', _Subprocess()))
    return stack
