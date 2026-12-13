export function formatUsd(amount: number): string {
  const abs = Math.abs(amount);
  const sign = amount < 0 ? "-" : "";
  if (abs === 0) return "$0.00";
  if (abs < 0.01) return `${sign}$${abs.toFixed(4)}`;
  return `${sign}$${abs.toFixed(2)}`;
}

export function formatUsdPrecise(amount: number): string {
  if (amount === 0) return "$0.0000";
  if (Math.abs(amount) < 0.01) return `$${amount.toFixed(5)}`;
  return `$${amount.toFixed(4)}`;
}

export function formatDuration(ms: number): string {
  if (ms < 1000) return `${Math.max(0, Math.round(ms))}ms`;
  const sec = ms / 1000;
  if (sec < 60) return `${sec.toFixed(sec < 10 ? 2 : 1)}s`;
  const mins = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  return `${mins}m ${rem}s`;
}

export function formatTokens(count: number): string {
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(2)}M`;
  if (count >= 10_000) return `${(count / 1000).toFixed(1)}k`;
  return count.toLocaleString();
}

export function formatTimeAgo(epochSec: number): string {
  const diff = Math.max(0, Date.now() / 1000 - epochSec);
  if (diff < 60) return `${Math.floor(diff)}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

export function formatOffsetMs(spanStartedAt: number, traceStartedAt: number): string {
  const deltaSec = Math.max(0, spanStartedAt - traceStartedAt);
  if (deltaSec < 0.01) return "+0.0s";
  if (deltaSec < 10) return `+${deltaSec.toFixed(2)}s`;
  return `+${deltaSec.toFixed(1)}s`;
}

export function formatTaskPreview(input: unknown): string {
  if (input === null || input === undefined) return "—";
  if (typeof input === "string") return input;
  if (typeof input === "object" && !Array.isArray(input)) {
    const rec = input as Record<string, unknown>;
    if (typeof rec.task === "string") return rec.task;
    if (typeof rec.query === "string") return rec.query;
  }
  try {
    return JSON.stringify(input);
  } catch {
    return String(input);
  }
}
