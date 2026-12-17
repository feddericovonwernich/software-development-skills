"""Runtime adapters: Herdr, Git, OMP sessions and bound check processes. They observe and act; they decide nothing about the workflow.

Adapters use only the kernel. Other packages use this API, never the modules behind it.
"""
from ._git import command, git, paths, pull_request, revision
from ._herdr import PANE, SETTLED, caller, locate, process, reference, session_matches, shell_only, snapshot
from ._omp import session_entries, session_header
from ._process import run_bound
from ._telemetry import exported_pages, observation_pages, project_page, review_report
