import React, { useState } from "react";
import type { Diagnosis } from "../types";
import { formatUsd } from "../lib/format";
import { FlagBadge } from "./FlagBadge";

interface DiagnosisPanelProps {
  diagnosis: Diagnosis | null;
  loading: boolean;
  error: string | null;
  onRunDiagnosis: (force: boolean) => void;
  onJumpToStep: (spanSeq: number) => void;
}

export const DiagnosisPanel: React.FC<DiagnosisPanelProps> = ({
  diagnosis,
  loading,
  error,
  onRunDiagnosis,
  onJumpToStep,
}) => {
  const [openFixIdx, setOpenFixIdx] = useState<number | null>(0);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);

  const handleCopyFix = async (text: string, idx: number) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedIdx(idx);
      window.setTimeout(() => setCopiedIdx(null), 1500);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <section className="panel diagnosis-panel" aria-label="Root-cause diagnosis">
      <div className="panel-header">
        <div className="diag-title-group">
          <h3>AI Root-Cause Diagnosis</h3>
          {diagnosis && (
            <div className="diag-badges">
              <span className={`source-badge source-${diagnosis.source}`}>
                {diagnosis.source === "claude" ? "Claude" : "Heuristic"}
              </span>
              <span className="conf-badge">Confidence: {diagnosis.confidence}</span>
              <span className="savings-badge mono">
                Est. savings: {formatUsd(diagnosis.estimated_savings_usd_per_run)}/run
              </span>
            </div>
          )}
        </div>

        <button
          type="button"
          className="btn btn-accent btn-sm"
          onClick={() => onRunDiagnosis(Boolean(diagnosis))}
          disabled={loading}
        >
          {loading ? "Analyzing trace…" : diagnosis ? "Re-run diagnosis" : "Diagnose with Claude"}
        </button>
      </div>

      {error && <div className="inline-error">{error}</div>}

      {loading && (
        <div className="diag-skeleton">
          <div className="skel-line w-80" />
          <div className="skel-line w-60" />
          <div className="skel-box" />
        </div>
      )}

      {!loading && !diagnosis && (
        <div className="diag-empty">
          <p>
            Run diagnosis to pinpoint the root cause step, summarize why cost or errors spiked, and
            generate concrete prompt, tool, or code fixes.
          </p>
        </div>
      )}

      {!loading && diagnosis && (
        <div className="diag-content">
          {diagnosis.note && <div className="diag-note">{diagnosis.note}</div>}

          <p className="diag-summary">{diagnosis.summary}</p>

          <div className="root-cause-card">
            <div className="rc-top">
              <div>
                <span className="rc-kicker">ROOT CAUSE</span>
                <h4>{diagnosis.root_cause.title}</h4>
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm mono"
                onClick={() => onJumpToStep(diagnosis.root_cause.span_seq)}
              >
                Jump to step #{diagnosis.root_cause.span_seq + 1} →
              </button>
            </div>
            <p>{diagnosis.root_cause.explanation}</p>
          </div>

          {diagnosis.issues.length > 0 && (
            <div className="diag-section">
              <h4>Issues ({diagnosis.issues.length})</h4>
              <div className="diag-issues">
                {diagnosis.issues.map((issue, idx) => (
                  <div key={idx} className="diag-issue-row">
                    <FlagBadge severity={issue.severity} label={issue.severity} />
                    <div className="diag-issue-body">
                      <div className="diag-issue-title">
                        <strong>{issue.title}</strong>
                        {issue.span_seqs.length > 0 && (
                          <button
                            type="button"
                            className="link-btn mono"
                            onClick={() => onJumpToStep(issue.span_seqs[0])}
                          >
                            step #{issue.span_seqs[0] + 1}
                          </button>
                        )}
                      </div>
                      <p>{issue.explanation}</p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {diagnosis.fixes.length > 0 && (
            <div className="diag-section">
              <h4>Recommended Fixes ({diagnosis.fixes.length})</h4>
              <div className="diag-fixes">
                {diagnosis.fixes.map((fix, idx) => {
                  const isOpen = openFixIdx === idx;
                  return (
                    <div key={idx} className="fix-card">
                      <button
                        type="button"
                        className="fix-header"
                        onClick={() => setOpenFixIdx(isOpen ? null : idx)}
                      >
                        <div className="fix-header-left">
                          <span className={`target-badge target-${fix.target}`}>{fix.target}</span>
                          <strong>{fix.title}</strong>
                        </div>
                        <div className="fix-header-right">
                          {fix.expected_impact && (
                            <span className="fix-impact">{fix.expected_impact}</span>
                          )}
                          <span>{isOpen ? "▾" : "▸"}</span>
                        </div>
                      </button>
                      {isOpen && (
                        <div className="fix-body">
                          <p>{fix.description}</p>
                          {fix.suggested_change && (
                            <div className="fix-code-wrap">
                              <button
                                type="button"
                                className="btn btn-ghost btn-xs fix-copy-btn"
                                onClick={() => void handleCopyFix(fix.suggested_change, idx)}
                              >
                                {copiedIdx === idx ? "Copied" : "Copy"}
                              </button>
                              <pre className="fix-code mono">{fix.suggested_change}</pre>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
