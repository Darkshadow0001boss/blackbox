import React, { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { fetchStats } from "../api";
import type { StatsResponse } from "../types";
import { FlagBadge } from "../components/FlagBadge";
import { Sparkline } from "../components/Sparkline";
import { StatCard } from "../components/StatCard";
import { formatDuration, formatTimeAgo, formatUsd } from "../lib/format";

export const Dashboard: React.FC = () => {
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchStats();
      setStats(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard stats");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading) {
    return (
      <div className="page">
        <div className="loading-state">Loading telemetry overview…</div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page">
        <div className="error-state">
          <p>{error}</p>
          <button type="button" className="btn btn-accent" onClick={() => void load()}>
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!stats || stats.total_traces === 0) {
    return (
      <div className="page">
        <div className="empty-hero">
          <div className="empty-badge">FLIGHT RECORDER READY</div>
          <h2>No agent runs recorded yet</h2>
          <p>
            Instrument any Python agent in 3 lines or populate the curated hackathon demo dataset
            to inspect loops, ignored errors, wasted spend, and AI root-cause fixes.
          </p>
          <div className="empty-grid">
            <div className="panel">
              <div className="panel-header">
                <h3>1. Instrument your agent</h3>
              </div>
              <pre className="code-block mono">{`import blackbox, anthropic

blackbox.init("http://localhost:8000")
client = blackbox.wrap_anthropic(anthropic.Anthropic())

@blackbox.trace(name="research_agent")
def run(task: str):
    ...`}</pre>
            </div>
            <div className="panel">
              <div className="panel-header">
                <h3>2. Or load the demo dataset</h3>
              </div>
              <pre className="code-block mono">{`# Populate flaky vs fixed agent runs + historical traces
make seed

# Or clear and re-seed:
make seed-fresh`}</pre>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const flagEntries = Object.entries(stats.flag_counts);
  const maxFlagCount = Math.max(1, ...flagEntries.map(([, c]) => c));

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Telemetry Overview</h1>
          <p className="page-sub">
            Real-time failure detection, wasted spend attribution, and agent run diagnostics
          </p>
        </div>
        <Link to="/traces" className="btn btn-ghost">
          View all runs →
        </Link>
      </div>

      <div className="stats-grid">
        <StatCard label="Total runs" value={String(stats.total_traces)} />
        <StatCard label="Total spend" value={formatUsd(stats.total_cost_usd)} />
        <StatCard
          label="Wasted spend"
          value={formatUsd(stats.total_wasted_cost_usd)}
          sublabel={`${stats.wasted_pct.toFixed(1)}% of total spend`}
          tone="danger"
        />
        <StatCard
          label="Flagged runs"
          value={`${stats.flagged_traces}`}
          sublabel={`${stats.flagged_pct.toFixed(1)}% of runs`}
          tone={stats.flagged_pct > 25 ? "warning" : "default"}
        />
        <StatCard
          label="Error rate"
          value={`${stats.error_rate.toFixed(1)}%`}
          sublabel={`${stats.error_traces} failed run(s)`}
          tone={stats.error_rate > 10 ? "warning" : "default"}
        />
        <StatCard
          label="Avg cost / run"
          value={formatUsd(stats.avg_cost_usd)}
          tone="accent"
        />
      </div>

      <div className="dashboard-panels">
        <section className="panel">
          <div className="panel-header">
            <h3>Spend vs wasted over time</h3>
            <span className="panel-meta mono">14 buckets</span>
          </div>
          <Sparkline buckets={stats.time_series} />
        </section>

        <section className="panel">
          <div className="panel-header">
            <h3>Flags by type</h3>
            <span className="panel-meta">Click bar to filter</span>
          </div>
          {flagEntries.length === 0 ? (
            <div className="empty-inline">No flags detected across recorded runs.</div>
          ) : (
            <div className="flag-bars">
              {flagEntries.map(([flagType, count]) => (
                <button
                  key={flagType}
                  type="button"
                  className="flag-bar-row"
                  onClick={() => navigate(`/traces?flag=${encodeURIComponent(flagType)}`)}
                >
                  <span className="flag-bar-label mono">{flagType}</span>
                  <div className="flag-bar-track">
                    <div
                      className="flag-bar-fill"
                      style={{ width: `${(count / maxFlagCount) * 100}%` }}
                    />
                  </div>
                  <span className="flag-bar-count mono">{count}</span>
                </button>
              ))}
            </div>
          )}
        </section>
      </div>

      <section className="panel">
        <div className="panel-header">
          <h3>Most wasteful runs</h3>
          <Link to="/traces?sort=wasted" className="link-btn">
            Sort all by waste →
          </Link>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Status</th>
                <th>Run</th>
                <th>When</th>
                <th>Steps</th>
                <th>Duration</th>
                <th>Total cost</th>
                <th>Wasted</th>
                <th>Flags</th>
              </tr>
            </thead>
            <tbody>
              {stats.most_wasteful.map((t) => (
                <tr
                  key={t.id}
                  className="clickable-row"
                  onClick={() => navigate(`/traces/${t.id}`)}
                >
                  <td>
                    <span className={`status-dot status-${t.status}`} title={t.status} />
                  </td>
                  <td>
                    <div className="trace-name-cell">
                      <strong>{t.name}</strong>
                      <div className="tag-row">
                        {t.tags.map((tag) => (
                          <span key={tag} className="tag-chip">
                            {tag}
                          </span>
                        ))}
                      </div>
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
                    <div className="flag-pill-group">
                      {t.flags.slice(0, 3).map((f) => (
                        <FlagBadge key={f.id} flag={f} />
                      ))}
                      {t.flags.length > 3 && (
                        <span className="muted mono">+{t.flags.length - 3}</span>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};
