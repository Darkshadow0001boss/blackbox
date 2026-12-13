"""Unit tests for all 10 deterministic detectors and healthy-trace non-firing."""

from __future__ import annotations

import time
import uuid

from blackbox_server.detectors import (
    detect_context_bloat,
    detect_cost_spike,
    detect_empty_output,
    detect_error_in_output,
    detect_ignored_error,
    detect_loop,
    detect_retry_storm,
    detect_slow_step,
    detect_step_explosion,
    detect_ungrounded_output,
    run_all_detectors,
)
from blackbox_server.models import SpanOut, TraceSummary


def _trace(**overrides: object) -> TraceSummary:
    defaults = {
        "id": uuid.uuid4().hex,
        "name": "test_agent",
        "input": {"task": "Check status"},
        "output": "Everything looks healthy with 0 issues.",
        "status": "success",
        "started_at": 1700000000.0,
        "ended_at": 1700000005.0,
        "duration_ms": 5000,
        "total_cost_usd": 0.05,
        "total_tokens_in": 1000,
        "total_tokens_out": 200,
        "span_count": 3,
        "tags": [],
        "metadata": {},
        "flags": [],
        "wasted_cost_usd": 0.0,
        "diagnosis": None,
    }
    defaults.update(overrides)
    return TraceSummary(**defaults)  # type: ignore[arg-type]


def _span(trace_id: str, seq: int, **overrides: object) -> SpanOut:
    defaults = {
        "id": f"sp-{seq}-{uuid.uuid4().hex[:6]}",
        "trace_id": trace_id,
        "parent_id": None,
        "seq": seq,
        "kind": "tool",
        "name": "web_search",
        "input": {"query": f"query {seq}"},
        "output": {"ok": True},
        "error": None,
        "status": "ok",
        "started_at": 1700000000.0 + seq,
        "ended_at": 1700000000.5 + seq,
        "duration_ms": 500,
        "model": None,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": 0.0,
        "metadata": {},
    }
    defaults.update(overrides)
    return SpanOut(**defaults)  # type: ignore[arg-type]


def test_healthy_trace_triggers_no_flags() -> None:
    tr = _trace(
        input={"task": "Fetch Acme Q3 revenue"},
        output="Acme Q3 revenue was $3.41 billion per https://finance.example.com/acme.",
        total_cost_usd=0.04,
    )
    tid = tr.id
    spans = [
        _span(tid, 0, kind="llm", name="claude-sonnet-4", model="claude-sonnet-4", tokens_in=800, tokens_out=120, cost_usd=0.02, input="Search Acme Q3 revenue", output="Calling web_search"),
        _span(tid, 1, kind="tool", name="web_search", input={"query": "Acme Q3 revenue"}, output={"rev": "$3.41 billion", "url": "https://finance.example.com/acme"}),
        _span(tid, 2, kind="llm", name="claude-sonnet-4", model="claude-sonnet-4", tokens_in=1100, tokens_out=150, cost_usd=0.02, input="Summarize", output="Acme Q3 revenue was $3.41 billion."),
    ]
    flags = run_all_detectors(tr, spans)
    assert flags == []


def test_detect_exact_loop_and_wasted_cost() -> None:
    tr = _trace(total_cost_usd=0.30)
    tid = tr.id
    spans = [
        _span(tid, 0, kind="tool", name="web_search", input={"query": "Acme Revenue"}, cost_usd=0.0),
        _span(tid, 1, kind="llm", name="claude", tokens_in=1000, tokens_out=200, cost_usd=0.10),
        _span(tid, 2, kind="tool", name="web_search", input={"query": "  acme revenue "}, cost_usd=0.0),
        _span(tid, 3, kind="llm", name="claude", tokens_in=1200, tokens_out=200, cost_usd=0.20),
        _span(tid, 4, kind="tool", name="web_search", input={"query": "ACME REVENUE"}, cost_usd=0.0),
    ]
    flags = detect_loop(tr, spans)
    assert len(flags) == 1
    assert flags[0].type == "loop"
    assert flags[0].severity == "critical"
    assert abs(flags[0].wasted_cost_usd - 0.30) < 1e-6
    assert flags[0].wasted_tokens == 2600


def test_detect_near_duplicate_loop() -> None:
    tr = _trace(total_cost_usd=0.50)
    tid = tr.id
    spans = []
    queries = [
        "Acme Corp quarterly revenue report",
        "Acme Corp quarterly revenue results",
        "Acme Corp quarterly revenue summary",
        "Acme Corp quarterly revenue figures",
        "Acme Corp quarterly revenue details",
    ]
    seq = 0
    for q in queries:
        spans.append(_span(tid, seq, kind="llm", name="claude", tokens_in=1000, tokens_out=100, cost_usd=0.10))
        seq += 1
        spans.append(_span(tid, seq, kind="tool", name="web_search", input={"query": q}))
        seq += 1

    flags = detect_loop(tr, spans)
    assert len(flags) == 1
    assert flags[0].type == "loop"
    assert "5×" in flags[0].title


def test_detect_ignored_error() -> None:
    tr = _trace(output="Acme revenue grew strongly this quarter.", status="success")
    tid = tr.id
    spans = [
        _span(tid, 0, kind="tool", name="web_search", status="error", error="429 Too Many Requests"),
        _span(tid, 1, kind="llm", name="claude", input={"messages": [{"role": "user", "content": "Continue search"}]}, cost_usd=0.05),
    ]
    flags = detect_ignored_error(tr, spans)
    assert len(flags) == 1
    assert flags[0].type == "ignored_error"
    assert flags[0].severity == "critical"


def test_detect_retry_storm() -> None:
    tr = _trace(total_cost_usd=0.30)
    tid = tr.id
    spans = [
        _span(tid, 0, kind="tool", name="stripe_api", status="error", error="503", started_at=100.0, cost_usd=0.10),
        _span(tid, 1, kind="tool", name="stripe_api", status="error", error="503", started_at=100.5, cost_usd=0.10),
        _span(tid, 2, kind="tool", name="stripe_api", status="error", error="503", started_at=101.0, cost_usd=0.10),
    ]
    flags = detect_retry_storm(tr, spans)
    assert len(flags) == 1
    assert flags[0].type == "retry_storm"
    assert abs(flags[0].wasted_cost_usd - 0.20) < 1e-6


def test_detect_cost_spike() -> None:
    tr = _trace(total_cost_usd=0.82)
    tid = tr.id
    spans = [
        _span(tid, 0, kind="llm", name="haiku", cost_usd=0.002),
        _span(tid, 1, kind="llm", name="haiku", cost_usd=0.002),
        _span(tid, 2, kind="llm", name="opus", cost_usd=0.816),
    ]
    flags = detect_cost_spike(tr, spans)
    # Per-step spike and total-cost alert both fire, but are merged into ONE flag per run.
    assert len(flags) == 1
    assert flags[0].type == "cost_spike"
    assert "opus" in flags[0].title.lower() or "High run cost" in flags[0].title
    assert len(flags[0].span_ids) >= 1


def test_detect_step_explosion() -> None:
    tr = _trace(span_count=45)
    tid = tr.id
    spans = [_span(tid, i, kind="custom", name="step") for i in range(45)]
    flags = detect_step_explosion(tr, spans)
    assert len(flags) == 1
    assert flags[0].severity == "warning"

    spans_80 = [_span(tid, i, kind="custom", name="step") for i in range(80)]
    flags_crit = detect_step_explosion(_trace(span_count=80), spans_80)
    assert flags_crit[0].severity == "critical"


def test_detect_slow_step() -> None:
    tr = _trace()
    tid = tr.id
    spans = [
        _span(tid, 0, duration_ms=200),
        _span(tid, 1, duration_ms=250),
        _span(tid, 2, name="ocr_parse", duration_ms=14500),
    ]
    flags = detect_slow_step(tr, spans)
    assert len(flags) == 1
    assert flags[0].type == "slow_step"


def test_detect_ungrounded_output() -> None:
    tr = _trace(
        output="Revenue hit $4.82 billion (up 12.7%). Source: https://fake.example.com/q3",
        status="success",
    )
    tid = tr.id
    # Case 1: successful tool output without those numbers/URL -> warning
    spans_ok = [_span(tid, 0, kind="tool", status="ok", output={"note": "No data available"})]
    flags_warn = detect_ungrounded_output(tr, spans_ok)
    assert len(flags_warn) == 1
    assert flags_warn[0].type == "ungrounded_output"
    assert flags_warn[0].severity == "warning"

    # Case 2: all tools errored yet specific numbers asserted -> critical
    spans_err = [_span(tid, 0, kind="tool", status="error", error="429", output={"error": "429"})]
    flags_crit = detect_ungrounded_output(tr, spans_err)
    assert len(flags_crit) == 1
    assert flags_crit[0].severity == "critical"


def test_detect_context_bloat() -> None:
    tr = _trace()
    tid = tr.id
    spans = [
        _span(tid, i, kind="llm", name="claude", tokens_in=1000 * (i + 1))
        for i in range(5)
    ]
    flags = detect_context_bloat(tr, spans)
    assert len(flags) == 1
    assert flags[0].type == "context_bloat"
    assert flags[0].severity == "info"


def test_detect_empty_output_and_error_in_output() -> None:
    tr_empty = _trace(output="", status="success")
    flags_empty = detect_empty_output(tr_empty, [_span(tr_empty.id, 0)])
    assert len(flags_empty) == 1
    assert flags_empty[0].type == "empty_output"

    tr_apology = _trace(output="I apologize, I am unable to fetch the report.", status="success")
    flags_apology = detect_error_in_output(
        tr_apology,
        [_span(tr_apology.id, 0, kind="tool", status="error", error="500 Internal Error")],
    )
    assert len(flags_apology) == 1
    assert flags_apology[0].type == "error_in_output"
