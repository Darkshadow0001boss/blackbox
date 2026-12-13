# BlackBox

> *"When your agent goes down, BlackBox tells you why."*

**BlackBox** is a local-first flight recorder for AI agents. It captures every LLM call, tool invocation, sub-step, error, token count, latency, and estimated dollar cost, automatically flags failure modes (`loop`, `ignored_error`, `retry_storm`, `ungrounded_output`, `cost_spike`, `context_bloat`, `slow_step`, `step_explosion`, `empty_output`, `error_in_output`), surfaces **$ wasted**, generates root-cause diagnoses with concrete fixes (via Claude or an offline heuristic fallback), compares before-and-after runs, and exposes past failures to agents over MCP.

---

## 60-Second Quickstart

```bash
make setup
make demo
```

Then open **http://localhost:8000** in your browser.

`make demo` builds the React frontend (`web/dist`), starts the FastAPI server on `:8000`, seeds the curated demo dataset (including the **flaky baseline** vs **fixed** `research_agent` pair plus 12 historical runs), and prints direct URLs to the dashboard, star traces, and comparison view.

> **Windows without `make`**:
> ```powershell
> py -3.12 -m venv .venv
> .venv\Scripts\pip install -e sdk -e "server[dev]"
> cd web; npm install; npm run build; cd ..
> .venv\Scripts\python examples\seed_demo.py --demo
> ```

---

## 3-Minute Demo Script

1. **Dashboard (`/`)**: Point out the headline red **Wasted spend** card showing how much money burned in loops, retries, and ignored errors across runs, plus the 14-bucket spend-vs-waste chart and flag distribution bars.
2. **Open the Flaky Run**: Click the top wasteful `research_agent` (`baseline`) run. Notice ~$1.90 total spend with >85% wasted across 30 steps.
3. **Inspect Waterfall & Flags Strip**: Show the red/orange hatched loop spanning 14 repeated `web_search` calls returning `429 Too Many Requests` while context grows turn over turn. Click a flag card (`loop`, `ignored_error`, `ungrounded_output`) to highlight the culprit steps.
4. **Play Back the Failure**: Hit **Space** (or click **Play**) on the Playback Bar to watch the playhead step through the loop, showing how the agent ignored the 429s and fabricated `"$4.82 billion"` and a fake URL at the end.
5. **Diagnose**: Click **Diagnose with Claude** (runs Claude when `ANTHROPIC_API_KEY` is set, or the deterministic heuristic engine offline). Jump straight to the root-cause step and review the copy-ready code & prompt fixes.
6. **Prove the Fix in Compare (`/compare`)**: Open **Compare** (auto-loads `baseline` vs `fixed`, or select both on `/traces` and click **Compare selected**). Show the green **IMPROVED** banner (~90%+ cost reduction, ~75% fewer steps, all critical flags resolved) and the aligned step diff.

---

## Architecture

```
+-----------------------+        POST /api/ingest         +-----------------------------+
|   Your AI Agent       |  (batched daemon thread, httpx) |   FastAPI Server (:8000)    |
|  - @blackbox.trace    | ------------------------------> |  - ingest.py (upsert/agg)   |
|  - @blackbox.tool     |                                 |  - detectors.py (10 flags)  |
|  - wrap_anthropic()   |                                 |  - diagnose.py (Claude/heur)|
|  - wrap_openai()      |                                 |  - compare.py / stats.py    |
+-----------------------+                                 +--------------+--------------+
                                                                         |
                                                              SQLite WAL (blackbox.db)
                                                                         |
                          +-------------------------------+--------------+--------------+
                          |                                                             |
               React 18 Cockpit UI (web/dist)                              FastMCP Stdio Server
               - Dashboard / Traces / Playback / Compare                   - list_failed_traces
                                                                           - get_diagnosis / get_lessons
```

---

## SDK Usage (`blackbox`)

```python
import blackbox

blackbox.init(
    server_url="http://localhost:8000",
    enabled=True,
    flush_interval=0.5,
    max_payload_chars=20000,
)

@blackbox.trace(name="research_agent", tags=["v1"])
def run_agent(task: str) -> str:
    with blackbox.span("plan", kind="custom", input={"task": task}) as sp:
        sp.set_output({"steps": ["search", "summarize"]})
    return search_and_answer(task)

@blackbox.tool(name="web_search")
def web_search(query: str) -> dict:
    # Returning {"error": "..."} or "Error..." marks span status="error" without raising
    return {"results": [...]}
```

### Auto-Wrapping Anthropic & OpenAI

```python
import anthropic, openai, blackbox

claude = blackbox.wrap_anthropic(anthropic.Anthropic())
gpt = blackbox.wrap_openai(openai.OpenAI())
```

### Manual LLM Recording & Custom Pricing

```python
blackbox.set_pricing({"my-custom-model": (2.0, 8.0)})
blackbox.record_llm_call(
    model="my-custom-model",
    input={"messages": [...]},
    output="...",
    tokens_in=1200,
    tokens_out=300,
)
blackbox.flush()
```

---

## REST API Reference

| Method & Path | Purpose |
|---|---|
| `GET /api/health` | `{ok, version, diagnosis_mode}` |
| `POST /api/ingest` | Upsert traces & spans, recompute aggregates and flags |
| `GET /api/traces` | List traces (`q`, `status`, `flagged`, `flag`, `tag`, `sort`, `limit`, `offset`) |
| `GET /api/traces/{id}` | Full trace with ordered spans, flags, wasted cost, and diagnosis |
| `DELETE /api/traces/{id}` | Delete a single trace and its spans |
| `DELETE /api/traces` | Delete all traces and spans |
| `POST /api/traces/{id}/diagnose` | Generate/return diagnosis (`{force: bool}`) |
| `POST /api/traces/{id}/tags` | Replace trace tags (`{tags: [...]}`) |
| `GET /api/compare?a={id}&b={id}` | Deltas, flag diff, tool usage, step alignment, verdict |
| `GET /api/stats` | Dashboard totals, 14-bucket time series, flag counts, top wasteful runs |

---

## Detectors & Thresholds

| Flag | Condition | Severity |
|---|---|---|
| `loop` | Exact `(kind, name, normalized_input)` ≥ 3×, or ≥ 5 consecutive tool calls with `SequenceMatcher` similarity ≥ 0.85 | `critical` |
| `ignored_error` | Error span unmentioned in next LLM input, retried identically, or omitted from successful final output | `critical` / `warning` |
| `retry_storm` | ≥ 3 consecutive errors of same tool, or error + ≥ 2 identical retries within 5s | `critical` / `warning` |
| `cost_spike` | Single LLM span ≥ 5× median cost (and ≥ $0.01), or trace total ≥ `COST_ALERT_USD` ($0.50) | `warning` |
| `step_explosion` | `span_count` ≥ 40 (`warning`) or ≥ 80 (`critical`) | `warning` / `critical` |
| `slow_step` | Span `duration_ms` ≥ 10,000ms and ≥ 3× trace median | `info` / `warning` |
| `ungrounded_output` | ≥ 2 unsupported numbers or ≥ 1 unsupported URL vs tool outputs; `critical` if 0 tools succeeded | `warning` / `critical` |
| `context_bloat` | Across ≥ 5 LLM spans, `tokens_in` grows ≥ 3× from first to last | `info` |
| `empty_output` | Completed trace output < 3 chars, or LLM span returned empty completion | `warning` |
| `error_in_output` | Output contains apology/refusal phrases while a tool error occurred | `info` |

---

## MCP Server Setup

Run over stdio:

```bash
make mcp
# or: python -m blackbox_server.mcp_server
```

Add to Claude Code / Claude Desktop:

```bash
claude mcp add blackbox -- python -m blackbox_server.mcp_server
```

Exposed tools:
- `list_failed_traces(limit=10)`
- `get_trace_summary(trace_id)`
- `get_diagnosis(trace_id)`
- `search_similar_failures(description, limit=5)`
- `get_lessons()`

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `BLACKBOX_DB` | `./blackbox.db` | SQLite database path |
| `BLACKBOX_HOST` | `0.0.0.0` | Server bind host |
| `BLACKBOX_PORT` | `8000` | Server port |
| `BLACKBOX_API_KEY` | *(empty)* | Optional `x-api-key` required on `POST /api/ingest` |
| `ANTHROPIC_API_KEY` | *(empty)* | Enables Claude diagnosis mode (falls back to heuristic if unset) |
| `BLACKBOX_DIAGNOSIS_MODEL` | `claude-sonnet-5-5` | Anthropic model used for diagnosis |
| `COST_ALERT_USD` | `0.50` | Trace cost threshold for `cost_spike` |
| `BLACKBOX_URL` | `http://localhost:8000` | SDK target server URL |
| `BLACKBOX_DISABLED` | `0` | Set to `1` to disable SDK telemetry |

---

## Assumptions & Limitations

- **Cost estimation**: LLM costs are estimated from token counts and a built-in prefix table (`sdk/blackbox/pricing.py`); cached tokens or provider discounts are not modeled unless overridden via `blackbox.set_pricing(...)`.
- **Heuristic detectors**: Non-LLM detectors are fast and deterministic, which means `ungrounded_output` or `ignored_error` can occasionally false-positive on specialized phrasing or benign numbers.
- **Single-node SQLite**: Designed for local and single-host use with WAL mode; not built for multi-node distributed ingestion.
- **Auth**: No user login or RBAC is enabled by default; `BLACKBOX_API_KEY` protects ingest when configured.
- **Demo launcher**: `make demo` invokes `examples/seed_demo.py --demo` to build and run cross-platform (Windows + POSIX) without relying on shell background job syntax.
