import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { diagnoseTrace, fetchTrace, fetchTraces, updateTraceTags } from "../api";
import type { Diagnosis, Flag, TraceDetail, TraceSummary } from "../types";
import { DiagnosisPanel } from "../components/DiagnosisPanel";
import { FlagBadge } from "../components/FlagBadge";
import { JsonView } from "../components/JsonView";
import { PlaybackBar } from "../components/PlaybackBar";
import { StepDetail } from "../components/StepDetail";
import { StepList } from "../components/StepList";
import { Waterfall } from "../components/Waterfall";
import { formatDuration, formatTokens, formatUsd } from "../lib/format";

export const TraceView: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const [trace, setTrace] = useState<TraceDetail | null>(null);
  const [otherTraces, setOtherTraces] = useState<TraceSummary[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [selectedSpanId, setSelectedSpanId] = useState<string | null>(null);
  const [activeFlagId, setActiveFlagId] = useState<string | null>(null);
  const [cursorIndex, setCursorIndex] = useState<number>(0);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [speed, setSpeed] = useState<number>(1);

  const [diagnosis, setDiagnosis] = useState<Diagnosis | null>(null);
  const [diagLoading, setDiagLoading] = useState<boolean>(false);
  const [diagError, setDiagError] = useState<string | null>(null);

  const [copiedId, setCopiedId] = useState<boolean>(false);
  const [newTag, setNewTag] = useState<string>("");
  const [tagsBusy, setTagsBusy] = useState<boolean>(false);

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const [detail, listRes] = await Promise.all([
        fetchTrace(id),
        fetchTraces({ limit: 50, sort: "recent" }),
      ]);
      setTrace(detail);
      setDiagnosis(detail.diagnosis);
      setOtherTraces(listRes.traces.filter((t) => t.id !== detail.id));
      if (detail.spans.length > 0) {
        const lastIdx = detail.spans.length - 1;
        setCursorIndex(lastIdx);
        const flaggedIds = new Set(detail.flags.flatMap((f) => f.span_ids));
        const focus =
          detail.spans.find((sp) => sp.status === "error") ??
          detail.spans.find((sp) => flaggedIds.has(sp.id)) ??
          detail.spans[0];
        setSelectedSpanId(focus.id);
      } else {
        setCursorIndex(0);
        setSelectedSpanId(null);
      }
      setIsPlaying(false);
      setActiveFlagId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load trace");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  const spans = trace?.spans ?? [];

  const flaggedSpanIds = useMemo(() => {
    const set = new Set<string>();
    for (const f of trace?.flags ?? []) {
      for (const sid of f.span_ids) set.add(sid);
    }
    return set;
  }, [trace]);

  const highlightedSpanIds = useMemo(() => {
    if (!activeFlagId || !trace) return new Set<string>();
    const found = trace.flags.find((f) => f.id === activeFlagId);
    return new Set<string>(found?.span_ids ?? []);
  }, [activeFlagId, trace]);

  const selectSpanByIndex = useCallback(
    (idx: number) => {
      if (spans.length === 0) return;
      const clamped = Math.max(0, Math.min(idx, spans.length - 1));
      setCursorIndex(clamped);
      setSelectedSpanId(spans[clamped].id);
    },
    [spans]
  );

  // Playback timer scaled by span duration (250ms..1500ms / speed)
  useEffect(() => {
    if (!isPlaying || spans.length === 0) return;
    if (cursorIndex >= spans.length - 1) {
      setIsPlaying(false);
      return;
    }
    const curr = spans[cursorIndex];
    const baseDelay = Math.min(1500, Math.max(250, curr?.duration_ms || 350));
    const delayMs = Math.max(80, Math.round(baseDelay / speed));

    const timer = window.setTimeout(() => {
      const nextIdx = cursorIndex + 1;
      if (nextIdx >= spans.length) {
        setIsPlaying(false);
      } else {
        selectSpanByIndex(nextIdx);
      }
    }, delayMs);

    return () => window.clearTimeout(timer);
  }, [isPlaying, cursorIndex, spans, speed, selectSpanByIndex]);

  // Keyboard shortcuts: Space play/pause, Left/Right step, j/k next/prev flagged step
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (spans.length === 0) return;

      if (e.code === "Space") {
        e.preventDefault();
        setIsPlaying((prev) => {
          if (!prev && cursorIndex >= spans.length - 1) {
            selectSpanByIndex(0);
          }
          return !prev;
        });
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setIsPlaying(false);
        selectSpanByIndex(cursorIndex + 1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setIsPlaying(false);
        selectSpanByIndex(cursorIndex - 1);
      } else if (e.key === "j" || e.key === "k") {
        const flaggedIndices = spans
          .map((s, idx) => (flaggedSpanIds.has(s.id) || s.status === "error" ? idx : -1))
          .filter((idx) => idx >= 0);
        if (flaggedIndices.length === 0) return;
        e.preventDefault();
        setIsPlaying(false);
        if (e.key === "j") {
          const next = flaggedIndices.find((idx) => idx > cursorIndex) ?? flaggedIndices[0];
          selectSpanByIndex(next);
        } else {
          const prevList = flaggedIndices.filter((idx) => idx < cursorIndex);
          const prev = prevList.length > 0 ? prevList[prevList.length - 1] : flaggedIndices[flaggedIndices.length - 1];
          selectSpanByIndex(prev);
        }
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [spans, cursorIndex, flaggedSpanIds, selectSpanByIndex]);

  const handleSelectSpan = (spanId: string) => {
    setIsPlaying(false);
    setSelectedSpanId(spanId);
    const idx = spans.findIndex((s) => s.id === spanId);
    if (idx >= 0) setCursorIndex(idx);
  };

  const handleClickFlag = (flag: Flag) => {
    if (activeFlagId === flag.id) {
      setActiveFlagId(null);
      return;
    }
    setActiveFlagId(flag.id);
    if (flag.span_ids.length > 0) {
      const firstIdx = spans.findIndex((s) => flag.span_ids.includes(s.id));
      if (firstIdx >= 0) {
        setIsPlaying(false);
        selectSpanByIndex(firstIdx);
      }
    }
  };

  const handleRunDiagnosis = async (force: boolean) => {
    if (!trace) return;
    setDiagLoading(true);
    setDiagError(null);
    try {
      const res = await diagnoseTrace(trace.id, force);
      setDiagnosis(res);
    } catch (err) {
      setDiagError(err instanceof Error ? err.message : "Failed to run diagnosis");
    } finally {
      setDiagLoading(false);
    }
  };

  const handleJumpToStep = (spanSeq: number) => {
    const idx = spans.findIndex((s) => s.seq === spanSeq);
    if (idx >= 0) {
      setIsPlaying(false);
      selectSpanByIndex(idx);
    }
  };

  const handleCopyId = async () => {
    if (!trace) return;
    try {
      await navigator.clipboard.writeText(trace.id);
      setCopiedId(true);
      window.setTimeout(() => setCopiedId(false), 1500);
    } catch {
      // ignore
    }
  };

  const handleAddTag = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trace || !newTag.trim()) return;
    const nextTags = Array.from(new Set([...trace.tags, newTag.trim()]));
    setTagsBusy(true);
    try {
      const updated = await updateTraceTags(trace.id, nextTags);
      setTrace({ ...trace, tags: updated.tags });
      setNewTag("");
    } catch {
      // keep existing
    } finally {
      setTagsBusy(false);
    }
  };

  const handleRemoveTag = async (tagToRemove: string) => {
    if (!trace) return;
    const nextTags = trace.tags.filter((t) => t !== tagToRemove);
    setTagsBusy(true);
    try {
      const updated = await updateTraceTags(trace.id, nextTags);
      setTrace({ ...trace, tags: updated.tags });
    } catch {
      // keep existing
    } finally {
      setTagsBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="page">
        <div className="loading-state">Loading flight recorder trace…</div>
      </div>
    );
  }

  if (error || !trace) {
    return (
      <div className="page">
        <div className="error-state">
          <p>{error ?? "Trace not found"}</p>
          <button type="button" className="btn btn-accent" onClick={() => navigate("/traces")}>
            Back to traces
          </button>
        </div>
      </div>
    );
  }

  const selectedSpan = spans.find((s) => s.id === selectedSpanId) ?? spans[cursorIndex] ?? null;

  return (
    <div className="page">
      <div className="trace-header panel">
        <div className="trace-header-top">
          <div className="trace-title-block">
            <div className="trace-title-row">
              <h1>{trace.name}</h1>
              <span className={`status-pill status-${trace.status}`}>{trace.status}</span>
              <button
                type="button"
                className="id-copy-btn mono"
                onClick={() => void handleCopyId()}
                title="Copy full trace ID"
              >
                {trace.id.slice(0, 12)} {copiedId ? "✓" : "⎘"}
              </button>
            </div>

            <div className="tag-editor">
              {trace.tags.map((tag) => (
                <span key={tag} className="tag-chip tag-removable">
                  {tag}
                  <button
                    type="button"
                    onClick={() => void handleRemoveTag(tag)}
                    disabled={tagsBusy}
                    aria-label={`Remove tag ${tag}`}
                  >
                    ×
                  </button>
                </span>
              ))}
              <form className="tag-add-form" onSubmit={(e) => void handleAddTag(e)}>
                <input
                  type="text"
                  placeholder="+ tag"
                  value={newTag}
                  onChange={(e) => setNewTag(e.target.value)}
                  disabled={tagsBusy}
                />
              </form>
            </div>
          </div>

          <div className="trace-header-actions">
            <select
              defaultValue=""
              onChange={(e) => {
                if (e.target.value) {
                  navigate(`/compare?a=${encodeURIComponent(trace.id)}&b=${encodeURIComponent(e.target.value)}`);
                }
              }}
              aria-label="Compare with another trace"
            >
              <option value="" disabled>
                Compare with…
              </option>
              {otherTraces.map((ot) => (
                <option key={ot.id} value={ot.id}>
                  {ot.name} {ot.tags.length > 0 ? `[${ot.tags.join(",")}]` : ""} ({formatUsd(ot.total_cost_usd)})
                </option>
              ))}
            </select>

            <button
              type="button"
              className="btn btn-accent"
              onClick={() => void handleRunDiagnosis(Boolean(diagnosis))}
              disabled={diagLoading}
            >
              {diagLoading ? "Diagnosing…" : diagnosis ? "Re-run diagnosis" : "Diagnose with Claude"}
            </button>
          </div>
        </div>

        <div className="trace-kpi-strip">
          <div className="kpi">
            <span className="kpi-k">Duration</span>
            <span className="kpi-v mono">{formatDuration(trace.duration_ms)}</span>
          </div>
          <div className="kpi">
            <span className="kpi-k">Steps</span>
            <span className="kpi-v mono">{trace.span_count}</span>
          </div>
          <div className="kpi">
            <span className="kpi-k">Tokens (in / out)</span>
            <span className="kpi-v mono">
              {formatTokens(trace.total_tokens_in)} / {formatTokens(trace.total_tokens_out)}
            </span>
          </div>
          <div className="kpi">
            <span className="kpi-k">Total cost</span>
            <span className="kpi-v mono">{formatUsd(trace.total_cost_usd)}</span>
          </div>
          <div className="kpi">
            <span className="kpi-k">Wasted cost</span>
            <span className={`kpi-v mono ${trace.wasted_cost_usd > 0 ? "text-danger" : ""}`}>
              {formatUsd(trace.wasted_cost_usd)}
              {trace.total_cost_usd > 0 && trace.wasted_cost_usd > 0
                ? ` (${Math.round((trace.wasted_cost_usd / trace.total_cost_usd) * 100)}%)`
                : ""}
            </span>
          </div>
        </div>
      </div>

      {trace.flags.length > 0 && (
        <section className="flags-strip" aria-label="Detected flags">
          {trace.flags.map((flag) => {
            const isActive = activeFlagId === flag.id;
            return (
              <button
                key={flag.id}
                type="button"
                className={`flag-card sev-${flag.severity} ${isActive ? "active" : ""}`}
                onClick={() => handleClickFlag(flag)}
              >
                <div className="flag-card-top">
                  <FlagBadge flag={flag} />
                  {flag.wasted_cost_usd > 0 && (
                    <span className="flag-waste mono">-{formatUsd(flag.wasted_cost_usd)}</span>
                  )}
                </div>
                <div className="flag-card-title">{flag.title}</div>
                <div className="flag-card-desc">{flag.description}</div>
              </button>
            );
          })}
        </section>
      )}

      <PlaybackBar
        totalSteps={spans.length}
        cursorIndex={cursorIndex}
        isPlaying={isPlaying}
        speed={speed}
        onTogglePlay={() => {
          if (!isPlaying && cursorIndex >= spans.length - 1) {
            selectSpanByIndex(0);
          }
          setIsPlaying((p) => !p);
        }}
        onStepBack={() => {
          setIsPlaying(false);
          selectSpanByIndex(cursorIndex - 1);
        }}
        onStepForward={() => {
          setIsPlaying(false);
          selectSpanByIndex(cursorIndex + 1);
        }}
        onSeek={(idx) => {
          setIsPlaying(false);
          selectSpanByIndex(idx);
        }}
        onSpeedChange={setSpeed}
      />

      <section className="panel">
        <div className="panel-header">
          <h3>Execution Waterfall</h3>
          <div className="wf-legend">
            <span><i className="legend-dot kind-llm" /> llm</span>
            <span><i className="legend-dot kind-tool" /> tool</span>
            <span><i className="legend-dot kind-custom" /> agent/custom</span>
            <span><i className="legend-dot legend-flagged" /> flagged</span>
          </div>
        </div>
        <Waterfall
          spans={spans}
          traceStartedAt={trace.started_at}
          traceDurationMs={trace.duration_ms}
          selectedSpanId={selectedSpan?.id ?? null}
          highlightedSpanIds={highlightedSpanIds}
          flaggedSpanIds={flaggedSpanIds}
          cursorIndex={cursorIndex}
          onSelectSpan={handleSelectSpan}
        />
      </section>

      <div className="inspector-grid">
        <div className="panel">
          <StepList
            spans={spans}
            selectedSpanId={selectedSpan?.id ?? null}
            highlightedSpanIds={highlightedSpanIds}
            flaggedSpanIds={flaggedSpanIds}
            cursorIndex={cursorIndex}
            onSelectSpan={handleSelectSpan}
          />
        </div>

        <div className="panel">
          <div className="panel-header">
            <h3>Step Inspector</h3>
          </div>
          <StepDetail
            span={selectedSpan}
            traceStartedAt={trace.started_at}
            flags={trace.flags}
          />
        </div>
      </div>

      <div className="trace-io-grid">
        <div className="panel">
          <JsonView label="Trace Input" value={trace.input} defaultExpanded={true} />
        </div>
        <div className="panel">
          <JsonView label="Trace Output" value={trace.output} defaultExpanded={true} />
        </div>
      </div>

      <DiagnosisPanel
        diagnosis={diagnosis}
        loading={diagLoading}
        error={diagError}
        onRunDiagnosis={(force) => void handleRunDiagnosis(force)}
        onJumpToStep={handleJumpToStep}
      />
    </div>
  );
};
