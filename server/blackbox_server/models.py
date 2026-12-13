"""Pydantic v2 models for BlackBox API and internal processing."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

TraceStatus = Literal["running", "success", "error"]
SpanStatus = Literal["running", "ok", "error"]
SpanKind = Literal["llm", "tool", "agent", "retriever", "custom"]
FlagSeverity = Literal["info", "warning", "critical"]
FlagType = Literal[
    "loop",
    "ignored_error",
    "retry_storm",
    "cost_spike",
    "step_explosion",
    "slow_step",
    "ungrounded_output",
    "context_bloat",
    "empty_output",
    "error_in_output",
]


class Flag(BaseModel):
    id: str
    type: FlagType
    severity: FlagSeverity
    title: str
    description: str
    span_ids: list[str] = Field(default_factory=list)
    wasted_cost_usd: float = 0.0
    wasted_tokens: int = 0


class DiagnosisRootCause(BaseModel):
    span_seq: int = 0
    span_id: str | None = None
    title: str = "Unknown root cause"
    explanation: str = ""


class DiagnosisIssue(BaseModel):
    title: str
    severity: FlagSeverity = "warning"
    span_seqs: list[int] = Field(default_factory=list)
    explanation: str = ""


class DiagnosisFix(BaseModel):
    title: str
    target: Literal["prompt", "tool", "code", "config"] = "code"
    description: str = ""
    suggested_change: str = ""
    expected_impact: str = ""


class Diagnosis(BaseModel):
    source: Literal["claude", "heuristic"] = "heuristic"
    model: str = "heuristic-v1"
    generated_at: float = 0.0
    summary: str = ""
    root_cause: DiagnosisRootCause = Field(default_factory=DiagnosisRootCause)
    issues: list[DiagnosisIssue] = Field(default_factory=list)
    fixes: list[DiagnosisFix] = Field(default_factory=list)
    estimated_savings_usd_per_run: float = 0.0
    confidence: Literal["high", "medium", "low"] = "medium"
    note: str | None = None


class SpanIn(BaseModel):
    id: str
    trace_id: str
    parent_id: str | None = None
    seq: int = 0
    kind: SpanKind = "custom"
    name: str
    input: Any = None
    output: Any = None
    error: str | None = None
    status: SpanStatus = "ok"
    started_at: float
    ended_at: float | None = None
    duration_ms: int = 0
    model: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class SpanOut(SpanIn):
    pass


class TraceIn(BaseModel):
    id: str
    name: str
    input: Any = None
    output: Any = None
    status: TraceStatus = "running"
    started_at: float
    ended_at: float | None = None
    duration_ms: int = 0
    total_cost_usd: float = 0.0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    span_count: int = 0
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TraceSummary(BaseModel):
    id: str
    name: str
    input: Any = None
    output: Any = None
    status: TraceStatus
    started_at: float
    ended_at: float | None = None
    duration_ms: int = 0
    total_cost_usd: float = 0.0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    span_count: int = 0
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    flags: list[Flag] = Field(default_factory=list)
    wasted_cost_usd: float = 0.0
    diagnosis: Diagnosis | None = None


class TraceDetail(TraceSummary):
    spans: list[SpanOut] = Field(default_factory=list)


class TraceListResponse(BaseModel):
    traces: list[TraceSummary]
    total: int


class IngestPayload(BaseModel):
    traces: list[TraceIn] = Field(default_factory=list)
    spans: list[SpanIn] = Field(default_factory=list)


class IngestResponse(BaseModel):
    ok: bool = True
    traces_upserted: int
    spans_upserted: int


class DiagnoseRequest(BaseModel):
    force: bool = False


class TagsUpdateRequest(BaseModel):
    tags: list[str] = Field(default_factory=list)


class DeltaMetric(BaseModel):
    a: float
    b: float
    diff: float
    pct: float | None = None


class ToolUsageItem(BaseModel):
    name: str
    a: int
    b: int


class AlignmentRow(BaseModel):
    a_seq: int | None = None
    b_seq: int | None = None
    a_span_id: str | None = None
    b_span_id: str | None = None
    name: str
    kind: str
    a_status: str | None = None
    b_status: str | None = None
    a_cost_usd: float | None = None
    b_cost_usd: float | None = None
    a_duration_ms: int | None = None
    b_duration_ms: int | None = None
    a_flagged: bool = False
    b_flagged: bool = False
    change: Literal["matched", "removed", "added"]


class CompareResponse(BaseModel):
    a: TraceSummary
    b: TraceSummary
    deltas: dict[str, DeltaMetric]
    flags_resolved: list[str]
    flags_introduced: list[str]
    tool_usage: list[ToolUsageItem]
    alignment: list[AlignmentRow]
    verdict: Literal["improved", "regressed", "mixed", "unchanged"]
    headline: str


class StatsBucket(BaseModel):
    bucket_start: float
    bucket_end: float
    label: str
    total_cost_usd: float
    wasted_cost_usd: float
    trace_count: int


class StatsResponse(BaseModel):
    total_traces: int
    total_cost_usd: float
    total_wasted_cost_usd: float
    wasted_pct: float
    flagged_traces: int
    flagged_pct: float
    error_traces: int
    error_rate: float
    avg_cost_usd: float
    flag_counts: dict[str, int]
    time_series: list[StatsBucket]
    most_wasteful: list[TraceSummary]
