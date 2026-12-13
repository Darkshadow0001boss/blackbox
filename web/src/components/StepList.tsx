import React, { useEffect, useMemo, useRef, useState } from "react";
import type { Span, SpanKind } from "../types";
import { formatDuration, formatUsdPrecise } from "../lib/format";

interface StepListProps {
  spans: Span[];
  selectedSpanId: string | null;
  highlightedSpanIds: Set<string>;
  flaggedSpanIds: Set<string>;
  cursorIndex: number;
  onSelectSpan: (spanId: string) => void;
}

export const StepList: React.FC<StepListProps> = ({
  spans,
  selectedSpanId,
  highlightedSpanIds,
  flaggedSpanIds,
  cursorIndex,
  onSelectSpan,
}) => {
  const [onlyFlaggedOrError, setOnlyFlaggedOrError] = useState(false);
  const [kindFilter, setKindFilter] = useState<string>("all");
  const rowRefs = useRef<Map<string, HTMLButtonElement>>(new Map());

  const filtered = useMemo(() => {
    return spans
      .map((sp, idx) => ({ sp, idx }))
      .filter(({ sp }) => {
        if (kindFilter !== "all" && sp.kind !== (kindFilter as SpanKind)) return false;
        if (onlyFlaggedOrError && sp.status !== "error" && !flaggedSpanIds.has(sp.id)) return false;
        return true;
      });
  }, [spans, kindFilter, onlyFlaggedOrError, flaggedSpanIds]);

  useEffect(() => {
    if (!selectedSpanId) return;
    const el = rowRefs.current.get(selectedSpanId);
    if (el) {
      el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [selectedSpanId]);

  return (
    <div className="step-list-panel">
      <div className="panel-header step-list-controls">
        <h3>Steps ({filtered.length})</h3>
        <div className="step-filters">
          <label className="check-label">
            <input
              type="checkbox"
              checked={onlyFlaggedOrError}
              onChange={(e) => setOnlyFlaggedOrError(e.target.checked)}
            />
            <span>Flagged / Error</span>
          </label>
          <select
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value)}
            aria-label="Filter step kind"
          >
            <option value="all">All kinds</option>
            <option value="llm">llm</option>
            <option value="tool">tool</option>
            <option value="custom">custom</option>
            <option value="agent">agent</option>
            <option value="retriever">retriever</option>
          </select>
        </div>
      </div>

      <div className="step-list-scroll">
        {filtered.length === 0 ? (
          <div className="empty-inline">No matching steps.</div>
        ) : (
          filtered.map(({ sp, idx }) => {
            const isSelected = sp.id === selectedSpanId;
            const isHighlighted = highlightedSpanIds.has(sp.id);
            const isFlagged = flaggedSpanIds.has(sp.id);
            const isAfterCursor = idx > cursorIndex;

            return (
              <button
                key={sp.id}
                ref={(el) => {
                  if (el) rowRefs.current.set(sp.id, el);
                  else rowRefs.current.delete(sp.id);
                }}
                type="button"
                className={[
                  "step-row",
                  isSelected ? "selected" : "",
                  isHighlighted ? "highlighted" : "",
                  isAfterCursor ? "dimmed" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => onSelectSpan(sp.id)}
              >
                <span className="step-seq mono">#{sp.seq + 1}</span>
                <span className={`kind-pill kind-${sp.kind}`}>{sp.kind}</span>
                <span className="step-name" title={sp.name}>
                  {sp.name}
                </span>
                <span className="step-markers">
                  {sp.status === "error" && (
                    <span className="marker-err" title={sp.error ?? "Error"}>
                      ERR
                    </span>
                  )}
                  {isFlagged && (
                    <span className="marker-flag" title="Part of a detected flag">
                      ⚑
                    </span>
                  )}
                </span>
                <span className="step-meta mono">{formatDuration(sp.duration_ms)}</span>
                <span className="step-cost mono">
                  {sp.cost_usd > 0 ? formatUsdPrecise(sp.cost_usd) : "—"}
                </span>
              </button>
            );
          })
        )}
      </div>
    </div>
  );
};
