import type {
  CompareResponse,
  Diagnosis,
  HealthResponse,
  StatsResponse,
  TraceDetail,
  TraceListResponse,
  TraceSummary,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = (await res.json()) as { detail?: string; message?: string };
      if (data.detail) detail = data.detail;
      else if (data.message) detail = data.message;
    } catch {
      const txt = await res.text().catch(() => "");
      if (txt) detail = txt.slice(0, 200);
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/api/health");
}

export function fetchStats(): Promise<StatsResponse> {
  return request<StatsResponse>("/api/stats");
}

export interface ListTracesParams {
  q?: string;
  status?: string;
  flagged?: boolean;
  flag?: string;
  tag?: string;
  sort?: "recent" | "cost" | "wasted" | "duration";
  limit?: number;
  offset?: number;
}

export function fetchTraces(params: ListTracesParams = {}): Promise<TraceListResponse> {
  const search = new URLSearchParams();
  if (params.q) search.set("q", params.q);
  if (params.status) search.set("status", params.status);
  if (params.flagged !== undefined) search.set("flagged", String(params.flagged));
  if (params.flag) search.set("flag", params.flag);
  if (params.tag) search.set("tag", params.tag);
  if (params.sort) search.set("sort", params.sort);
  if (params.limit !== undefined) search.set("limit", String(params.limit));
  if (params.offset !== undefined) search.set("offset", String(params.offset));
  const qs = search.toString();
  return request<TraceListResponse>(`/api/traces${qs ? `?${qs}` : ""}`);
}

export function fetchTrace(id: string): Promise<TraceDetail> {
  return request<TraceDetail>(`/api/traces/${encodeURIComponent(id)}`);
}

export function deleteAllTraces(): Promise<{ ok: boolean; deleted_count: number }> {
  return request<{ ok: boolean; deleted_count: number }>("/api/traces", {
    method: "DELETE",
  });
}

export function diagnoseTrace(id: string, force = false): Promise<Diagnosis> {
  return request<Diagnosis>(`/api/traces/${encodeURIComponent(id)}/diagnose`, {
    method: "POST",
    body: JSON.stringify({ force }),
  });
}

export function updateTraceTags(id: string, tags: string[]): Promise<TraceSummary> {
  return request<TraceSummary>(`/api/traces/${encodeURIComponent(id)}/tags`, {
    method: "POST",
    body: JSON.stringify({ tags }),
  });
}

export function fetchCompare(a: string, b: string): Promise<CompareResponse> {
  const qs = new URLSearchParams({ a, b }).toString();
  return request<CompareResponse>(`/api/compare?${qs}`);
}
