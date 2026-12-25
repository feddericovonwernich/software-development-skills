"""Runtime adapters: Herdr, Git, native agent sessions and bound check processes. They observe and act; they decide nothing about the workflow.

Native sessions run on a harness, OMP or Claude Code, each behind its own adapter (ADR-027).
Adapters use only the kernel. Other packages use this API, never the modules behind it.
"""
from ._claude import LANE_TOOLS as CLAUDE_LANE_TOOLS, SOCKET_LIMIT as CLAUDE_SOCKET_LIMIT, lane as claude_lane, trust as claude_trust
from ._effects import (
    commit_file, create_issue, edit_pull_request, export_commit, fetch_branch, fetch_pull, merge_pull_request, open_pull_request, push_commit,
)
from ._git import blob, changed, command, commit_changes, git, paths, pull_request, repository, revision, tree, versions
from ._github import (
    commit_checks, default_merge_method, github_repository, issue_facts, issue_holding, issues_since, origin, pull_commits, pull_facts, pulls_of, remote_default, remote_tip,
)
from ._harness import (
    HARNESSES, Reference, approval_entries, harness, launched, model_harness, qualified, reference, seat_lane, session_header,
    session_matches,
    transcript, transcript_harness,
)
from ._herdr import IDENTITY, PANE, SETTLED, caller, instance, locate, process, shell_only, snapshot
from ._logins import PROVIDER as GATEWAY_PROVIDER, claude_accepts, claude_token, gateway_models
from ._process import run_bound
from ._telemetry import exported_pages, observation_pages, project_page, review_report, trace_export
