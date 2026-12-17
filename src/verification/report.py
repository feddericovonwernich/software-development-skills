"""Evaluate retained run evidence without consulting the candidate checkout."""

import json
import math
from collections import Counter
from datetime import datetime
from itertools import count
from pathlib import Path

from verification import harness
from verification.core import event, events, observed_delivery


STATUSES = ("PASS", "FAIL", "BLOCKED", "INCONCLUSIVE", "INVALID")
JUDGED_DIMENSIONS = ("environment", "process", "integrity", "recovery")


def _retained_file(run, reference):
    if not isinstance(reference, str) or not reference:
        return None
    relative = Path(reference)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    path = run / relative
    try:
        if path.resolve(strict=True) == run / relative and path.is_file():
            return relative.as_posix()
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _elapsed(launch, acceptance):
    if not launch or not acceptance:
        return None
    try:
        start, end = (datetime.fromisoformat(record["time"]) for record in (launch, acceptance))
        if start.utcoffset() is not None and end.utcoffset() is not None and end >= start:
            return (end - start).total_seconds()
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _session_usage(path, session, project):
    """Read only usage numbers from a retained, launch-bound OMP snapshot."""
    try:
        with path.open(encoding="utf-8") as source:
            header = json.loads(source.readline())
            if not isinstance(header, dict) or (header.get("type"), header.get("id"), header.get("cwd")) != (
                "session", session, project
            ):
                return None
            tokens, cost, assistants = 0, 0.0, 0
            for line in source:
                if not line.strip():
                    continue
                row = json.loads(line)
                if row.get("type") != "message" or row["message"].get("role") != "assistant":
                    continue
                assistants += 1
                usage = row["message"].get("usage") or {}
                total = usage.get("totalTokens")
                dollars = (usage.get("cost") or {}).get("total")
                if tokens is not None:
                    tokens = tokens + total if type(total) is int and total >= 0 else None
                if cost is not None:
                    if type(dollars) in (int, float) and 0 <= dollars < math.inf:
                        cost += dollars
                    else:
                        cost = None
            return (tokens if assistants else None,
                    cost if assistants and cost is not None and math.isfinite(cost) else None)
    except (OSError, ValueError, KeyError, AttributeError, OverflowError):
        return None


def _usage_metrics(run, references, launch, project):
    unknown = {"omp_session_tokens": None, "omp_session_cost_usd": None, "omp_session_evidence": None}
    session = launch.get("session") if launch and launch.get("project") == project else None
    if not session:
        return unknown
    match = None
    for reference in references:
        if Path(reference).suffix != ".jsonl":
            continue
        usage = _session_usage(run / reference, session, project)
        if usage is not None:
            if match is not None:
                return unknown  # Do not sum or guess between overlapping snapshots.
            match = {
                "omp_session_tokens": usage[0],
                "omp_session_cost_usd": usage[1],
                "omp_session_evidence": reference,
            }
    return match if match is not None else unknown


def _coordinator_metrics(run, manifest, launch, ledger):
    """Snapshot numeric coordinator usage only; never copy prompts or tool output."""
    project = Path(manifest["project"])
    result = dict(coordinator_turns=None, coordinator_tool_calls=None, coordinator_input=None,
                  coordinator_cache_read=None, coordinator_output=None, coordinator_cost_usd=None,
                  wall_seconds=_elapsed({"time": manifest["created"]}, ledger[-1]) if ledger else None)
    if not launch or launch.get("project") != str(project):
        return result
    restart = [entry for entry in ledger if entry.get("kind") == "restart_launch"]
    if restart:
        if len(restart) != 1 or restart[0].get("session") == launch.get("session"):
            return result
        first, second = (_coordinator_metrics(run, manifest, pin, []) for pin in (launch, restart[0]))
        for key in result:
            if first[key] is not None and second[key] is not None:
                result[key] = first[key] + second[key]
        return result
    if launch.get("harness", harness.OMP) != harness.OMP:
        return {**result, **_claude_coordinator(manifest, launch)}
    root = Path(launch.get("session_dir") or project / ".software-factory/verification-sessions" / manifest["id"])
    if root.resolve() != root or not root.is_dir():
        return result
    files = list(root.glob("*.jsonl"))
    if len(files) != 1 or files[0].resolve() != files[0]:
        return result
    try:
        with files[0].open() as stream:
            rows = (json.loads(line) for line in stream if line.strip())
            header = next(row for row in rows if row["type"] == "session")
            if header["id"] != launch["session"] or header["cwd"] != str(project):
                return result
            messages = [r["message"] for r in rows if r["type"] == "message" and r["message"]["role"] == "assistant"]
        if not messages:
            return result
        result["coordinator_turns"] = len(messages)
        result["coordinator_tool_calls"] = sum(c["type"] == "toolCall" for m in messages for c in m["content"])
        for field, key in (("input", "input"), ("cache_read", "cacheRead"), ("output", "output"), ("cost_usd", "cost")):
            values = [m.get("usage", {}).get(key) for m in messages]
            if key == "cost":
                values = [(v or {}).get("total") for v in values]
            if all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in values):
                result["coordinator_" + field] = sum(values)
    except (OSError, StopIteration, ValueError, KeyError, TypeError, AttributeError):
        pass
    return result


def _claude_coordinator(manifest, launch):
    """A Claude Code coordinator's usage from its Langfuse observations (ADR-031), never its transcript: Claude Code
    writes one transcript entry per content block, each repeating its call's usage, and no cost."""
    try:
        rows = harness.observations(manifest["id"], manifest["created"])
    except Exception:  # noqa: BLE001 - telemetry unavailable: the metrics stay unknown
        return {}
    return coordinator_usage(rows, manifest["id"], launch["session"])


def coordinator_usage(rows, run_id, session):
    """Turns, tool calls, tokens and estimated cost of one Claude Code coordinator session, from projected rows.

    A turn is one model call (`GENERATION`), as an OMP turn is one assistant message; a tool call is Claude Code's
    span named after the tool (`execute_tool`), not its execution or permission children. Input is the uncached
    input, as on OMP: Langfuse's `input` less the cache writes it includes. Cost is Claude Code's own estimate.
    """
    mine = {row["id"]: row for row in rows if isinstance(row, dict) and row.get("id")
            and row.get("harness") == harness.CLAUDE and row.get("sessionId") == session
            and (row.get("metadata") or {}).get("resourceAttributes.langfuse.trace.metadata.factory_run_id") == run_id
            and (row.get("metadata") or {}).get("resourceAttributes.software_factory.component") == "factory_orchestrator"}
    calls = [row for row in mine.values() if row.get("type") == "GENERATION"]
    if not calls:
        return {}
    tools = [row for row in mine.values() if row.get("type") == "TOOL"
             and (row.get("metadata") or {}).get("attributes.gen_ai.operation.name") == "execute_tool"]

    def total(values):
        values = list(values)
        return sum(values) if all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in values) else None

    def usage(row, key):
        return (row.get("usage") or {}).get(key)

    writes = [usage(row, "cache_write.input_tokens") or 0 for row in calls]
    uncached = [usage(row, "input") - write if type(usage(row, "input")) is int and type(write) is int else None
                for row, write in zip(calls, writes)]
    return dict(coordinator_turns=len(calls), coordinator_tool_calls=len(tools), coordinator_input=total(uncached),
                coordinator_cache_read=total(usage(row, "input_cached_tokens") for row in calls),
                coordinator_output=total(usage(row, "output") for row in calls),
                coordinator_cost_usd=total(row.get("estimatedCostUsd") for row in calls),
                coordinator_tokens=total((row.get("usageDetails") or {}).get("total") for row in calls))


def report(run, manifest, assessment):
    """Record an independent assessment; refuse unsupported PASS claims."""
    run = run.resolve()
    if not isinstance(assessment, dict) or assessment.get("verdict") not in STATUSES:
        raise ValueError("assessment verdict is required")
    verdict = assessment["verdict"]
    summary = assessment.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("assessment summary is required")
    dimensions = {key: assessment.get(key) for key in JUDGED_DIMENSIONS}
    for key, value in dimensions.items():
        if value not in STATUSES and not (key == "recovery" and value == "NOT_EXERCISED"):
            raise ValueError(f"invalid assessment dimension: {key}")
    references = assessment.get("evidence")
    if not isinstance(references, list) or not references:
        raise ValueError("assessment evidence must be a nonempty list of retained relative files")
    evidence = dict.fromkeys(_retained_file(run, reference) for reference in references)
    if None in evidence:
        raise ValueError("assessment evidence must reference retained relative files")

    ledger = events(run)
    latest = {entry["kind"]: entry for entry in ledger}
    acceptance, launch = latest.get("acceptance"), latest.get("launch")
    tally = Counter(entry["kind"] for entry in ledger)
    assisted = bool(tally["intervention"] or tally["intervention_intent"])
    dimensions["product"] = "INCONCLUSIVE"
    accepted = None
    if acceptance:
        reference = _retained_file(run, acceptance.get("evidence"))
        passed, revision = acceptance.get("passed"), acceptance.get("revision")
        if reference and type(passed) is bool and isinstance(revision, str) and revision:
            dimensions["product"] = "PASS" if passed else "FAIL"
            accepted = {"passed": passed, "revision": revision, "evidence": reference}
    dimensions["autonomy"] = "FAIL" if assisted else "PASS" if observed_delivery(ledger) else "INCONCLUSIVE"

    if verdict == "PASS":
        required = ["environment", "process", "integrity", "product"]
        if manifest["mode"] == "qualification":
            required.append("autonomy")
        unsupported = [key for key in required if dimensions[key] != "PASS"]
        if dimensions["recovery"] not in ("PASS", "NOT_EXERCISED"):
            unsupported.append("recovery")
        if unsupported:
            raise ValueError(f"PASS requires positive evidence for: {', '.join(unsupported)}")

    metrics = {
        "launch_to_acceptance_seconds": _elapsed(launch, acceptance),
        "observations": tally["observation"],
        "customer_messages": tally["customer"],
        "intervention_intents": tally["intervention_intent"],
        "interventions": tally["intervention"],
        **_usage_metrics(run, evidence, launch, manifest["project"]),
        **_coordinator_metrics(run, manifest, launch, ledger),
    }
    # Measurements describe the run; they do not establish efficiency without a comparison.
    dimensions["efficiency"] = "MEASURED" if any(metrics[key] is not None for key in (
        "launch_to_acceptance_seconds", "omp_session_tokens", "omp_session_cost_usd", "coordinator_turns"
    )) else "INCONCLUSIVE"
    if accepted:
        evidence[accepted["evidence"]] = None
    for entry in ledger:
        if entry["kind"] == "observation":
            reference = _retained_file(run, entry.get("evidence"))
            if reference:
                evidence[reference] = None
    payload = {
        "manifest": manifest,
        "installed_build": latest.get("installed", {}).get("build"),
        "verdict": verdict,
        "summary": summary,
        "dimensions": dimensions,
        "acceptance": accepted,
        "evidence": list(evidence),
        "findings": assessment.get("findings", []),
    }

    # Exclusive versions also preserve incomplete writes if an earlier report was interrupted.
    root = run / "reports"
    root.mkdir(exist_ok=True)
    if root.is_symlink():
        raise ValueError("reports directory cannot be a symlink")
    for version in count(1):
        directory = root / f"{version:04d}"
        try:
            directory.mkdir()
            break
        except FileExistsError:
            continue
    payload.update(version=version, path=(directory / "report.json").relative_to(run).as_posix(),
                   metrics_path=(directory / "metrics.json").relative_to(run).as_posix())
    metrics_json = json.dumps(metrics, indent=2, allow_nan=False) + "\n"
    report_json = json.dumps(payload, indent=2, allow_nan=False) + "\n"
    with (directory / "metrics.json").open("x", encoding="utf-8") as output:
        output.write(metrics_json)
    with (directory / "report.json").open("x", encoding="utf-8") as output:
        output.write(report_json)
    event(run, "report", verdict=verdict, path=payload["path"])
    return payload
