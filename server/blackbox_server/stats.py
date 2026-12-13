"""Dashboard statistics aggregation."""

from __future__ import annotations

from collections import Counter
from datetime import datetime

from .db import list_traces
from .models import StatsBucket, StatsResponse


def compute_stats(db_path: str | None = None) -> StatsResponse:
    traces, total = list_traces(limit=10_000, offset=0, sort="recent", db_path=db_path)

    if total == 0:
        return StatsResponse(
            total_traces=0,
            total_cost_usd=0.0,
            total_wasted_cost_usd=0.0,
            wasted_pct=0.0,
            flagged_traces=0,
            flagged_pct=0.0,
            error_traces=0,
            error_rate=0.0,
            avg_cost_usd=0.0,
            flag_counts={},
            time_series=[],
            most_wasteful=[],
        )

    total_cost = round(sum(t.total_cost_usd for t in traces), 6)
    total_wasted = round(sum(t.wasted_cost_usd for t in traces), 6)
    wasted_pct = round((total_wasted / total_cost) * 100.0, 1) if total_cost > 0 else 0.0

    flagged_traces = sum(1 for t in traces if len(t.flags) > 0)
    flagged_pct = round((flagged_traces / total) * 100.0, 1)

    error_traces = sum(1 for t in traces if t.status == "error")
    error_rate = round((error_traces / total) * 100.0, 1)
    avg_cost = round(total_cost / total, 6)

    flag_counter: Counter[str] = Counter()
    for t in traces:
        for ftype in {f.type for f in t.flags}:  # count runs per flag type, not raw flags
            flag_counter[ftype] += 1

    # 14-bucket time series across the data's time range
    min_ts = min(t.started_at for t in traces)
    max_ts = max(t.started_at for t in traces)
    if max_ts <= min_ts:
        max_ts = min_ts + 14 * 3600.0

    num_buckets = 14
    span_sec = max(1.0, max_ts - min_ts)
    step = span_sec / num_buckets

    buckets: list[StatsBucket] = []
    for i in range(num_buckets):
        b_start = min_ts + i * step
        b_end = min_ts + (i + 1) * step if i < num_buckets - 1 else max_ts + 1e-6
        in_bucket = [
            t
            for t in traces
            if (b_start <= t.started_at < b_end) or (i == num_buckets - 1 and t.started_at == max_ts)
        ]
        dt = datetime.fromtimestamp(b_start)
        label = dt.strftime("%m/%d %H:%M") if span_sec >= 86_400 else dt.strftime("%H:%M")
        buckets.append(
            StatsBucket(
                bucket_start=b_start,
                bucket_end=b_end,
                label=label,
                total_cost_usd=round(sum(t.total_cost_usd for t in in_bucket), 6),
                wasted_cost_usd=round(sum(t.wasted_cost_usd for t in in_bucket), 6),
                trace_count=len(in_bucket),
            )
        )

    most_wasteful = sorted(
        traces,
        key=lambda t: (t.wasted_cost_usd, len(t.flags), t.total_cost_usd),
        reverse=True,
    )[:5]

    return StatsResponse(
        total_traces=total,
        total_cost_usd=total_cost,
        total_wasted_cost_usd=total_wasted,
        wasted_pct=wasted_pct,
        flagged_traces=flagged_traces,
        flagged_pct=flagged_pct,
        error_traces=error_traces,
        error_rate=error_rate,
        avg_cost_usd=avg_cost,
        flag_counts=dict(flag_counter.most_common()),
        time_series=buckets,
        most_wasteful=most_wasteful,
    )
