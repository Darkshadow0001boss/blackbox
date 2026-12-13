export type TraceStatus = "running" | "success" | "error";
export type SpanStatus = "running" | "ok" | "error";
export type SpanKind = "llm" | "tool" | "agent" | "retriever" | "custom";
export type FlagSeverity = "info" | "warning" | "critical";
export type FlagType =
  | "loop"
  | "ignored_error"
  | "retry_storm"
  | "cost_spike"
  | "step_explosion"
  | "slow_step"
  | "ungrounded_output"
  | "context_bloat"
  | "empty_output"
  | "error_in_output";

export interface Flag {
  id: string;
  type: FlagType;
  severity: FlagSeverity;
  title: string;
  description: string;
  span_ids: string[];
  wasted_cost_usd: number;
  wasted_tokens: number;
}

export interface DiagnosisRootCause {
  span_seq: number;
  span_id: string | null;
  title: string;
  explanation: string;
}

export interface DiagnosisIssue {
  title: string;
  severity: FlagSeverity;
  span_seqs: number[];
  explanation: string;
}

export interface DiagnosisFix {
  title: string;
  target: "prompt" | "tool" | "code" | "config";
  description: string;
  suggested_change: string;
  expected_impact: string;
}

export interface Diagnosis {
  source: "claude" | "heuristic";
  model: string;
  generated_at: number;
  summary: string;
  root_cause: DiagnosisRootCause;
  issues: DiagnosisIssue[];
  fixes: DiagnosisFix[];
  estimated_savings_usd_per_run: number;
  confidence: "high" | "medium" | "low";
  note: string | null;
}

export interface Span {
  id: string;
  trace_id: string;
  parent_id: string | null;
  seq: number;
  kind: SpanKind;
  name: string;
  input: unknown;
  output: unknown;
  error: string | null;
  status: SpanStatus;
  started_at: number;
  ended_at: number | null;
  duration_ms: number;
  model: string | null;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  metadata: Record<string, unknown>;
}

export interface TraceSummary {
  id: string;
  name: string;
  input: unknown;
  output: unknown;
  status: TraceStatus;
  started_at: number;
  ended_at: number | null;
  duration_ms: number;
  total_cost_usd: number;
  total_tokens_in: number;
  total_tokens_out: number;
  span_count: number;
  tags: string[];
  metadata: Record<string, unknown>;
  flags: Flag[];
  wasted_cost_usd: number;
  diagnosis: Diagnosis | null;
}

export interface TraceDetail extends TraceSummary {
  spans: Span[];
}

export interface TraceListResponse {
  traces: TraceSummary[];
  total: number;
}

export interface HealthResponse {
  ok: boolean;
  version: string;
  diagnosis_mode: "claude" | "heuristic";
}

export interface DeltaMetric {
  a: number;
  b: number;
  diff: number;
  pct: number | null;
}

export interface ToolUsageItem {
  name: string;
  a: number;
  b: number;
}

export interface AlignmentRow {
  a_seq: number | null;
  b_seq: number | null;
  a_span_id: string | null;
  b_span_id: string | null;
  name: string;
  kind: string;
  a_status: string | null;
  b_status: string | null;
  a_cost_usd: number | null;
  b_cost_usd: number | null;
  a_duration_ms: number | null;
  b_duration_ms: number | null;
  a_flagged: boolean;
  b_flagged: boolean;
  change: "matched" | "removed" | "added";
}

export interface CompareResponse {
  a: TraceSummary;
  b: TraceSummary;
  deltas: Record<string, DeltaMetric>;
  flags_resolved: string[];
  flags_introduced: string[];
  tool_usage: ToolUsageItem[];
  alignment: AlignmentRow[];
  verdict: "improved" | "regressed" | "mixed" | "unchanged";
  headline: string;
}

export interface StatsBucket {
  bucket_start: number;
  bucket_end: number;
  label: string;
  total_cost_usd: number;
  wasted_cost_usd: number;
  trace_count: number;
}

export interface StatsResponse {
  total_traces: number;
  total_cost_usd: number;
  total_wasted_cost_usd: number;
  wasted_pct: number;
  flagged_traces: number;
  flagged_pct: number;
  error_traces: number;
  error_rate: number;
  avg_cost_usd: number;
  flag_counts: Record<string, number>;
  time_series: StatsBucket[];
  most_wasteful: TraceSummary[];
}
