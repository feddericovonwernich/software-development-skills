from pathlib import Path

from ..core import HOME, Failure, component
from ..runtime import exported_pages, observation_pages, project_page, review_report


def _load_pages(args):
    if args.pages:
        page_source = exported_pages(Path(args.pages))
    else:
        page_source = observation_pages()
    cursor, seen = None, set()
    projected = []
    terminal = False
    run_id = component(args.run)
    jqfile = str(HOME / "extensions/factory-trace/project-observations.jq")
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
        page = project_page(page, jqfile)
        page["data"] = [row for row in page["data"] if row.get("metadata", {}).get(
            "resourceAttributes.langfuse.trace.metadata.factory_run_id") == run_id]
        projected.append(page)
    if not projected or cursor is not None:
        raise Failure("telemetry_pages", "Telemetry export is incomplete")
    return projected


def _analyze(args):
    pages = _load_pages(args)
    if args.action == "reviews":
        return review_report(pages, HOME / "extensions/factory-trace/report.ts")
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
