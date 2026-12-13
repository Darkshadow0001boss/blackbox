"""Tests for run comparison deltas, verdict logic, and step alignment."""

from __future__ import annotations

from blackbox_server.compare import compare_traces
from blackbox_server.models import Flag, SpanOut, TraceDetail


def _build_trace(
    trace_id: str,
    cost: float,
    wasted: float,
    spans: list[SpanOut],
    flags: list[Flag],
) -> TraceDetail:
    return TraceDetail(
        id=trace_id,
        name="research_agent",
        input={"task": "Acme revenue"},
        output="Summary",
        status="success",
        started_at=1000.0,
        ended_at=1005.0,
        duration_ms=5000,
        total_cost_usd=cost,
        total_tokens_in=sum(s.tokens_in for s in spans),
        total_tokens_out=sum(s.tokens_out for s in spans),
        span_count=len(spans),
        tags=[],
        metadata={},
        flags=flags,
        wasted_cost_usd=wasted,
        diagnosis=None,
        spans=spans,
    )


def _sp(tid: str, seq: int, kind: str, name: str, cost: float = 0.0, status: str = "ok") -> SpanOut:
    return SpanOut(
        id=f"{tid}-{seq}",
        trace_id=tid,
        seq=seq,
        kind=kind,  # type: ignore[arg-type]
        name=name,
        status=status,  # type: ignore[arg-type]
        started_at=1000.0 + seq,
        ended_at=1000.5 + seq,
        duration_ms=500,
        cost_usd=cost,
        tokens_in=1000 if kind == "llm" else 0,
        tokens_out=100 if kind == "llm" else 0,
    )


def test_compare_improved_verdict_and_alignment() -> None:
    a_spans = [
        _sp("a", 0, "llm", "claude", cost=0.50),
        _sp("a", 1, "tool", "web_search", status="error"),
        _sp("a", 2, "llm", "claude", cost=0.50),
        _sp("a", 3, "tool", "web_search", status="error"),
        _sp("a", 4, "llm", "claude", cost=1.00),
    ]
    a_flags = [
        Flag(id="f1", type="loop", severity="critical", title="Loop", description="Looped", span_ids=["a-2", "a-3"]),
        Flag(id="f2", type="ignored_error", severity="critical", title="Ignored", description="Ignored", span_ids=["a-1"]),
    ]
    trace_a = _build_trace("a", cost=2.00, wasted=1.80, spans=a_spans, flags=a_flags)

    b_spans = [
        _sp("b", 0, "llm", "claude", cost=0.05),
        _sp("b", 1, "tool", "news_lookup", status="ok"),
        _sp("b", 2, "llm", "claude", cost=0.05),
    ]
    trace_b = _build_trace("b", cost=0.10, wasted=0.0, spans=b_spans, flags=[])

    res = compare_traces(trace_a, trace_b)
    assert res.verdict == "improved"
    assert res.deltas["cost_usd"].pct == -95.0
    assert res.deltas["span_count"].diff == -2
    assert res.flags_resolved == ["ignored_error", "loop"]
    assert res.flags_introduced == []
    assert any(r.change == "removed" and r.a_flagged for r in res.alignment)
    assert any(r.change == "added" and r.name == "news_lookup" for r in res.alignment)


def test_compare_regressed_on_cost_or_new_critical_flag() -> None:
    a_spans = [_sp("a", 0, "llm", "claude", cost=0.10)]
    b_spans = [_sp("b", 0, "llm", "claude", cost=0.50)]
    trace_a = _build_trace("a", cost=0.10, wasted=0.0, spans=a_spans, flags=[])
    trace_b = _build_trace("b", cost=0.50, wasted=0.0, spans=b_spans, flags=[])

    res = compare_traces(trace_a, trace_b)
    assert res.verdict == "regressed"
    assert res.deltas["cost_usd"].pct == 400.0
