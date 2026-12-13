import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { fetchCompare, fetchTraces } from "../api";
import type { CompareResponse, TraceSummary } from "../types";
import { FlagBadge } from "../components/FlagBadge";
import { formatDuration, formatTokens, formatUsd } from "../lib/format";

export const Compare: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const [allTraces, setAllTraces] = useState<TraceSummary[]>([]);
  const [searchA, setSearchA] = useState<string>("");
  const [searchB, setSearchB] = useState<string>("");

  const paramA = searchParams.get("a") ?? "";
  const paramB = searchParams.get("b") ?? "";

  const [compareData, setCompareData] = useState<CompareResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const loadList = async () => {
      try {
        const res = await fetchTraces({ limit: 100, sort: "recent" });
        setAllTraces(res.traces);
        // Auto-select baseline vs fixed if params not provided
        if (!paramA && !paramB && res.traces.length >= 2) {
          const baseline = res.traces.find((t) => t.tags.includes("baseline"));
          const fixed = res.traces.find((t) => t.tags.includes("fixed"));
          if (baseline && fixed) {
            setSearchParams({ a: baseline.id, b: fixed.id }, { replace: true });
          }
        }
      } catch {
        // ignore list errors here; compare fetch surfaces errors
      }
    };
    void loadList();
  }, [paramA, paramB, setSearchParams]);

  const loadComparison = useCallback(async () => {
    if (!paramA || !paramB) {
      setCompareData(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetchCompare(paramA, paramB);
      setCompareData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to compare traces");
      setCompareData(null);
    } finally {
      setLoading(false);
    }
  }, [paramA, paramB]);

  useEffect(() => {
    void loadComparison();
  }, [loadComparison]);

  const filteredA = useMemo(() => {
    const q = searchA.trim().toLowerCase();
    if (!q) return allTraces;
    return allTraces.filter(
      (t) => t.name.toLowerCase().includes(q) || t.tags.join(" ").toLowerCase().includes(q) || t.id.includes(q)
    );
  }, [allTraces, searchA]);

  const filteredB = useMemo(() => {
    const q = searchB.trim().toLowerCase();
    if (!q) return allTraces;
    return allTraces.filter(
      (t) => t.name.toLowerCase().includes(q) || t.tags.join(" ").toLowerCase().includes(q) || t.id.includes(q)
    );
  }, [allTraces, searchB]);

  const setPair = (nextA: string, nextB: string) => {
    const next = new URLSearchParams();
    if (nextA) next.set("a", nextA);
    if (nextB) next.set("b", nextB);
    setSearchParams(next);
  };

  const renderMetricCard = (
    label: string,
    key: string,
    fmt: (v: number) => string,
    lowerIsBetter = true
  ) => {
    if (!compareData) return null;
    const m = compareData.deltas[key];
    if (!m) return null;
    const improved = lowerIsBetter ? m.diff < 0 : m.diff > 0;
    const regressed = lowerIsBetter ? m.diff > 0 : m.diff < 0;
    const tone = m.diff === 0 ? "neutral" : improved ? "good" : regressed ? "bad" : "neutral";

    return (
      <div className="compare-metric-card" key={key}>
        <div className="stat-label">{label}</div>
        <div className="compare-ab mono">
          <span>{fmt(m.a)}</span>
          <span className="compare-arrow">→</span>
          <strong>{fmt(m.b)}</strong>
        </div>
        <div className={`compare-delta mono tone-${tone}`}>
          {m.diff > 0 ? "+" : m.diff < 0 ? "-" : ""}
          {fmt(Math.abs(m.diff))}
          {m.pct !== null ? ` (${m.pct > 0 ? "+" : ""}${m.pct.toFixed(1)}%)` : ""}
        </div>
      </div>
    );
  };

  const maxToolCalls = useMemo(() => {
    if (!compareData) return 1;
    return Math.max(1, ...compareData.tool_usage.flatMap((t) => [t.a, t.b]));
  }, [compareData]);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Compare Runs</h1>
          <p className="page-sub">Before-and-after verification of cost, steps, and resolved flags</p>
        </div>
      </div>

      <section className="panel compare-selectors">
        <div className="selector-col">
          <label htmlFor="sel-a">Baseline (Run A)</label>
          <input
            type="search"
            placeholder="Filter Run A…"
            value={searchA}
            onChange={(e) => setSearchA(e.target.value)}
          />
          <select
            id="sel-a"
            value={paramA}
            onChange={(e) => setPair(e.target.value, paramB)}
          >
            <option value="">Select Run A…</option>
            {filteredA.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} {t.tags.length > 0 ? `[${t.tags.join(",")}]` : ""} — {formatUsd(t.total_cost_usd)} ({t.span_count} steps)
              </option>
            ))}
          </select>
        </div>

        <div className="selector-swap">
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setPair(paramB, paramA)}
            disabled={!paramA || !paramB}
            title="Swap A and B"
          >
            ⇄ Swap
          </button>
        </div>

        <div className="selector-col">
          <label htmlFor="sel-b">Candidate (Run B)</label>
          <input
            type="search"
            placeholder="Filter Run B…"
            value={searchB}
            onChange={(e) => setSearchB(e.target.value)}
          />
          <select
            id="sel-b"
            value={paramB}
            onChange={(e) => setPair(paramA, e.target.value)}
          >
            <option value="">Select Run B…</option>
            {filteredB.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} {t.tags.length > 0 ? `[${t.tags.join(",")}]` : ""} — {formatUsd(t.total_cost_usd)} ({t.span_count} steps)
              </option>
            ))}
          </select>
        </div>
      </section>

      {error && (
        <div className="error-state">
          <p>{error}</p>
        </div>
      )}

      {loading && <div className="loading-state">Aligning steps and computing deltas…</div>}

      {!loading && !error && (!paramA || !paramB) && (
        <div className="panel empty-inline">
          Select two traces above to compare cost, wasted spend, tool usage, and aligned steps.
        </div>
      )}

      {!loading && compareData && (
        <>
          <div className={`verdict-banner verdict-${compareData.verdict}`}>
            <div className="verdict-top">
              <span className="verdict-pill">{compareData.verdict.toUpperCase()}</span>
              <div className="verdict-links">
                <Link to={`/traces/${compareData.a.id}`} className="link-btn">
                  Open Run A →
                </Link>
                <Link to={`/traces/${compareData.b.id}`} className="link-btn">
                  Open Run B →
                </Link>
              </div>
            </div>
            <h2>{compareData.headline}</h2>
          </div>

          <div className="compare-metrics-grid">
            {renderMetricCard("Cost", "cost_usd", formatUsd)}
            {renderMetricCard("Wasted spend", "wasted_cost_usd", formatUsd)}
            {renderMetricCard("Steps", "span_count", (v) => String(Math.round(v)))}
            {renderMetricCard("Input tokens", "tokens_in", formatTokens)}
            {renderMetricCard("Duration", "duration_ms", formatDuration)}
            {renderMetricCard("Flags", "flag_count", (v) => String(Math.round(v)))}
          </div>

          <div className="compare-mid-grid">
            <section className="panel">
              <div className="panel-header">
                <h3>Flag Diff</h3>
              </div>
              <div className="flag-diff-box">
                <div>
                  <div className="meta-k">Resolved in B ({compareData.flags_resolved.length})</div>
                  <div className="flag-pill-group">
                    {compareData.flags_resolved.length === 0 ? (
                      <span className="muted">None</span>
                    ) : (
                      compareData.flags_resolved.map((ft) => (
                        <span key={ft} className="diff-chip resolved">
                          ✓ {ft}
                        </span>
                      ))
                    )}
                  </div>
                </div>
                <div>
                  <div className="meta-k">Introduced in B ({compareData.flags_introduced.length})</div>
                  <div className="flag-pill-group">
                    {compareData.flags_introduced.length === 0 ? (
                      <span className="muted">None</span>
                    ) : (
                      compareData.flags_introduced.map((ft) => (
                        <FlagBadge key={ft} severity="critical" label={ft} />
                      ))
                    )}
                  </div>
                </div>
              </div>
            </section>

            <section className="panel">
              <div className="panel-header">
                <h3>Tool Usage (A vs B)</h3>
              </div>
              {compareData.tool_usage.length === 0 ? (
                <div className="empty-inline">No tool calls recorded in either run.</div>
              ) : (
                <div className="tool-usage-list">
                  {compareData.tool_usage.map((tu) => (
                    <div key={tu.name} className="tool-usage-row">
                      <span className="mono tool-u-name">{tu.name}</span>
                      <div className="tool-u-bars">
                        <div className="tool-u-track">
                          <div
                            className="tool-u-bar-a"
                            style={{ width: `${(tu.a / maxToolCalls) * 100}%` }}
                          />
                          <span className="mono">A: {tu.a}</span>
                        </div>
                        <div className="tool-u-track">
                          <div
                            className="tool-u-bar-b"
                            style={{ width: `${(tu.b / maxToolCalls) * 100}%` }}
                          />
                          <span className="mono">B: {tu.b}</span>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          <section className="panel">
            <div className="panel-header">
              <h3>Side-by-side Step Alignment</h3>
              <span className="panel-meta">{compareData.alignment.length} aligned rows</span>
            </div>
            <div className="table-wrap">
              <table className="data-table align-table">
                <thead>
                  <tr>
                    <th>Run A Step</th>
                    <th>A Status / Cost</th>
                    <th>Kind &amp; Name</th>
                    <th>Run B Step</th>
                    <th>B Status / Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {compareData.alignment.map((row, idx) => {
                    const rowClass =
                      row.change === "removed" && row.a_flagged
                        ? "align-removed-flagged"
                        : row.change === "removed"
                          ? "align-removed"
                          : row.change === "added"
                            ? "align-added"
                            : "";
                    return (
                      <tr key={idx} className={rowClass}>
                        <td className="mono">
                          {row.a_seq !== null ? `#${row.a_seq + 1}` : <span className="muted">—</span>}
                        </td>
                        <td className="mono">
                          {row.a_seq !== null ? (
                            <span>
                              <span className={`status-pill status-${row.a_status ?? "ok"}`}>
                                {row.a_status}
                              </span>{" "}
                              {row.a_cost_usd ? formatUsd(row.a_cost_usd) : ""}
                            </span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                        <td>
                          <span className={`kind-pill kind-${row.kind}`}>{row.kind}</span>{" "}
                          <strong>{row.name}</strong>
                        </td>
                        <td className="mono">
                          {row.b_seq !== null ? `#${row.b_seq + 1}` : <span className="muted">—</span>}
                        </td>
                        <td className="mono">
                          {row.b_seq !== null ? (
                            <span>
                              <span className={`status-pill status-${row.b_status ?? "ok"}`}>
                                {row.b_status}
                              </span>{" "}
                              {row.b_cost_usd ? formatUsd(row.b_cost_usd) : ""}
                            </span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
};
