"""Run one bound command and report what happened: its exit status, whether it timed out, and its output.

The adapter decides nothing: whether the run counts is the Assignment's decision (ADR-023).
"""

import os
import signal
import subprocess


def run_bound(argv, cwd, timeout, output):
    """Run argv in cwd with no shell, stdin closed, and stdout and stderr written to the file `output`.

    The process runs in its own session; on timeout the whole group is killed. Returns
    {exit_code, timed_out, error}: exit_code is None when the command could not start or timed out.
    """
    with open(output, 'wb') as sink:
        try:
            process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=sink, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        except OSError as exc:
            sink.write(f'Cannot start {argv[0]}: {exc.strerror or exc}\n'.encode())
            return {'exit_code': None, 'timed_out': False, 'error': 'not_started'}
        try:
            return {'exit_code': process.wait(timeout=timeout), 'timed_out': False, 'error': None}
        except subprocess.TimeoutExpired:
            _kill(process)
            return {'exit_code': None, 'timed_out': True, 'error': 'timeout'}
        except BaseException:
            _kill(process)
            raise
        finally:
            # A runner may leave children behind in its group; none outlives the observed run.
            _kill(process, group_only=True)


def _kill(process, *, group_only=False):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    if not group_only:
        process.wait()
