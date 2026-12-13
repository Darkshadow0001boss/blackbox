"""FastMCP stdio server allowing AI agents to query past BlackBox failures."""

from __future__ import annotations

from collections import Counter
from typing import Any

from mcp.server.fastmcp import FastMCP

from .db import get_all_traces_with_spans, get_trace_detail, init_db, list_traces
from .diagnose import diagnose_trace

mcp = FastMCP("blackbox")


@mcp.tool()
def list_failed_traces(limit: int = 10) -> list[dict[str, Any]]:
    """List recent traces that ended with status='error' or have at least one critical flag."""
    init_db()
    traces, _ = list_traces(limit=500, offset=0, sort="recent")
    failed = [
        t
        for t in traces
        if t.status == "error" or any(f.severity == "critical" for f in t.flags)
    ][: max(1, limit)]

    return [
        {
            "id": t.id,
            "name": t.name,
            "status": t.status,
            "started_at": t.started_at,
            "span_count": t.span_count,
            "total_cost_usd": t.total_cost_usd,
            "wasted_cost_usd": t.wasted_cost_usd,
            "flags": [{"type": f.type, "severity": f.severity, "title": f.title} for f in t.flags],
            "tags": t.tags,
        }
        for t in failed
    ]


@mcp.tool()
def get_trace_summary(trace_id: str) -> str:
    """Return a compact text summary of steps, flags, and wasted cost for a trace."""
    init_db()
    trace = get_trace_detail(trace_id)
    if trace is None:
        return f"Trace '{trace_id}' not found."

    lines = [
        f"Trace {trace.id} | {trace.name} | status={trace.status} | steps={trace.span_count} | "
        f"cost=${trace.total_cost_usd:.4f} | wasted=${trace.wasted_cost_usd:.4f} | duration={trace.duration_ms}ms",
        f"Tags: {', '.join(trace.tags) if trace.tags else 'none'}",
        f"Flags ({len(trace.flags)}):",
    ]
    for f in trace.flags:
        lines.append(f"  - [{f.severity}] {f.type}: {f.title} — {f.description}")
    lines.append("Steps:")
    for s in trace.spans:
        err = f" ERROR={s.error}" if s.error else ""
        lines.append(
            f"  #{s.seq + 1} {s.kind} {s.name} [{s.status}] {s.duration_ms}ms "
            f"tok={s.tokens_in}/{s.tokens_out} ${s.cost_usd:.4f}{err}"
        )
    return "\n".join(lines)


@mcp.tool()
def get_diagnosis(trace_id: str) -> dict[str, Any]:
    """Return the cached diagnosis for a trace or generate it if not yet diagnosed."""
    init_db()
    trace = get_trace_detail(trace_id)
    if trace is None:
        return {"error": f"Trace '{trace_id}' not found."}
    diag = diagnose_trace(trace, force=False)
    return diag.model_dump()


@mcp.tool()
def search_similar_failures(description: str, limit: int = 5) -> list[dict[str, Any]]:
    """Search past traces by keyword/flag-type over flag titles/descriptions and span errors."""
    init_db()
    q_terms = [w.strip().lower() for w in description.split() if len(w.strip()) >= 2]
    all_traces = get_all_traces_with_spans()

    scored: list[tuple[int, dict[str, Any]]] = []
    for t in all_traces:
        if not t.flags and t.status != "error":
            continue
        blob_parts = [t.name.lower()]
        for f in t.flags:
            blob_parts.extend([f.type.lower(), f.title.lower(), f.description.lower()])
        for s in t.spans:
            if s.error:
                blob_parts.append(s.error.lower())
        blob = " ".join(blob_parts)

        score = sum(1 for term in q_terms if term in blob)
        if score > 0 or not q_terms:
            fixes = (
                [{"title": fx.title, "target": fx.target, "suggested_change": fx.suggested_change} for fx in t.diagnosis.fixes]
                if t.diagnosis
                else []
            )
            scored.append(
                (
                    score,
                    {
                        "id": t.id,
                        "name": t.name,
                        "status": t.status,
                        "wasted_cost_usd": t.wasted_cost_usd,
                        "flags": [f.type for f in t.flags],
                        "summary": t.diagnosis.summary if t.diagnosis else (t.flags[0].description if t.flags else ""),
                        "fixes": fixes,
                    },
                )
            )

    scored.sort(key=lambda item: (item[0], item[1]["wasted_cost_usd"]), reverse=True)
    return [item[1] for item in scored[: max(1, limit)]]


@mcp.tool()
def get_lessons() -> dict[str, Any]:
    """Aggregate top recurring flag types and most common fixes across diagnosed traces."""
    init_db()
    all_traces = get_all_traces_with_spans()
    flag_counts: Counter[str] = Counter()
    fix_counts: Counter[str] = Counter()
    fix_details: dict[str, dict[str, str]] = {}
    diagnosed_count = 0

    for t in all_traces:
        for f in t.flags:
            flag_counts[f.type] += 1
        if t.diagnosis:
            diagnosed_count += 1
            for fx in t.diagnosis.fixes:
                fix_counts[fx.title] += 1
                fix_details.setdefault(
                    fx.title,
                    {
                        "title": fx.title,
                        "target": fx.target,
                        "description": fx.description,
                        "suggested_change": fx.suggested_change,
                    },
                )

    return {
        "total_traces_analyzed": len(all_traces),
        "diagnosed_traces": diagnosed_count,
        "top_recurring_flags": [{"type": k, "count": v} for k, v in flag_counts.most_common(10)],
        "recommended_lessons": [
            {**fix_details[title], "occurrences": count}
            for title, count in fix_counts.most_common(8)
        ],
    }


if __name__ == "__main__":
    init_db()
    mcp.run(transport="stdio")
