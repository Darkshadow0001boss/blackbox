import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { fetchTraces } from "../api";
import type { TraceSummary } from "../types";
import { FlagBadge } from "../components/FlagBadge";
import { formatDuration, formatTaskPreview, formatTimeAgo, formatUsd } from "../lib/format";

const PAGE_SIZE = 25;

export const Traces: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  const [q, setQ] = useState<string>(searchParams.get("q") ?? "");
  const [status, setStatus] = useState<string>(searchParams.get("status") ?? "");
  const [flaggedOnly, setFlaggedOnly] = useState<boolean>(searchParams.get("flagged") === "true");
  const [flagType, setFlagType] = useState<string>(searchParams.get("flag") ?? "");
  const [tagFilter, setTagFilter] = useState<string>(searchParams.get("tag") ?? "");
  const [sort, setSort] = useState<"recent" | "cost" | "wasted" | "duration">(
    (searchParams.get("sort") as "recent" | "cost" | "wasted" | "duration") || "recent"
  );
  const [page, setPage] = useState<number>(0);

  const [traces, setTraces] = useState<TraceSummary[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  useEffect(() => {
    setFlagType(searchParams.get("flag") ?? "");
    const sortParam = searchParams.get("sort");
    if (sortParam === "recent" || sortParam === "cost" || sortParam === "wasted" || sortParam === "duration") {
      setSort(sortParam);
    }
  }, [searchParams]);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError(null);
    try {
      const res = await fetchTraces({
        q: q.trim() || undefined,
        status: status || undefined,
        flagged: flaggedOnly ? true : undefined,
        flag: flagType || undefined,
        tag: tagFilter || undefined,
        sort,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      });
      setTraces(res.traces);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load traces");
    } finally {
      if (!silent) setLoading(false);
    }
  }, [q, status, flaggedOnly, flagType, tagFilter, sort, page]);

  useEffect(() => {
    void load(false);
  }, [load]);

  const hasRunning = useMemo(() => traces.some((t) => t.status === "running"), [traces]);

  useEffect(() => {
    if (!hasRunning) return;
    const timer = window.setInterval(() => {
      void load(true);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [hasRunning, load]);

  const availableTags = useMemo(() => {
    const set = new Set<string>();
    for (const t of traces) {
      for (const tg of t.tags) set.add(tg);
    }
    return Array.from(set).sort();
  }, [traces]);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= 2) return [prev[1], id];
      return [...prev, id];
    });
  };

  const handleCompareSelected = () => {
    if (selectedIds.length !== 2) return;
    const first = traces.find((t) => t.id === selectedIds[0]);
    const second = traces.find((t) => t.id === selectedIds[1]);
    if (!first || !second) {
      navigate(`/compare?a=${selectedIds[0]}&b=${selectedIds[1]}`);
      return;
    }

    // Put baseline/older as A, fixed/newer as B
    let a = first;
    let b = second;
    if (second.tags.includes("baseline") && !first.tags.includes("baseline")) {
      a = second;
      b = first;
    } else if (first.tags.includes("fixed") && !second.tags.includes("fixed")) {
      a = second;
      b = first;
    } else if (second.started_at < first.started_at && !first.tags.includes("baseline")) {
      a = second;
      b = first;
    }
    navigate(`/compare?a=${encodeURIComponent(a.id)}&b=${encodeURIComponent(b.id)}`);
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Agent Traces</h1>
          <p className="page-sub">
            {total} run{total === 1 ? "" : "s"} recorded
            {hasRunning ? " · auto-refreshing active runs" : ""}
          </p>
        </div>

        <div className="head-actions">
          <button
            type="button"
            className="btn btn-accent"
            disabled={selectedIds.length !== 2}
            onClick={handleCompareSelected}
          >
            Compare selected ({selectedIds.length}/2)
          </button>
        </div>
      </div>

      <div className="toolbar panel">
        <input
          type="search"
          className="search-input"
          placeholder="Search name, task, output, or tag…"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setPage(0);
          }}
        />

        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(0);
          }}
          aria-label="Filter by status"
        >
          <option value="">All statuses</option>
          <option value="success">success</option>
          <option value="error">error</option>
          <option value="running">running</option>
        </select>

        <select
          value={sort}
          onChange={(e) => {
            setSort(e.target.value as "recent" | "cost" | "wasted" | "duration");
            setPage(0);
          }}
          aria-label="Sort traces"
        >
          <option value="recent">Sort: Most recent</option>
          <option value="wasted">Sort: Most wasted</option>
          <option value="cost">Sort: Highest cost</option>
          <option value="duration">Sort: Longest duration</option>
        </select>

        <label className="check-label">
          <input
            type="checkbox"
            checked={flaggedOnly}
            onChange={(e) => {
              setFlaggedOnly(e.target.checked);
              setPage(0);
            }}
          />
          <span>Flagged only</span>
        </label>

        {flagType && (
          <button
            type="button"
            className="active-filter-chip"
            onClick={() => {
              setFlagType("");
              searchParams.delete("flag");
              setSearchParams(searchParams);
              setPage(0);
            }}
          >
            flag: {flagType} ×
          </button>
        )}

        {tagFilter && (
          <button
            type="button"
            className="active-filter-chip"
            onClick={() => {
              setTagFilter("");
              setPage(0);
            }}
          >
            tag: {tagFilter} ×
          </button>
        )}
      </div>

      {availableTags.length > 0 && (
        <div className="tag-strip">
          <span className="muted">Tags:</span>
          {availableTags.map((tg) => (
            <button
              key={tg}
              type="button"
              className={`tag-chip-btn ${tagFilter === tg ? "active" : ""}`}
              onClick={() => {
                setTagFilter(tagFilter === tg ? "" : tg);
                setPage(0);
              }}
            >
              {tg}
            </button>
          ))}
        </div>
      )}

      {error && (
        <div className="error-state">
          <p>{error}</p>
          <button type="button" className="btn btn-accent btn-sm" onClick={() => void load(false)}>
            Retry
          </button>
        </div>
      )}

      {loading ? (
        <div className="loading-state">Loading traces…</div>
      ) : traces.length === 0 ? (
        <div className="panel empty-inline">
          No traces match your filters. Try clearing filters or running <code>make seed</code>.
        </div>
      ) : (
        <section className="panel">
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th style={{ width: 32 }} />
                  <th>Status</th>
                  <th>Run &amp; Task</th>
                  <th>When</th>
                  <th>Steps</th>
                  <th>Duration</th>
                  <th>Cost</th>
                  <th>Wasted</th>
                  <th>Flags</th>
                  <th>Tags</th>
                </tr>
              </thead>
              <tbody>
                {traces.map((t) => {
                  const checked = selectedIds.includes(t.id);
                  return (
                    <tr
                      key={t.id}
                      className={`clickable-row ${checked ? "row-selected" : ""}`}
                      onClick={() => navigate(`/traces/${t.id}`)}
                    >
                      <td onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSelect(t.id)}
                          aria-label={`Select trace ${t.name}`}
                        />
                      </td>
                      <td>
                        <span className={`status-dot status-${t.status}`} title={t.status} />
                      </td>
                      <td>
                        <div className="trace-name-cell">
                          <strong>{t.name}</strong>
                          <span className="trace-preview">{formatTaskPreview(t.input)}</span>
                        </div>
                      </td>
                      <td className="mono muted">{formatTimeAgo(t.started_at)}</td>
                      <td className="mono">{t.span_count}</td>
                      <td className="mono">{formatDuration(t.duration_ms)}</td>
                      <td className="mono">{formatUsd(t.total_cost_usd)}</td>
                      <td className={`mono ${t.wasted_cost_usd > 0 ? "text-danger bold" : "muted"}`}>
                        {formatUsd(t.wasted_cost_usd)}
                      </td>
                      <td>
                        {t.flags.length === 0 ? (
                          <span className="muted">—</span>
                        ) : (
                          <div className="flag-pill-group">
                            {t.flags.slice(0, 2).map((f) => (
                              <FlagBadge key={f.id} flag={f} />
                            ))}
                            {t.flags.length > 2 && (
                              <span className="flag-extra mono">+{t.flags.length - 2}</span>
                            )}
                          </div>
                        )}
                      </td>
                      <td>
                        <div className="tag-row">
                          {t.tags.map((tag) => (
                            <span key={tag} className="tag-chip">
                              {tag}
                            </span>
                          ))}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {totalPages > 1 && (
            <div className="pagination-bar">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={page <= 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
              >
                ← Prev
              </button>
              <span className="mono muted">
                Page {page + 1} of {totalPages}
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                Next →
              </button>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
