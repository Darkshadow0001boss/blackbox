import React, { useMemo } from "react";
import type { Span } from "../types";
import { formatDuration, formatTokens, formatUsdPrecise } from "../lib/format";

interface WaterfallProps {
  spans: Span[];
  traceStartedAt: number;
  traceDurationMs: number;
  selectedSpanId: string | null;
  highlightedSpanIds: Set<string>;
  flaggedSpanIds: Set<string>;
  cursorIndex: number;
  onSelectSpan: (spanId: string) => void;
}

export const Waterfall: React.FC<WaterfallProps> = ({
  spans,
  traceStartedAt,
  traceDurationMs,
  selectedSpanId,
  highlightedSpanIds,
  flaggedSpanIds,
  cursorIndex,
  onSelectSpan,
}) => {
  const depthMap = useMemo(() => {
    const byId = new Map<string, Span>(spans.map((s) => [s.id, s]));
    const depths = new Map<string, number>();
    const getDepth = (s: Span, guard = 0): number => {
      if (depths.has(s.id)) return depths.get(s.id)!;
      if (!s.parent_id || !byId.has(s.parent_id) || guard > 10) {
        depths.set(s.id, 0);
        return 0;
      }
      const d = getDepth(byId.get(s.parent_id)!, guard + 1) + 1;
      depths.set(s.id, d);
      return d;
    };
    for (const s of spans) {
      getDepth(s);
    }
    return depths;
  }, [spans]);

  const { minStart, totalSpanMs } = useMemo(() => {
    if (spans.length === 0) return { minStart: traceStartedAt, totalSpanMs: 1000 };
    const minS = Math.min(traceStartedAt, ...spans.map((s) => s.started_at));
    const maxE = Math.max(
      ...spans.map((s) => s.ended_at ?? s.started_at + s.duration_ms / 1000)
    );
    const derivedMs = Math.max(100, traceDurationMs, Math.round((maxE - minS) * 1000));
    return { minStart: minS, totalSpanMs: derivedMs };
  }, [spans, traceStartedAt, traceDurationMs]);

  const playheadPct = useMemo(() => {
    if (spans.length === 0) return 0;
    const clampedIdx = Math.max(0, Math.min(cursorIndex, spans.length - 1));
    const sp = spans[clampedIdx];
    const startMs = Math.max(0, (sp.started_at - minStart) * 1000);
    const endMs = startMs + Math.max(10, sp.duration_ms);
    return Math.min(100, Math.max(0, (endMs / totalSpanMs) * 100));
  }, [spans, cursorIndex, minStart, totalSpanMs]);

  if (spans.length === 0) {
    return <div className="empty-inline">No spans recorded for this trace.</div>;
  }

  const ticks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div className="waterfall">
      <div className="waterfall-header">
        <div className="wf-label-col">Step</div>
        <div className="wf-timeline-col wf-axis">
          {ticks.map((t) => (
            <span
              key={t}
              className="wf-tick mono"
              style={{ left: `${t * 100}%` }}
            >
              {formatDuration(totalSpanMs * t)}
            </span>
          ))}
        </div>
      </div>

      <div className="waterfall-body">
        <div className="wf-playhead" style={{ left: `calc(220px + (100% - 220px) * ${playheadPct / 100})` }} />
        {spans.map((sp, idx) => {
          const depth = depthMap.get(sp.id) ?? 0;
          const offsetMs = Math.max(0, (sp.started_at - minStart) * 1000);
          const leftPct = Math.min(98.5, (offsetMs / totalSpanMs) * 100);
          const rawWidthPct = (Math.max(1, sp.duration_ms) / totalSpanMs) * 100;
          const widthPct = Math.min(100 - leftPct, Math.max(1.2, rawWidthPct));

          const isSelected = sp.id === selectedSpanId;
          const isHighlighted = highlightedSpanIds.has(sp.id);
          const isFlagged = flaggedSpanIds.has(sp.id);
          const isAfterCursor = idx > cursorIndex;

          const tooltip = [
            `#${sp.seq + 1} ${sp.name} (${sp.kind})`,
            `Status: ${sp.status} | Duration: ${formatDuration(sp.duration_ms)}`,
            sp.kind === "llm"
              ? `Tokens: ${formatTokens(sp.tokens_in)} in / ${formatTokens(sp.tokens_out)} out | Cost: ${formatUsdPrecise(sp.cost_usd)}`
              : sp.cost_usd > 0
                ? `Cost: ${formatUsdPrecise(sp.cost_usd)}`
                : "",
            sp.error ? `Error: ${sp.error}` : "",
          ]
            .filter(Boolean)
            .join("\n");

          return (
            <button
              key={sp.id}
              type="button"
              className={[
                "wf-row",
                isSelected ? "selected" : "",
                isHighlighted ? "highlighted" : "",
                isAfterCursor ? "dimmed" : "",
              ]
                .filter(Boolean)
                .join(" ")}
              onClick={() => onSelectSpan(sp.id)}
              title={tooltip}
            >
              <div className="wf-label-col">
                <span className="wf-indent" style={{ width: `${Math.min(depth, 4) * 12}px` }} />
                <span className="wf-seq mono">#{sp.seq + 1}</span>
                <span className={`wf-kind-dot kind-${sp.kind}`} />
                <span className="wf-name">{sp.name}</span>
                {sp.status === "error" && <span className="wf-err-tag">ERR</span>}
              </div>

              <div className="wf-timeline-col">
                <div
                  className={[
                    "wf-bar",
                    `kind-${sp.kind}`,
                    sp.status === "error" ? "is-error" : "",
                    isFlagged ? "is-flagged" : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  style={{
                    left: `${leftPct}%`,
                    width: `${widthPct}%`,
                  }}
                />
                <span
                  className="wf-dur mono"
                  style={{
                    left: `min(calc(${leftPct + widthPct}% + 6px), calc(100% - 54px))`,
                  }}
                >
                  {formatDuration(sp.duration_ms)}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
};
