import React from "react";
import type { Flag, Span } from "../types";
import { formatDuration, formatOffsetMs, formatTokens, formatUsdPrecise } from "../lib/format";
import { FlagBadge } from "./FlagBadge";
import { JsonView } from "./JsonView";

interface StepDetailProps {
  span: Span | null;
  traceStartedAt: number;
  flags: Flag[];
}

export const StepDetail: React.FC<StepDetailProps> = ({ span, traceStartedAt, flags }) => {
  if (!span) {
    return (
      <div className="step-detail-empty">
        Select any step in the waterfall or list to inspect its inputs, outputs, and telemetry.
      </div>
    );
  }

  const relatedFlags = flags.filter((f) => f.span_ids.includes(span.id));

  return (
    <div className="step-detail">
      <div className="step-detail-head">
        <div>
          <span className="mono step-seq-lg">#{span.seq + 1}</span>{" "}
          <span className={`kind-pill kind-${span.kind}`}>{span.kind}</span>{" "}
          <strong className="step-detail-title">{span.name}</strong>
        </div>
        <span className={`status-pill status-${span.status}`}>{span.status}</span>
      </div>

      <div className="meta-grid">
        <div className="meta-item">
          <span className="meta-k">Model</span>
          <span className="meta-v mono">{span.model ?? "—"}</span>
        </div>
        <div className="meta-item">
          <span className="meta-k">Duration</span>
          <span className="meta-v mono">{formatDuration(span.duration_ms)}</span>
        </div>
        <div className="meta-item">
          <span className="meta-k">Offset</span>
          <span className="meta-v mono">{formatOffsetMs(span.started_at, traceStartedAt)}</span>
        </div>
        <div className="meta-item">
          <span className="meta-k">Tokens (in / out)</span>
          <span className="meta-v mono">
            {formatTokens(span.tokens_in)} / {formatTokens(span.tokens_out)}
          </span>
        </div>
        <div className="meta-item">
          <span className="meta-k">Cost</span>
          <span className="meta-v mono">{formatUsdPrecise(span.cost_usd)}</span>
        </div>
        <div className="meta-item">
          <span className="meta-k">Span ID</span>
          <span className="meta-v mono" title={span.id}>
            {span.id.slice(0, 12)}
          </span>
        </div>
      </div>

      {relatedFlags.length > 0 && (
        <div className="step-flags-box">
          <div className="step-flags-title">Flags on this step</div>
          <div className="step-flags-list">
            {relatedFlags.map((f) => (
              <div key={f.id} className="step-flag-item">
                <FlagBadge flag={f} />
                <span>{f.title}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="step-payloads">
        {span.error && (
          <div className="error-banner-inline">
            <strong>Error:</strong> <span className="mono">{span.error}</span>
          </div>
        )}
        <JsonView label="Input" value={span.input} defaultExpanded={true} />
        <JsonView label="Output" value={span.output} defaultExpanded={true} />
        {Object.keys(span.metadata ?? {}).length > 0 && (
          <JsonView label="Metadata" value={span.metadata} defaultExpanded={false} />
        )}
      </div>
    </div>
  );
};
