"""Independent executable acceptance for verifier scenarios."""

import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import uuid

from verification.core import event


def accept(run, scenario, checkout, *, baseline=False):
    run, checkout = Path(run), Path(checkout)
    if hasattr(scenario, 'replay'):
        from verification.scenarios import ledger
        return ledger.accept(run, scenario, checkout, baseline=baseline)
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=checkout,
            stderr=subprocess.PIPE, timeout=10, text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Cannot identify checkout revision") from exc

    script = checkout / scenario.SCRIPT
    try:
        digest = hashlib.sha256(script.read_bytes()).hexdigest()
    except OSError:
        digest = None
    results = []
    overrides = getattr(scenario, 'ENV', None)
    env = {**os.environ, **overrides} if overrides else None
    cases = getattr(scenario, 'BASELINE_CASES', scenario.CASES) if baseline else scenario.CASES
    for name, text, expected in cases:
        try:
            result = subprocess.run(
                ["python3", scenario.SCRIPT], cwd=checkout, input=text.encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, env=env,
            )
            stdout, stderr = result.stdout, result.stderr
            status = result.returncode
            passed = status == 0 and stdout == expected.encode("utf-8")
            error = None
        except subprocess.TimeoutExpired as exc:
            stdout, stderr = exc.stdout or b"", exc.stderr or b""
            status, passed, error = None, False, "timeout"
        except OSError as exc:
            stdout, stderr = b"", b""
            status, passed, error = None, False, str(exc)
        results.append({
            "case": name, "input": text, "expected": expected,
            "stdout_base64": base64.b64encode(stdout).decode("ascii"),
            "stderr_base64": base64.b64encode(stderr).decode("ascii"),
            "returncode": status, "error": error, "passed": passed,
        })
    try:
        unchanged = digest is not None and hashlib.sha256(script.read_bytes()).hexdigest() == digest
    except OSError:
        unchanged = False
    passed = unchanged and all(item["passed"] for item in results)
    result = retain(run, scenario.SCRIPT, baseline, passed, revision,
                    script_sha256=digest, unchanged=unchanged, cases=results)
    if baseline and (not unchanged or not scenario.reproduced(results)):
        raise ValueError("Unexpected predecessor behavior; inspect baseline evidence")
    return result


def retain(run, script, baseline, passed, revision, *, bind=False, **details):
    evidence = Path("evidence") / f"{Path(script).stem}-{uuid.uuid4().hex}.json"
    path = run / evidence
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(dict(revision=revision, passed=passed, **details), output, ensure_ascii=False, indent=2)
        output.write("\n")
    result = {"passed": passed, "revision": revision, "evidence": str(evidence)}
    binding = {"evidence_sha256": hashlib.sha256(path.read_bytes()).hexdigest()} if bind else {}
    event(run, "baseline_check" if baseline else "acceptance", **result, **binding)
    return result
