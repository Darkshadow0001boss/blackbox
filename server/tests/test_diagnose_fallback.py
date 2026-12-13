"""Tests for offline heuristic diagnosis, Claude malformed-response fallback, and MCP tools."""

from __future__ import annotations

import sys
import types
import uuid
from pathlib import Path

import pytest

from blackbox_server import mcp_server
from blackbox_server.db import get_trace_detail, init_db
from blackbox_server.diagnose import diagnose_trace
from blackbox_server.ingest import ingest_payload
from blackbox_server.models import Diagnosis, IngestPayload, SpanIn, TraceIn


@pytest.fixture()
def seeded_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    db_file = str(tmp_path / "test_diag.db")
    monkeypatch.setenv("BLACKBOX_DB", db_file)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    init_db(db_file)

    trace_id = uuid.uuid4().hex
    spans = []
    for i in range(4):
        spans.append(
            SpanIn(
                id=f"sp-llm-{i}",
                trace_id=trace_id,
                seq=i * 2,
                kind="llm",
                name="claude-sonnet-4",
                input={"q": f"turn {i}"},
                output="call web_search",
                status="ok",
                started_at=1000.0 + i * 2,
                ended_at=1000.5 + i * 2,
                duration_ms=500,
                model="claude-sonnet-4",
                tokens_in=2000,
                tokens_out=200,
                cost_usd=0.25,
            )
        )
        spans.append(
            SpanIn(
                id=f"sp-tool-{i}",
                trace_id=trace_id,
                seq=i * 2 + 1,
                kind="tool",
                name="web_search",
                input={"query": "same query"},
                output={"error": "429 Too Many Requests"},
                error="429 Too Many Requests",
                status="error",
                started_at=1000.6 + i * 2,
                ended_at=1000.8 + i * 2,
                duration_ms=200,
                cost_usd=0.0,
            )
        )

    ingest_payload(
        IngestPayload(
            traces=[
                TraceIn(
                    id=trace_id,
                    name="broken_agent",
                    input={"task": "Find revenue"},
                    output="Revenue is $4.50 billion and margin 19.2%.",
                    status="success",
                    started_at=1000.0,
                    ended_at=1010.0,
                )
            ],
            spans=spans,
        ),
        db_path=db_file,
    )
    return db_file, trace_id


def test_heuristic_diagnosis_without_api_key(seeded_db: tuple[str, str]) -> None:
    db_file, trace_id = seeded_db
    trace = get_trace_detail(trace_id, db_path=db_file)
    assert trace is not None

    diag = diagnose_trace(trace, force=True, db_path=db_file)
    assert isinstance(diag, Diagnosis)
    assert diag.source == "heuristic"
    assert diag.root_cause.span_seq in {s.seq for s in trace.spans}
    assert len(diag.issues) >= 1
    assert len(diag.fixes) >= 1
    assert diag.estimated_savings_usd_per_run > 0


def test_malformed_claude_response_falls_back_gracefully(
    seeded_db: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file, trace_id = seeded_db
    trace = get_trace_detail(trace_id, db_path=db_file)
    assert trace is not None

    class _FakeBlock:
        type = "text"
        text = "NOT VALID JSON AT ALL"

    class _FakeResp:
        content = [_FakeBlock()]

    class _FakeMessages:
        def create(self, **kwargs: object) -> _FakeResp:
            return _FakeResp()

    class _FakeAnthropic:
        def __init__(self, api_key: str) -> None:
            self.messages = _FakeMessages()

    fake_mod = types.ModuleType("anthropic")
    fake_mod.Anthropic = _FakeAnthropic  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "anthropic", fake_mod)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-fake")

    diag = diagnose_trace(trace, force=True, db_path=db_file)
    assert diag.source == "heuristic"
    assert diag.note is not None and "Claude fallback" in diag.note
    assert len(diag.fixes) >= 1


def test_mcp_server_tools_against_seeded_db(seeded_db: tuple[str, str]) -> None:
    _db_file, trace_id = seeded_db

    failed = mcp_server.list_failed_traces(limit=10)
    assert len(failed) >= 1
    assert any(item["id"] == trace_id for item in failed)

    summary = mcp_server.get_trace_summary(trace_id)
    assert "broken_agent" in summary
    assert "web_search" in summary

    diag = mcp_server.get_diagnosis(trace_id)
    assert diag["source"] == "heuristic"
    assert len(diag["fixes"]) >= 1

    similar = mcp_server.search_similar_failures("429 loop", limit=5)
    assert len(similar) >= 1
    assert similar[0]["id"] == trace_id

    lessons = mcp_server.get_lessons()
    assert lessons["total_traces_analyzed"] >= 1
    assert lessons["diagnosed_traces"] >= 1
    assert len(lessons["top_recurring_flags"]) >= 1
    assert len(lessons["recommended_lessons"]) >= 1
