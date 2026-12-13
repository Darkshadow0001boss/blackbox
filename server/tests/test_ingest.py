"""Tests for ingest upsert behavior, aggregate recomputation, and wasted cost deduplication."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from blackbox_server.db import get_trace_detail, init_db
from blackbox_server.ingest import ingest_payload
from blackbox_server.models import IngestPayload, SpanIn, TraceIn


@pytest.fixture()
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    db_file = str(tmp_path / "test_ingest.db")
    monkeypatch.setenv("BLACKBOX_DB", db_file)
    init_db(db_file)
    return db_file


def test_upsert_span_and_aggregate_recomputation(temp_db: str) -> None:
    trace_id = uuid.uuid4().hex
    span_id = uuid.uuid4().hex

    # 1. Send running trace and running span
    ingest_payload(
        IngestPayload(
            traces=[
                TraceIn(
                    id=trace_id,
                    name="upsert_agent",
                    input={"task": "hello"},
                    status="running",
                    started_at=1000.0,
                )
            ],
            spans=[
                SpanIn(
                    id=span_id,
                    trace_id=trace_id,
                    seq=0,
                    kind="llm",
                    name="claude-sonnet-4",
                    status="running",
                    started_at=1000.1,
                    model="claude-sonnet-4",
                )
            ],
        ),
        db_path=temp_db,
    )

    mid = get_trace_detail(trace_id, db_path=temp_db)
    assert mid is not None
    assert mid.status == "running"
    assert mid.span_count == 1
    assert mid.spans[0].status == "running"

    # 2. Send completed span and completed trace (upsert updates in place)
    ingest_payload(
        IngestPayload(
            traces=[
                TraceIn(
                    id=trace_id,
                    name="upsert_agent",
                    input={"task": "hello"},
                    output="world!",
                    status="success",
                    started_at=1000.0,
                    ended_at=1001.5,
                    duration_ms=1500,
                )
            ],
            spans=[
                SpanIn(
                    id=span_id,
                    trace_id=trace_id,
                    seq=0,
                    kind="llm",
                    name="claude-sonnet-4",
                    input={"prompt": "hi"},
                    output="world!",
                    status="ok",
                    started_at=1000.1,
                    ended_at=1001.4,
                    duration_ms=1300,
                    model="claude-sonnet-4",
                    tokens_in=500,
                    tokens_out=100,
                    cost_usd=0.003,
                )
            ],
        ),
        db_path=temp_db,
    )

    done = get_trace_detail(trace_id, db_path=temp_db)
    assert done is not None
    assert done.status == "success"
    assert done.span_count == 1
    assert done.total_tokens_in == 500
    assert done.total_tokens_out == 100
    assert abs(done.total_cost_usd - 0.003) < 1e-8
    assert done.spans[0].status == "ok"


def test_wasted_cost_deduplication_across_flags(temp_db: str) -> None:
    trace_id = uuid.uuid4().hex
    spans: list[SpanIn] = []
    seq = 0
    # 4 identical failing paid tool calls + 3 intervening llm calls -> triggers loop, retry_storm, ignored_error
    for i in range(4):
        spans.append(
            SpanIn(
                id=f"tool-{i}",
                trace_id=trace_id,
                seq=seq,
                kind="tool",
                name="paid_search",
                input={"q": "same query"},
                output={"error": "429 rate limit"},
                error="429 rate limit",
                status="error",
                started_at=2000.0 + seq * 0.2,
                ended_at=2000.1 + seq * 0.2,
                duration_ms=100,
                cost_usd=0.05,
            )
        )
        seq += 1
        if i < 3:
            spans.append(
                SpanIn(
                    id=f"llm-{i}",
                    trace_id=trace_id,
                    seq=seq,
                    kind="llm",
                    name="claude-sonnet-4",
                    input={"msg": f"step {i}"},
                    output="try again",
                    status="ok",
                    started_at=2000.0 + seq * 0.2,
                    ended_at=2000.15 + seq * 0.2,
                    duration_ms=150,
                    tokens_in=1000,
                    tokens_out=100,
                    cost_usd=0.10,
                )
            )
            seq += 1

    ingest_payload(
        IngestPayload(
            traces=[
                TraceIn(
                    id=trace_id,
                    name="dedup_test",
                    input={"task": "search"},
                    output="Done",
                    status="success",
                    started_at=2000.0,
                    ended_at=2003.0,
                )
            ],
            spans=spans,
        ),
        db_path=temp_db,
    )

    detail = get_trace_detail(trace_id, db_path=temp_db)
    assert detail is not None
    # Total cost = 4*0.05 + 3*0.10 = 0.50
    assert abs(detail.total_cost_usd - 0.50) < 1e-6
    flag_types = {f.type for f in detail.flags}
    assert {"loop", "retry_storm", "ignored_error"}.issubset(flag_types)
    # Sum of raw flag wasted_cost_usd exceeds total_cost_usd due to overlapping spans,
    # but deduplicated trace.wasted_cost_usd must never exceed total_cost_usd.
    raw_sum = sum(f.wasted_cost_usd for f in detail.flags)
    assert raw_sum > detail.wasted_cost_usd
    assert detail.wasted_cost_usd <= detail.total_cost_usd + 1e-9
    assert detail.wasted_cost_usd > 0.30
