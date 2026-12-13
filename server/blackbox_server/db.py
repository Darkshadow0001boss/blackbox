"""SQLite database schema, connection management, and queries."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import get_settings
from .models import Diagnosis, Flag, SpanOut, TraceDetail, TraceSummary

_db_lock = threading.RLock()


def _json_dumps(val: Any) -> str:
    return json.dumps(val, ensure_ascii=False, default=str)


def _json_loads(raw: str | None, default: Any = None) -> Any:
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _ensure_parent_dir(db_path: str) -> None:
    if db_path == ":memory:" or db_path.startswith("file:"):
        return
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)


def init_db(db_path: str | None = None) -> None:
    """Create tables and indexes if they do not exist."""
    path = db_path or get_settings().db_path
    _ensure_parent_dir(path)
    with _db_lock:
        conn = sqlite3.connect(path, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS traces (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    input TEXT,
                    output TEXT,
                    status TEXT NOT NULL DEFAULT 'running',
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    total_cost_usd REAL NOT NULL DEFAULT 0.0,
                    total_tokens_in INTEGER NOT NULL DEFAULT 0,
                    total_tokens_out INTEGER NOT NULL DEFAULT 0,
                    span_count INTEGER NOT NULL DEFAULT 0,
                    tags TEXT NOT NULL DEFAULT '[]',
                    metadata TEXT NOT NULL DEFAULT '{}',
                    flags TEXT NOT NULL DEFAULT '[]',
                    wasted_cost_usd REAL NOT NULL DEFAULT 0.0,
                    diagnosis TEXT
                );

                CREATE TABLE IF NOT EXISTS spans (
                    id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    parent_id TEXT,
                    seq INTEGER NOT NULL DEFAULT 0,
                    kind TEXT NOT NULL DEFAULT 'custom',
                    name TEXT NOT NULL,
                    input TEXT,
                    output TEXT,
                    error TEXT,
                    status TEXT NOT NULL DEFAULT 'ok',
                    started_at REAL NOT NULL,
                    ended_at REAL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    model TEXT,
                    tokens_in INTEGER NOT NULL DEFAULT 0,
                    tokens_out INTEGER NOT NULL DEFAULT 0,
                    cost_usd REAL NOT NULL DEFAULT 0.0,
                    metadata TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY (trace_id) REFERENCES traces(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_spans_trace_seq ON spans(trace_id, seq);
                CREATE INDEX IF NOT EXISTS idx_traces_started ON traces(started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_traces_status ON traces(status);
                """
            )
            conn.commit()
        finally:
            conn.close()


@contextmanager
def get_conn(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Thread-safe connection context manager with WAL mode and Row factory."""
    path = db_path or get_settings().db_path
    with _db_lock:
        conn = sqlite3.connect(path, check_same_thread=False, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _row_to_trace_summary(row: sqlite3.Row) -> TraceSummary:
    flags_raw = _json_loads(row["flags"], [])
    flags = [Flag.model_validate(f) for f in flags_raw if isinstance(f, dict)]
    diag_raw = _json_loads(row["diagnosis"], None)
    diagnosis = Diagnosis.model_validate(diag_raw) if isinstance(diag_raw, dict) else None
    tags_raw = _json_loads(row["tags"], [])
    tags = [str(t) for t in tags_raw] if isinstance(tags_raw, list) else []
    meta_raw = _json_loads(row["metadata"], {})
    metadata = meta_raw if isinstance(meta_raw, dict) else {}

    return TraceSummary(
        id=row["id"],
        name=row["name"],
        input=_json_loads(row["input"], None),
        output=_json_loads(row["output"], None),
        status=row["status"],
        started_at=float(row["started_at"]),
        ended_at=float(row["ended_at"]) if row["ended_at"] is not None else None,
        duration_ms=int(row["duration_ms"] or 0),
        total_cost_usd=float(row["total_cost_usd"] or 0.0),
        total_tokens_in=int(row["total_tokens_in"] or 0),
        total_tokens_out=int(row["total_tokens_out"] or 0),
        span_count=int(row["span_count"] or 0),
        tags=tags,
        metadata=metadata,
        flags=flags,
        wasted_cost_usd=float(row["wasted_cost_usd"] or 0.0),
        diagnosis=diagnosis,
    )


def _row_to_span(row: sqlite3.Row) -> SpanOut:
    meta_raw = _json_loads(row["metadata"], {})
    metadata = meta_raw if isinstance(meta_raw, dict) else {}
    return SpanOut(
        id=row["id"],
        trace_id=row["trace_id"],
        parent_id=row["parent_id"],
        seq=int(row["seq"] or 0),
        kind=row["kind"],
        name=row["name"],
        input=_json_loads(row["input"], None),
        output=_json_loads(row["output"], None),
        error=row["error"],
        status=row["status"],
        started_at=float(row["started_at"]),
        ended_at=float(row["ended_at"]) if row["ended_at"] is not None else None,
        duration_ms=int(row["duration_ms"] or 0),
        model=row["model"],
        tokens_in=int(row["tokens_in"] or 0),
        tokens_out=int(row["tokens_out"] or 0),
        cost_usd=float(row["cost_usd"] or 0.0),
        metadata=metadata,
    )


def upsert_trace(conn: sqlite3.Connection, trace: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO traces (
            id, name, input, output, status, started_at, ended_at,
            duration_ms, total_cost_usd, total_tokens_in, total_tokens_out,
            span_count, tags, metadata
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            input = COALESCE(excluded.input, traces.input),
            output = COALESCE(excluded.output, traces.output),
            status = excluded.status,
            started_at = MIN(traces.started_at, excluded.started_at),
            ended_at = COALESCE(excluded.ended_at, traces.ended_at),
            duration_ms = CASE WHEN excluded.duration_ms > 0 THEN excluded.duration_ms ELSE traces.duration_ms END,
            tags = CASE WHEN excluded.tags != '[]' THEN excluded.tags ELSE traces.tags END,
            metadata = CASE WHEN excluded.metadata != '{}' THEN excluded.metadata ELSE traces.metadata END
        """,
        (
            trace["id"],
            trace["name"],
            _json_dumps(trace.get("input")),
            _json_dumps(trace.get("output")) if trace.get("output") is not None else None,
            trace.get("status", "running"),
            float(trace["started_at"]),
            float(trace["ended_at"]) if trace.get("ended_at") is not None else None,
            int(trace.get("duration_ms") or 0),
            float(trace.get("total_cost_usd") or 0.0),
            int(trace.get("total_tokens_in") or 0),
            int(trace.get("total_tokens_out") or 0),
            int(trace.get("span_count") or 0),
            _json_dumps(trace.get("tags") or []),
            _json_dumps(trace.get("metadata") or {}),
        ),
    )


def ensure_placeholder_trace(conn: sqlite3.Connection, span: dict[str, Any]) -> None:
    """Create a minimal trace row if a span arrives before its parent trace."""
    conn.execute(
        """
        INSERT OR IGNORE INTO traces (
            id, name, input, status, started_at, tags, metadata
        )
        VALUES (?, ?, ?, 'running', ?, '[]', '{}')
        """,
        (
            span["trace_id"],
            span.get("name", "agent_run"),
            _json_dumps(span.get("input")),
            float(span["started_at"]),
        ),
    )


def upsert_span(conn: sqlite3.Connection, span: dict[str, Any]) -> None:
    ensure_placeholder_trace(conn, span)
    conn.execute(
        """
        INSERT INTO spans (
            id, trace_id, parent_id, seq, kind, name, input, output, error,
            status, started_at, ended_at, duration_ms, model,
            tokens_in, tokens_out, cost_usd, metadata
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            parent_id = COALESCE(excluded.parent_id, spans.parent_id),
            seq = excluded.seq,
            kind = excluded.kind,
            name = excluded.name,
            input = COALESCE(excluded.input, spans.input),
            output = COALESCE(excluded.output, spans.output),
            error = COALESCE(excluded.error, spans.error),
            status = excluded.status,
            started_at = MIN(spans.started_at, excluded.started_at),
            ended_at = COALESCE(excluded.ended_at, spans.ended_at),
            duration_ms = CASE WHEN excluded.duration_ms > 0 THEN excluded.duration_ms ELSE spans.duration_ms END,
            model = COALESCE(excluded.model, spans.model),
            tokens_in = CASE WHEN excluded.tokens_in > 0 THEN excluded.tokens_in ELSE spans.tokens_in END,
            tokens_out = CASE WHEN excluded.tokens_out > 0 THEN excluded.tokens_out ELSE spans.tokens_out END,
            cost_usd = CASE WHEN excluded.cost_usd > 0 THEN excluded.cost_usd ELSE spans.cost_usd END,
            metadata = CASE WHEN excluded.metadata != '{}' THEN excluded.metadata ELSE spans.metadata END
        """,
        (
            span["id"],
            span["trace_id"],
            span.get("parent_id"),
            int(span.get("seq") or 0),
            span.get("kind", "custom"),
            span["name"],
            _json_dumps(span.get("input")) if span.get("input") is not None else None,
            _json_dumps(span.get("output")) if span.get("output") is not None else None,
            span.get("error"),
            span.get("status", "ok"),
            float(span["started_at"]),
            float(span["ended_at"]) if span.get("ended_at") is not None else None,
            int(span.get("duration_ms") or 0),
            span.get("model"),
            int(span.get("tokens_in") or 0),
            int(span.get("tokens_out") or 0),
            float(span.get("cost_usd") or 0.0),
            _json_dumps(span.get("metadata") or {}),
        ),
    )


def get_trace_detail(trace_id: str, db_path: str | None = None) -> TraceDetail | None:
    with get_conn(db_path) as conn:
        t_row = conn.execute("SELECT * FROM traces WHERE id = ?", (trace_id,)).fetchone()
        if t_row is None:
            return None
        s_rows = conn.execute(
            "SELECT * FROM spans WHERE trace_id = ? ORDER BY seq ASC, started_at ASC",
            (trace_id,),
        ).fetchall()
        summary = _row_to_trace_summary(t_row)
        spans = [_row_to_span(r) for r in s_rows]
        return TraceDetail(**summary.model_dump(), spans=spans)


def list_traces(
    q: str | None = None,
    status: str | None = None,
    flagged: bool | None = None,
    flag: str | None = None,
    tag: str | None = None,
    sort: str = "recent",
    limit: int = 25,
    offset: int = 0,
    db_path: str | None = None,
) -> tuple[list[TraceSummary], int]:
    order_map = {
        "recent": "started_at DESC",
        "cost": "total_cost_usd DESC, started_at DESC",
        "wasted": "wasted_cost_usd DESC, started_at DESC",
        "duration": "duration_ms DESC, started_at DESC",
    }
    order_by = order_map.get(sort, "started_at DESC")

    with get_conn(db_path) as conn:
        rows = conn.execute(f"SELECT * FROM traces ORDER BY {order_by}").fetchall()

    items = [_row_to_trace_summary(r) for r in rows]

    if status:
        items = [t for t in items if t.status == status]
    if flagged is True:
        items = [t for t in items if len(t.flags) > 0]
    elif flagged is False:
        items = [t for t in items if len(t.flags) == 0]
    if flag:
        items = [t for t in items if any(f.type == flag for f in t.flags)]
    if tag:
        items = [t for t in items if tag in t.tags]
    if q:
        q_low = q.strip().lower()
        if q_low:
            filtered: list[TraceSummary] = []
            for t in items:
                haystack = " ".join(
                    [
                        t.id.lower(),
                        t.name.lower(),
                        _json_dumps(t.input).lower(),
                        _json_dumps(t.output).lower(),
                        " ".join(t.tags).lower(),
                    ]
                )
                if q_low in haystack:
                    filtered.append(t)
            items = filtered

    total = len(items)
    sliced = items[max(0, offset) : max(0, offset) + max(1, limit)]
    return sliced, total


def delete_trace(trace_id: str, db_path: str | None = None) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM traces WHERE id = ?", (trace_id,))
        return cur.rowcount > 0


def delete_all_traces(db_path: str | None = None) -> int:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM spans")
        cur = conn.execute("DELETE FROM traces")
        return cur.rowcount


def update_trace_tags(trace_id: str, tags: list[str], db_path: str | None = None) -> TraceSummary | None:
    cleaned = [t.strip() for t in tags if t and t.strip()]
    with get_conn(db_path) as conn:
        cur = conn.execute(
            "UPDATE traces SET tags = ? WHERE id = ?",
            (_json_dumps(cleaned), trace_id),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM traces WHERE id = ?", (trace_id,)).fetchone()
        return _row_to_trace_summary(row) if row else None


def save_trace_diagnosis(trace_id: str, diagnosis: Diagnosis, db_path: str | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE traces SET diagnosis = ? WHERE id = ?",
            (_json_dumps(diagnosis.model_dump()), trace_id),
        )


def get_all_traces_with_spans(db_path: str | None = None) -> list[TraceDetail]:
    with get_conn(db_path) as conn:
        t_rows = conn.execute("SELECT * FROM traces ORDER BY started_at DESC").fetchall()
        s_rows = conn.execute("SELECT * FROM spans ORDER BY trace_id, seq ASC, started_at ASC").fetchall()

    spans_by_trace: dict[str, list[SpanOut]] = {}
    for sr in s_rows:
        sp = _row_to_span(sr)
        spans_by_trace.setdefault(sp.trace_id, []).append(sp)

    result: list[TraceDetail] = []
    for tr in t_rows:
        summary = _row_to_trace_summary(tr)
        result.append(TraceDetail(**summary.model_dump(), spans=spans_by_trace.get(summary.id, [])))
    return result
