from pathlib import Path
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request

from .core import Failure, component


def _live_pages():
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


def _load_pages(args):
    if args.pages:
        try:
            stream = Path(args.pages).open(encoding="utf-8")
        except OSError:
            raise Failure("telemetry_pages", "Cannot read telemetry pages") from None
        def pages():
            with stream:
                for line in stream:
                    try:
                        yield json.loads(line)
                    except ValueError:
                        raise Failure("telemetry_pages", "Invalid telemetry pages") from None
        page_source = pages()
    else:
        page_source = _live_pages()
    cursor, seen = None, set()
    projected = []
    terminal = False
    run_id = component(args.run)
    jqfile = str(Path(__file__).resolve().parents[2] / "extensions/factory-trace/project-observations.jq")
    for page in page_source:
        if terminal or not isinstance(page, dict) or "request_cursor" not in page or page["request_cursor"] != cursor:
            raise Failure("telemetry_pages", "Telemetry page cursor gap")
        meta = page.get("meta")
        if not isinstance(page.get("data"), list) or not isinstance(meta, dict):
            raise Failure("telemetry_pages", "Invalid telemetry page")
        cursor = meta.get("cursor")
        if cursor is None:
            terminal = True
        elif not isinstance(cursor, str) or not cursor or cursor in seen:
            raise Failure("telemetry_pages", "Repeated or invalid telemetry cursor")
        else:
            seen.add(cursor)
        try:
            proc = subprocess.run(["jq", "-c", "--argjson", "cursor", json.dumps(page["request_cursor"]), "-f", jqfile],
                                  input=json.dumps(page), text=True, capture_output=True)
        except OSError:
            raise Failure("telemetry_projection", "Telemetry projection unavailable") from None
        if proc.returncode:
            raise Failure("telemetry_projection", "Telemetry projection failed")
        try:
            page = json.loads(proc.stdout)
        except ValueError:
            raise Failure("telemetry_projection", "Telemetry projection failed") from None
        page["data"] = [row for row in page["data"] if row.get("metadata", {}).get(
            "resourceAttributes.langfuse.trace.metadata.factory_run_id") == run_id]
        projected.append(page)
    if not projected or cursor is not None:
        raise Failure("telemetry_pages", "Telemetry export is incomplete")
    return projected


def _analyze(args):
    pages = _load_pages(args)
    if args.action == "reviews":
        payload = "".join(json.dumps(page, separators=(",", ":")) + "\n" for page in pages)
        try:
            proc = subprocess.run(["bun", str(Path(__file__).resolve().parents[2] / "extensions/factory-trace/report.ts")],
                                  input=payload, text=True, capture_output=True)
        except OSError:
            raise Failure("telemetry_report", "Review report unavailable") from None
        if proc.returncode:
            raise Failure("telemetry_report", "Review report failed")
        try:
            return json.loads(proc.stdout)
        except ValueError:
            raise Failure("telemetry_report", "Review report failed") from None
    rows = [row for page in pages for row in page["data"]]
    rows.sort(key=lambda row: (row.get("startTime") or "", row.get("id", "")))
    retries, generations = {}, {}
    for row in rows:
        if row.get("type") == "GENERATION" and row.get("id"):
            generations.setdefault(row["id"], row)
        if row.get("name") != "factory.assignment":
            continue
        metadata = row.get("metadata", {})
        assignment = metadata.get("attributes.software_factory.assignment_id")
        attempt = metadata.get("attributes.software_factory.attempt")
        ticket = metadata.get("attributes.software_factory.ticket.id") or metadata.get(
            "resourceAttributes.langfuse.trace.metadata.ticket_id")
        if assignment and attempt:
            retries.setdefault((ticket, assignment), set()).add(str(attempt))
    usage, unknown_usage, cost, unknown_cost = 0, 0, 0, 0
    for row in generations.values():
        value = (row.get("usageDetails") or {}).get("total")
        if isinstance(value, (int, float)):
            usage += value
        else:
            unknown_usage += 1
        details = row.get("costDetails")
        price = row.get("totalCost")
        if isinstance(details, dict) and details and isinstance(price, (int, float)):
            cost += price
        else:
            unknown_cost += 1
    return {"run": args.run, "timeline": [{key: row.get(key) for key in
            ("id", "name", "type", "startTime", "endTime")} for row in rows],
            "retries": {f"{ticket or '?'}:{assignment}": sorted(values) for (ticket, assignment), values in retries.items()},
            "usage": {"total": usage if not unknown_usage else None, "unknown": unknown_usage},
            "cost": cost if generations and not unknown_cost else None}


def register(parser):
    actions = parser.add_subparsers(required=True)
    for name in ("summary", "reviews"):
        action = actions.add_parser(name)
        action.add_argument("--run", required=True)
        action.add_argument("--pages")
        action.set_defaults(handler=_analyze, action=name)
