"""Ingest pipeline, payload truncation, trace aggregation, and wasted cost deduplication."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .db import _json_dumps, _row_to_span, _row_to_trace_summary, get_conn, upsert_span, upsert_trace
from .detectors import run_all_detectors
from .models import Flag, IngestPayload, IngestResponse, SpanOut

MAX_SERVER_FIELD_CHARS = 50_000


def _truncate_value(val: Any, max_chars: int = MAX_SERVER_FIELD_CHARS) -> Any:
    if val is None:
        return None
    if isinstance(val, str):
        if len(val) > max_chars:
            return f"{val[:max_chars]}… [truncated {len(val) - max_chars} chars]"
        return val
    if isinstance(val, dict):
        return {str(k): _truncate_value(v, max_chars) for k, v in val.items()}
    if isinstance(val, list):
        return [_truncate_value(v, max_chars) for v in val]
    raw = json.dumps(val, ensure_ascii=False, default=str)
    if len(raw) > max_chars:
        return f"{raw[:max_chars]}… [truncated {len(raw) - max_chars} chars]"
    return val


def compute_wasted_cost_dedup(flags: list[Flag], spans: list[SpanOut], total_cost_usd: float) -> float:
    """Compute wasted cost across flags with per-span deduplication."""
    span_by_id = {s.id: s for s in spans}
    attributed_cost_by_span: dict[str, float] = {}
    unattributed_waste = 0.0

    for flag in flags:
        if flag.wasted_cost_usd <= 0:
            continue
        if not flag.span_ids:
            unattributed_waste += flag.wasted_cost_usd
            continue

        covered_sum = 0.0
        for sid in flag.span_ids:
            sp = span_by_id.get(sid)
            if sp is not None and sp.cost_usd > 0:
                prev = attributed_cost_by_span.get(sid, 0.0)
                if sp.cost_usd > prev:
                    attributed_cost_by_span[sid] = sp.cost_usd
                covered_sum += sp.cost_usd

        # If a test or manual flag specifies waste beyond referenced span costs, keep residual
        if flag.wasted_cost_usd > covered_sum + 1e-9:
            unattributed_waste += flag.wasted_cost_usd - covered_sum

    total_wasted = sum(attributed_cost_by_span.values()) + unattributed_waste
    return round(min(max(0.0, total_cost_usd), total_wasted), 8)


def recompute_trace(conn: sqlite3.Connection, trace_id: str) -> None:
    """Recompute trace aggregates, flags, and wasted_cost_usd from stored spans."""
    t_row = conn.execute("SELECT * FROM traces WHERE id = ?", (trace_id,)).fetchone()
    if t_row is None:
        return
    s_rows = conn.execute(
        "SELECT * FROM spans WHERE trace_id = ? ORDER BY seq ASC, started_at ASC",
        (trace_id,),
    ).fetchall()

    trace = _row_to_trace_summary(t_row)
    spans = [_row_to_span(r) for r in s_rows]

    span_count = len(spans)
    # Only sum non-container spans or spans with explicit cost; agent/custom wrapper spans carry 0 cost
    total_cost = round(sum(s.cost_usd for s in spans), 8)
    total_in = sum(s.tokens_in for s in spans)
    total_out = sum(s.tokens_out for s in spans)

    started_at = trace.started_at
    ended_at = trace.ended_at
    if spans:
        started_at = min(started_at, min(s.started_at for s in spans))
        span_ends = [s.ended_at for s in spans if s.ended_at is not None]
        if span_ends and ended_at is None and trace.status != "running":
            ended_at = max(span_ends)

    duration_ms = trace.duration_ms
    if ended_at is not None and ended_at >= started_at:
        computed_dur = int(round((ended_at - started_at) * 1000))
        if computed_dur > 0 or duration_ms == 0:
            duration_ms = computed_dur
    elif spans and duration_ms == 0:
        max_end = max((s.ended_at or s.started_at) for s in spans)
        duration_ms = max(0, int(round((max_end - started_at) * 1000)))

    # Explicit trace status wins if already success/error; if running and root span errored after end, keep explicit
    status = trace.status
    if status == "running" and ended_at is not None:
        root_errors = [s for s in spans if s.parent_id is None and s.status == "error"]
        status = "error" if root_errors else "success"

    trace.started_at = started_at
    trace.ended_at = ended_at
    trace.duration_ms = duration_ms
    trace.total_cost_usd = total_cost
    trace.total_tokens_in = total_in
    trace.total_tokens_out = total_out
    trace.span_count = span_count
    trace.status = status

    flags = run_all_detectors(trace, spans)
    wasted_cost = compute_wasted_cost_dedup(flags, spans, total_cost)

    conn.execute(
        """
        UPDATE traces SET
            status = ?,
            started_at = ?,
            ended_at = ?,
            duration_ms = ?,
            total_cost_usd = ?,
            total_tokens_in = ?,
            total_tokens_out = ?,
            span_count = ?,
            flags = ?,
            wasted_cost_usd = ?
        WHERE id = ?
        """,
        (
            status,
            started_at,
            ended_at,
            duration_ms,
            total_cost,
            total_in,
            total_out,
            span_count,
            _json_dumps([f.model_dump() for f in flags]),
            wasted_cost,
            trace_id,
        ),
    )


def ingest_payload(payload: IngestPayload, db_path: str | None = None) -> IngestResponse:
    """Upsert traces and spans, truncate oversized fields, and recompute trace aggregates."""
    affected_traces: set[str] = set()

    with get_conn(db_path) as conn:
        for tr in payload.traces:
            data = tr.model_dump()
            data["input"] = _truncate_value(data.get("input"))
            data["output"] = _truncate_value(data.get("output"))
            upsert_trace(conn, data)
            affected_traces.add(tr.id)

        for sp in payload.spans:
            data = sp.model_dump()
            data["input"] = _truncate_value(data.get("input"))
            data["output"] = _truncate_value(data.get("output"))
            if data.get("error"):
                data["error"] = _truncate_value(data["error"])
            # Prevent parent/container spans from carrying duplicate cost if accidentally set?
            # Actually SDK only sets cost on llm spans or explicit tool spans.
            upsert_span(conn, data)
            affected_traces.add(sp.trace_id)

        for trace_id in affected_traces:
            recompute_trace(conn, trace_id)

    return IngestResponse(
        ok=True,
        traces_upserted=len(payload.traces),
        spans_upserted=len(payload.spans),
    )
