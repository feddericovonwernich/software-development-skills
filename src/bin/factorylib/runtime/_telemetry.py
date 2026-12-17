"""Telemetry: the local Langfuse observations API."""
from pathlib import Path
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request

from ..core import Failure


def observation_pages():
    """The local Langfuse observations, page by page, with the credentials the factory configured."""
    config = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "software-factory/telemetry.env"
    try:
        if config.is_symlink() or not config.is_file() or config.stat().st_mode & 0o777 != 0o600 or config.stat().st_uid != os.getuid():
            raise ValueError
        endpoint = headers = ""
        for line in config.read_text().splitlines():
            if line.startswith("export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT="):
                endpoint = line.split("=", 1)[1]
            elif line.startswith("export OTEL_EXPORTER_OTLP_TRACES_HEADERS="):
                headers = line.split("=", 1)[1]
        if endpoint != "http://localhost:3037/api/public/otel/v1/traces":
            raise ValueError
        auth = headers.split(",", 1)[0]
        token = auth.removeprefix("Authorization=Basic%20")
        if not auth.startswith("Authorization=Basic%20") or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", token):
            raise ValueError
        cursor, seen = None, set()
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
        while True:
            query = urllib.parse.urlencode({"limit": 100, "fields": "core,basic,metadata,usage,metrics",
                                            **({"cursor": cursor} if cursor else {})})
            req = urllib.request.Request(f"http://127.0.0.1:3037/api/public/v2/observations?{query}",
                                         headers={"Authorization": "Basic " + token})
            with opener.open(req, timeout=15) as response:
                page = json.load(response)
            if not isinstance(page, dict) or not isinstance(page.get("data"), list) or not isinstance(page.get("meta"), dict):
                raise ValueError
            page["request_cursor"] = cursor
            yield page
            cursor = page["meta"].get("cursor")
            if cursor is None:
                return
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                raise ValueError
            seen.add(cursor)
    except (OSError, ValueError, UnicodeError, KeyError, TypeError):
        raise Failure("telemetry_access", "Telemetry access unavailable or invalid") from None


def exported_pages(path):
    """Observation pages saved as JSON lines (the --pages export)."""
    try:
        stream = path.open(encoding="utf-8")
    except OSError:
        raise Failure("telemetry_pages", "Cannot read telemetry pages") from None
    with stream:
        for line in stream:
            try:
                yield json.loads(line)
            except ValueError:
                raise Failure("telemetry_pages", "Invalid telemetry pages") from None


def project_page(page, jqfile):
    """One observation page through the extension's jq projection."""
    try:
        proc = subprocess.run(["jq", "-c", "--argjson", "cursor", json.dumps(page["request_cursor"]), "-f", jqfile],
                              input=json.dumps(page), text=True, capture_output=True)
    except OSError:
        raise Failure("telemetry_projection", "Telemetry projection unavailable") from None
    if proc.returncode:
        raise Failure("telemetry_projection", "Telemetry projection failed")
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise Failure("telemetry_projection", "Telemetry projection failed") from None


def review_report(pages, report):
    """The extension's review report (report.ts, run with bun) over projected pages."""
    payload = "".join(json.dumps(page, separators=(",", ":")) + "\n" for page in pages)
    try:
        proc = subprocess.run(["bun", str(report)], input=payload, text=True, capture_output=True)
    except OSError:
        raise Failure("telemetry_report", "Review report unavailable") from None
    if proc.returncode:
        raise Failure("telemetry_report", "Review report failed")
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise Failure("telemetry_report", "Review report failed") from None
