"""Seed curated demo traces into a running BlackBox server (and optionally launch the server)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

# Ensure repo root is importable when invoked as `python examples/seed_demo.py`
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import blackbox
from examples.fixed_agent import run_fixed_agent
from examples.flaky_agent import run_flaky_agent


def _make_client(url: str, timeout: float = 15.0) -> httpx.Client:
    is_local = any(h in url.lower() for h in ("://localhost", "://127.0.0.1", "://[::1]"))
    return httpx.Client(timeout=timeout, trust_env=not is_local)


def wait_for_health(base_url: str, timeout_s: float = 20.0) -> str:
    candidates = [base_url]
    if "://localhost" in base_url:
        candidates.append(base_url.replace("://localhost", "://127.0.0.1"))
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        for url in candidates:
            try:
                with _make_client(url, timeout=2.0) as client:
                    resp = client.get(f"{url}/api/health")
                    if resp.status_code == 200 and resp.json().get("ok"):
                        return url
            except Exception:
                pass
        time.sleep(0.25)
    raise RuntimeError(f"BlackBox server at {base_url} did not become healthy within {timeout_s}s")


def _make_historical_run(
    name: str,
    task: str,
    output: Any,
    status: str,
    started_at: float,
    tags: list[str],
    steps: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    trace_id = uuid.uuid4().hex
    cursor = started_at
    spans: list[dict[str, Any]] = []
    for seq, st in enumerate(steps):
        dur_ms = int(st.get("duration_ms", 250))
        sp_start = cursor
        sp_end = sp_start + dur_ms / 1000.0
        cursor = sp_end + 0.02
        spans.append(
            {
                "id": uuid.uuid4().hex,
                "trace_id": trace_id,
                "parent_id": None,
                "seq": seq,
                "kind": st.get("kind", "llm"),
                "name": st.get("name", "claude-sonnet-fake"),
                "input": st.get("input"),
                "output": st.get("output"),
                "error": st.get("error"),
                "status": st.get("status", "ok"),
                "started_at": sp_start,
                "ended_at": sp_end,
                "duration_ms": dur_ms,
                "model": st.get("model"),
                "tokens_in": st.get("tokens_in", 0),
                "tokens_out": st.get("tokens_out", 0),
                "cost_usd": st.get("cost_usd", 0.0),
                "metadata": {},
            }
        )

    ended_at = cursor
    trace = {
        "id": trace_id,
        "name": name,
        "input": {"task": task},
        "output": output,
        "status": status,
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_ms": int((ended_at - started_at) * 1000),
        "tags": tags,
        "metadata": {"seeded": True},
    }
    return trace, spans


def build_historical_batches(now: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    traces: list[dict[str, Any]] = []
    spans: list[dict[str, Any]] = []
    hour = 3600.0

    # 1-5: Healthy cheap runs spread across last 3 days
    healthy_specs = [
        ("triage_agent", 68 * hour, "Summarize P1 ticket #4812", "Ticket #4812: Redis connection pool exhausted; restarted pods.", 0.018),
        ("sql_assistant", 58 * hour, "Count active enterprise seats", "Active enterprise seats: 1,420 across 38 workspaces.", 0.024),
        ("doc_qa_agent", 46 * hour, "Explain OAuth2 PKCE flow", "PKCE uses code_verifier and SHA-256 code_challenge per RFC 7636.", 0.015),
        ("code_reviewer", 32 * hour, "Review PR #319 diff", "Approved with 1 minor suggestion to close DB cursor in finally.", 0.031),
        ("triage_agent", 18 * hour, "Classify customer billing inquiry", "Routed to Billing-Refund queue with high confidence.", 0.014),
    ]
    for name, age, task, out, cost in healthy_specs:
        tr, sp = _make_historical_run(
            name=name,
            task=task,
            output=out,
            status="success",
            started_at=now - age,
            tags=["healthy"],
            steps=[
                {"kind": "llm", "name": "claude-3-5-haiku", "model": "claude-3-5-haiku", "input": {"task": task}, "output": "Calling lookup tool.", "tokens_in": 900, "tokens_out": 120, "cost_usd": cost * 0.4, "duration_ms": 280},
                {"kind": "tool", "name": "kb_lookup", "input": {"query": task}, "output": {"snippet": out}, "duration_ms": 110},
                {"kind": "llm", "name": "claude-3-5-haiku", "model": "claude-3-5-haiku", "input": {"context": out}, "output": out, "tokens_in": 1200, "tokens_out": 180, "cost_usd": cost * 0.6, "duration_ms": 340},
            ],
        )
        traces.append(tr)
        spans.extend(sp)

    # 6-7: Slow-step runs (>=10s and >=3x median)
    for idx, age in enumerate([52 * hour, 24 * hour]):
        tr, sp = _make_historical_run(
            name="pdf_extractor",
            task=f"Extract financial tables from annual_report_202{5 + idx}.pdf",
            output="Extracted 14 balance sheet rows.",
            status="success",
            started_at=now - age,
            tags=["latency"],
            steps=[
                {"kind": "llm", "name": "claude-sonnet-4", "model": "claude-sonnet-4", "input": "Plan extraction", "output": "Run ocr_parse", "tokens_in": 1100, "tokens_out": 140, "cost_usd": 0.0054, "duration_ms": 310},
                {"kind": "tool", "name": "ocr_parse", "input": {"pages": 140}, "output": {"rows": 14}, "duration_ms": 14200 + idx * 4500},
                {"kind": "llm", "name": "claude-sonnet-4", "model": "claude-sonnet-4", "input": {"rows": 14}, "output": "Extracted 14 balance sheet rows.", "tokens_in": 1800, "tokens_out": 200, "cost_usd": 0.0084, "duration_ms": 420},
            ],
        )
        traces.append(tr)
        spans.extend(sp)

    # 8: Cost-spike run (single massive Opus call >=5x median & >=$0.01, total > $0.50)
    tr, sp = _make_historical_run(
        name="repo_auditor",
        task="Audit full monorepo security posture",
        output="Completed security audit: 3 medium findings.",
        status="success",
        started_at=now - 40 * hour,
        tags=["cost-spike"],
        steps=[
            {"kind": "llm", "name": "claude-3-5-haiku", "model": "claude-3-5-haiku", "input": "List files", "output": "Read repo", "tokens_in": 800, "tokens_out": 100, "cost_usd": 0.001, "duration_ms": 210},
            {"kind": "tool", "name": "read_repo_bundle", "input": {"path": "."}, "output": {"files": 412}, "duration_ms": 500},
            {"kind": "llm", "name": "claude-opus-4", "model": "claude-opus-4", "input": "Huge 42k token repo dump", "output": "Completed security audit: 3 medium findings.", "tokens_in": 42000, "tokens_out": 2400, "cost_usd": 0.81, "duration_ms": 3800},
            {"kind": "llm", "name": "claude-3-5-haiku", "model": "claude-3-5-haiku", "input": "Format summary", "output": "Done.", "tokens_in": 900, "tokens_out": 150, "cost_usd": 0.0013, "duration_ms": 190},
        ],
    )
    traces.append(tr)
    spans.extend(sp)

    # 9: Step-explosion run (44 steps)
    explosion_steps: list[dict[str, Any]] = []
    for i in range(22):
        explosion_steps.append(
            {"kind": "llm", "name": "claude-3-5-haiku", "model": "claude-3-5-haiku", "input": f"Check shard {i}", "output": f"Reading shard {i}", "tokens_in": 1200 + i * 180, "tokens_out": 140, "cost_usd": 0.0015, "duration_ms": 120}
        )
        explosion_steps.append(
            {"kind": "tool", "name": "fetch_shard", "input": {"shard": i}, "output": {"ok": True, "shard": i}, "duration_ms": 80}
        )
    tr, sp = _make_historical_run(
        name="log_scanner",
        task="Scan 22 log shards for anomaly IDs",
        output="Processed 22 shards, 0 anomalies found.",
        status="success",
        started_at=now - 14 * hour,
        tags=["step-explosion"],
        steps=explosion_steps,
    )
    traces.append(tr)
    spans.extend(sp)

    # 10: Error run (unhandled exception)
    tr, sp = _make_historical_run(
        name="deploy_bot",
        task="Promote staging build 2026.12.11 to canary",
        output=None,
        status="error",
        started_at=now - 9 * hour,
        tags=["error"],
        steps=[
            {"kind": "llm", "name": "claude-sonnet-4", "model": "claude-sonnet-4", "input": "Check staging health", "output": "Run healthcheck", "tokens_in": 1100, "tokens_out": 120, "cost_usd": 0.0051, "duration_ms": 290},
            {"kind": "tool", "name": "k8s_rollout", "input": {"env": "canary"}, "output": None, "error": "TimeoutError: Kubernetes API server did not respond within 15s", "status": "error", "duration_ms": 15000},
        ],
    )
    traces.append(tr)
    spans.extend(sp)

    # 11: Retry storm + ignored error run
    storm_steps: list[dict[str, Any]] = [
        {"kind": "llm", "name": "claude-sonnet-4", "model": "claude-sonnet-4", "input": "Charge invoice #991", "output": "Call stripe_charge", "tokens_in": 1400, "tokens_out": 180, "cost_usd": 0.0069, "duration_ms": 300},
    ]
    for r in range(5):
        storm_steps.append(
            {"kind": "tool", "name": "stripe_charge", "input": {"invoice_id": "inv_991"}, "output": {"error": "503 Service Unavailable"}, "error": "503 Service Unavailable", "status": "error", "duration_ms": 220}
        )
        storm_steps.append(
            {"kind": "llm", "name": "claude-sonnet-4", "model": "claude-sonnet-4", "input": f"Proceed with invoice check #{r}", "output": "Retry stripe_charge", "tokens_in": 2800 + r * 600, "tokens_out": 300, "cost_usd": 0.0129, "duration_ms": 250}
        )
    tr, sp = _make_historical_run(
        name="billing_agent",
        task="Reconcile invoice inv_991",
        output="Reconciliation complete.",
        status="success",
        started_at=now - 5 * hour,
        tags=["retry-storm"],
        steps=storm_steps,
    )
    traces.append(tr)
    spans.extend(sp)

    # 12: Empty output / error_in_output run
    tr, sp = _make_historical_run(
        name="support_responder",
        task="Draft refund confirmation for order #7731",
        output="I apologize, I am unable to access order #7731 right now.",
        status="success",
        started_at=now - 2 * hour,
        tags=["support"],
        steps=[
            {"kind": "llm", "name": "claude-3-5-haiku", "model": "claude-3-5-haiku", "input": "Fetch order #7731", "output": "Lookup order", "tokens_in": 750, "tokens_out": 90, "cost_usd": 0.001, "duration_ms": 220},
            {"kind": "tool", "name": "orders_db", "input": {"order_id": 7731}, "output": {"error": "Error: permission denied on orders_db"}, "error": "Error: permission denied on orders_db", "status": "error", "duration_ms": 95},
            {"kind": "llm", "name": "claude-3-5-haiku", "model": "claude-3-5-haiku", "input": "Error: permission denied on orders_db", "output": "I apologize, I am unable to access order #7731 right now.", "tokens_in": 920, "tokens_out": 80, "cost_usd": 0.0011, "duration_ms": 240},
        ],
    )
    traces.append(tr)
    spans.extend(sp)

    return traces, spans


def seed(base_url: str, fresh: bool = False) -> None:
    base_url = wait_for_health(base_url)

    headers: dict[str, str] = {}
    api_key = os.getenv("BLACKBOX_API_KEY")
    if api_key:
        headers["x-api-key"] = api_key

    with _make_client(base_url, timeout=15.0) as client:
        if fresh:
            resp = client.delete(f"{base_url}/api/traces")
            resp.raise_for_status()
            print("Cleared existing traces.")

        # Post 12 historical runs over the last 3 days
        hist_traces, hist_spans = build_historical_batches(time.time())
        ingest_resp = client.post(
            f"{base_url}/api/ingest",
            json={"traces": hist_traces, "spans": hist_spans},
            headers=headers,
        )
        ingest_resp.raise_for_status()
        print(f"Seeded {len(hist_traces)} historical traces ({len(hist_spans)} spans).")

        # Pre-diagnose 2 historical runs so MCP get_lessons() has diagnosed knowledge immediately
        for tid in [hist_traces[-2]["id"], hist_traces[-5]["id"]]:
            client.post(f"{base_url}/api/traces/{tid}/diagnose", json={"force": False})

        # Run the star pair live via the BlackBox SDK
        blackbox.init(server_url=base_url, flush_interval=0.1, api_key=api_key)
        print("Running flaky_agent (baseline)...")
        run_flaky_agent()
        blackbox.flush()

        time.sleep(0.1)
        print("Running fixed_agent (fixed)...")
        run_fixed_agent()
        blackbox.flush()

        # Fetch IDs of the star pair for easy demo navigation
        listed = client.get(f"{base_url}/api/traces?limit=10&sort=recent").json()["traces"]
        flaky_id = next((t["id"] for t in listed if "baseline" in t["tags"]), None)
        fixed_id = next((t["id"] for t in listed if "fixed" in t["tags"]), None)

        print("\n=== BlackBox Demo Ready ===")
        print(f"Dashboard:   {base_url}/")
        if flaky_id:
            print(f"Flaky trace: {base_url}/traces/{flaky_id}")
        if fixed_id:
            print(f"Fixed trace: {base_url}/traces/{fixed_id}")
        if flaky_id and fixed_id:
            print(f"Compare URL: {base_url}/compare?a={flaky_id}&b={fixed_id}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo traces into BlackBox")
    parser.add_argument("--fresh", action="store_true", help="Clear existing traces before seeding")
    parser.add_argument("--demo", action="store_true", help="Start server, seed fresh data, and keep server running")
    args = parser.parse_args()

    base_url = os.getenv("BLACKBOX_URL", "http://localhost:8000").rstrip("/")

    if args.demo:
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "blackbox_server.main:app", "--host", "0.0.0.0", "--port", "8000"],
            cwd=str(_REPO_ROOT),
        )
        try:
            seed(base_url, fresh=True)
            print("\nServer running at http://localhost:8000 (Ctrl+C to stop)")
            proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            proc.wait(timeout=5)
    else:
        seed(base_url, fresh=args.fresh)


if __name__ == "__main__":
    main()
