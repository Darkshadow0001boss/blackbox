"""Side-by-side run comparison logic."""

from __future__ import annotations

import difflib
from collections import Counter

from .models import AlignmentRow, CompareResponse, DeltaMetric, SpanOut, ToolUsageItem, TraceDetail, TraceSummary


def _delta(a: float, b: float, round_digits: int = 4) -> DeltaMetric:
    diff = round(b - a, round_digits)
    if a == 0:
        pct = 0.0 if b == 0 else None
    else:
        pct = round(((b - a) / a) * 100.0, 1)
    return DeltaMetric(a=round(a, round_digits), b=round(b, round_digits), diff=diff, pct=pct)


def _to_summary(trace: TraceDetail) -> TraceSummary:
    data = trace.model_dump()
    data.pop("spans", None)
    return TraceSummary.model_validate(data)


def _flagged_span_ids(trace: TraceDetail) -> set[str]:
    ids: set[str] = set()
    for f in trace.flags:
        ids.update(f.span_ids)
    return ids


def _align_spans(a_trace: TraceDetail, b_trace: TraceDetail) -> list[AlignmentRow]:
    a_spans = sorted(a_trace.spans, key=lambda s: (s.seq, s.started_at))
    b_spans = sorted(b_trace.spans, key=lambda s: (s.seq, s.started_at))
    a_flagged = _flagged_span_ids(a_trace)
    b_flagged = _flagged_span_ids(b_trace)

    a_keys = [(s.kind, s.name) for s in a_spans]
    b_keys = [(s.kind, s.name) for s in b_spans]

    matcher = difflib.SequenceMatcher(None, a_keys, b_keys)
    rows: list[AlignmentRow] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for ai, bj in zip(range(i1, i2), range(j1, j2)):
                sa, sb = a_spans[ai], b_spans[bj]
                rows.append(
                    AlignmentRow(
                        a_seq=sa.seq,
                        b_seq=sb.seq,
                        a_span_id=sa.id,
                        b_span_id=sb.id,
                        name=sa.name,
                        kind=sa.kind,
                        a_status=sa.status,
                        b_status=sb.status,
                        a_cost_usd=sa.cost_usd,
                        b_cost_usd=sb.cost_usd,
                        a_duration_ms=sa.duration_ms,
                        b_duration_ms=sb.duration_ms,
                        a_flagged=sa.id in a_flagged,
                        b_flagged=sb.id in b_flagged,
                        change="matched",
                    )
                )
        elif tag == "replace":
            common = min(i2 - i1, j2 - j1)
            for k in range(common):
                sa = a_spans[i1 + k]
                sb = b_spans[j1 + k]
                if sa.kind == sb.kind and sa.name == sb.name:
                    rows.append(
                        AlignmentRow(
                            a_seq=sa.seq,
                            b_seq=sb.seq,
                            a_span_id=sa.id,
                            b_span_id=sb.id,
                            name=sa.name,
                            kind=sa.kind,
                            a_status=sa.status,
                            b_status=sb.status,
                            a_cost_usd=sa.cost_usd,
                            b_cost_usd=sb.cost_usd,
                            a_duration_ms=sa.duration_ms,
                            b_duration_ms=sb.duration_ms,
                            a_flagged=sa.id in a_flagged,
                            b_flagged=sb.id in b_flagged,
                            change="matched",
                        )
                    )
                else:
                    rows.append(_removed_row(sa, sa.id in a_flagged))
                    rows.append(_added_row(sb, sb.id in b_flagged))
            for ai in range(i1 + common, i2):
                sa = a_spans[ai]
                rows.append(_removed_row(sa, sa.id in a_flagged))
            for bj in range(j1 + common, j2):
                sb = b_spans[bj]
                rows.append(_added_row(sb, sb.id in b_flagged))
        elif tag == "delete":
            for ai in range(i1, i2):
                sa = a_spans[ai]
                rows.append(_removed_row(sa, sa.id in a_flagged))
        elif tag == "insert":
            for bj in range(j1, j2):
                sb = b_spans[bj]
                rows.append(_added_row(sb, sb.id in b_flagged))

    return rows


def _removed_row(sa: SpanOut, flagged: bool) -> AlignmentRow:
    return AlignmentRow(
        a_seq=sa.seq,
        b_seq=None,
        a_span_id=sa.id,
        b_span_id=None,
        name=sa.name,
        kind=sa.kind,
        a_status=sa.status,
        b_status=None,
        a_cost_usd=sa.cost_usd,
        b_cost_usd=None,
        a_duration_ms=sa.duration_ms,
        b_duration_ms=None,
        a_flagged=flagged,
        b_flagged=False,
        change="removed",
    )


def _added_row(sb: SpanOut, flagged: bool) -> AlignmentRow:
    return AlignmentRow(
        a_seq=None,
        b_seq=sb.seq,
        a_span_id=None,
        b_span_id=sb.id,
        name=sb.name,
        kind=sb.kind,
        a_status=None,
        b_status=sb.status,
        a_cost_usd=None,
        b_cost_usd=sb.cost_usd,
        a_duration_ms=None,
        b_duration_ms=sb.duration_ms,
        a_flagged=False,
        b_flagged=flagged,
        change="added",
    )


def compare_traces(a_trace: TraceDetail, b_trace: TraceDetail) -> CompareResponse:
    """Compare two traces (baseline A vs candidate B) and produce deltas, alignment, and verdict."""
    a_tool_err = sum(1 for s in a_trace.spans if s.kind == "tool" and s.status == "error")
    b_tool_err = sum(1 for s in b_trace.spans if s.kind == "tool" and s.status == "error")

    deltas = {
        "cost_usd": _delta(a_trace.total_cost_usd, b_trace.total_cost_usd, 4),
        "tokens_in": _delta(a_trace.total_tokens_in, b_trace.total_tokens_in, 0),
        "tokens_out": _delta(a_trace.total_tokens_out, b_trace.total_tokens_out, 0),
        "span_count": _delta(a_trace.span_count, b_trace.span_count, 0),
        "duration_ms": _delta(a_trace.duration_ms, b_trace.duration_ms, 0),
        "wasted_cost_usd": _delta(a_trace.wasted_cost_usd, b_trace.wasted_cost_usd, 4),
        "flag_count": _delta(len(a_trace.flags), len(b_trace.flags), 0),
        "tool_error_count": _delta(a_tool_err, b_tool_err, 0),
    }

    a_flag_types = {f.type for f in a_trace.flags}
    b_flag_types = {f.type for f in b_trace.flags}
    flags_resolved = sorted(a_flag_types - b_flag_types)
    flags_introduced = sorted(b_flag_types - a_flag_types)

    a_crit = {f.type for f in a_trace.flags if f.severity == "critical"}
    b_crit = {f.type for f in b_trace.flags if f.severity == "critical"}
    new_critical = bool(b_crit - a_crit)

    a_tools = Counter(s.name for s in a_trace.spans if s.kind == "tool")
    b_tools = Counter(s.name for s in b_trace.spans if s.kind == "tool")
    all_tool_names = sorted(set(a_tools) | set(b_tools))
    tool_usage = [ToolUsageItem(name=n, a=a_tools[n], b=b_tools[n]) for n in all_tool_names]

    cost_down = b_trace.total_cost_usd < a_trace.total_cost_usd
    steps_down = b_trace.span_count < a_trace.span_count
    flags_down = len(b_trace.flags) < len(a_trace.flags)
    cost_pct = deltas["cost_usd"].pct

    if new_critical or (cost_pct is not None and cost_pct > 10.0) or (a_trace.total_cost_usd == 0 and b_trace.total_cost_usd > 0.01):
        verdict = "regressed"
    elif (cost_down or b_trace.total_cost_usd == a_trace.total_cost_usd) and (steps_down or flags_down) and not new_critical:
        if cost_down or steps_down or flags_down:
            verdict = "improved"
        else:
            verdict = "unchanged"
    elif (
        deltas["cost_usd"].diff == 0
        and deltas["span_count"].diff == 0
        and deltas["flag_count"].diff == 0
    ):
        verdict = "unchanged"
    else:
        verdict = "mixed"

    parts: list[str] = []
    if cost_pct is not None:
        if cost_pct < 0:
            parts.append(f"Run B cost {abs(cost_pct):.1f}% less")
        elif cost_pct > 0:
            parts.append(f"Run B cost {cost_pct:.1f}% more")
        else:
            parts.append("Run B cost the same")

    step_pct = deltas["span_count"].pct
    if step_pct is not None and step_pct != 0:
        direction = "fewer" if step_pct < 0 else "more"
        parts.append(f"used {abs(step_pct):.0f}% {direction} steps")

    headline = " and ".join(parts) if parts else "Runs compared"
    if flags_resolved:
        headline += f"; resolved: {', '.join(flags_resolved)}"
    if flags_introduced:
        headline += f"; introduced: {', '.join(flags_introduced)}"

    return CompareResponse(
        a=_to_summary(a_trace),
        b=_to_summary(b_trace),
        deltas=deltas,
        flags_resolved=flags_resolved,
        flags_introduced=flags_introduced,
        tool_usage=tool_usage,
        alignment=_align_spans(a_trace, b_trace),
        verdict=verdict,
        headline=headline,
    )
