# BUILD PROMPT: BlackBox — a flight recorder for AI agents

You are a senior full-stack engineer. Build the complete product described below in **one pass**, in a new empty repository. Do not ask me questions. Do not stop to propose phases or plans. Make every decision yourself using the defaults in this document, write every file in full (no placeholders, no `TODO`, no "implement later", no stubbed functions), then install dependencies, run the tests, run the demo seed script, and fix anything that fails until the Definition of Done at the bottom is satisfied. If something is ambiguous, pick the simplest option that works and note it in the README.

I am a solo developer entering a 48-hour hackathon (theme: AI agents and tools). The thing that wins is a **working, visually convincing demo** of finding out why an agent misbehaved, getting an AI diagnosis, and proving a fix worked. Optimize for that.

---

## 1. Product summary

**BlackBox** records everything an AI agent does (LLM calls, tool calls, sub-steps, errors, token usage, cost, latency), stores it as a trace, and lets a developer:

1. **Replay** a run step by step in a web dashboard (timeline and waterfall).
2. **See automatic flags** on problems: loops, ignored errors, retry storms, cost spikes, step explosions, slow steps, possible hallucinations.
3. **Click "Diagnose"** and get a Claude-written root-cause analysis with concrete fixes (prompt, tool, code or config changes).
4. **Compare two runs** (before and after a fix) and show the savings in cost, tokens, steps and time.
5. Let agents **query their own past failures through an MCP server**.

Headline number the UI should surface everywhere it makes sense: **"$ wasted"**, the money spent on steps that were part of loops, retries or ignored failures.

Tagline: *"When your agent goes down, BlackBox tells you why."*

---

## 2. Tech stack (fixed, do not substitute)

- **SDK**: Python 3.10+, package import name `blackbox`. Dependencies: `httpx` only (plus stdlib). Optional extras: `anthropic`, `openai` (never imported at module top-level; import lazily inside the wrapper helpers).
- **Server**: Python 3.10+, FastAPI, Uvicorn, Pydantic v2, stdlib `sqlite3` (WAL mode, no ORM), `httpx`, `anthropic` (for diagnosis), `mcp` (official Python MCP SDK, `FastMCP`) for the MCP server, `python-dotenv`.
- **Frontend**: Vite + React 18 + TypeScript, `react-router-dom` v6, plain CSS (no Tailwind, no UI kit, no chart library; draw the waterfall and sparklines with divs and inline SVG). Built output in `web/dist` is served by FastAPI at `/`.
- **Tests**: `pytest` for the detectors, ingest and diagnosis fallback.
- **Package management**: one root `Makefile` plus a `README.md`. Use a `pyproject.toml` for the SDK (`sdk/`) and one for the server (`server/`). Use a Python venv at `.venv`.

---

## 3. Repository layout (create exactly this)

```
blackbox/
├── README.md
├── Makefile
├── .env.example
├── .gitignore
├── sdk/
│   ├── pyproject.toml
│   └── blackbox/
│       ├── __init__.py          # public API
│       ├── client.py            # background batching transport
│       ├── context.py           # contextvars for current trace/span
│       ├── tracer.py            # trace(), span(), tool() decorators and context managers
│       ├── pricing.py           # model price table and cost estimation
│       ├── wrappers.py          # wrap_anthropic(), wrap_openai()
│       └── serialize.py         # safe JSON serialization and truncation
├── server/
│   ├── pyproject.toml
│   ├── blackbox_server/
│   │   ├── __init__.py
│   │   ├── main.py              # FastAPI app, static serving, CORS
│   │   ├── config.py            # env config
│   │   ├── db.py                # sqlite schema and queries
│   │   ├── models.py            # Pydantic models
│   │   ├── ingest.py            # ingest + trace aggregation
│   │   ├── detectors.py         # all flag detectors
│   │   ├── diagnose.py          # Claude diagnosis + heuristic fallback
│   │   ├── compare.py           # run comparison logic
│   │   ├── stats.py             # dashboard aggregates
│   │   └── mcp_server.py        # FastMCP server exposing tools
│   └── tests/
│       ├── test_detectors.py
│       ├── test_ingest.py
│       ├── test_compare.py
│       └── test_diagnose_fallback.py
├── examples/
│   ├── fake_llm.py              # deterministic fake LLM used by demo agents
│   ├── flaky_agent.py           # BAD agent: loops, ignores 429, hallucinates
│   ├── fixed_agent.py           # GOOD agent: same task, fixed
│   ├── real_claude_agent.py     # optional real agent using the anthropic SDK + wrap_anthropic
│   └── seed_demo.py             # sends a curated set of traces to the server
└── web/
    ├── package.json
    ├── tsconfig.json
    ├── vite.config.ts           # dev proxy /api -> http://localhost:8000
    ├── index.html
    └── src/
        ├── main.tsx
        ├── App.tsx
        ├── api.ts
        ├── types.ts
        ├── styles.css
        ├── lib/format.ts        # money, duration, token, time-ago formatters
        ├── components/
        │   ├── Layout.tsx
        │   ├── FlagBadge.tsx
        │   ├── Waterfall.tsx
        │   ├── StepList.tsx
        │   ├── StepDetail.tsx
        │   ├── JsonView.tsx     # collapsible, copyable JSON/text viewer
        │   ├── PlaybackBar.tsx
        │   ├── DiagnosisPanel.tsx
        │   ├── Sparkline.tsx
        │   └── StatCard.tsx
        └── pages/
            ├── Dashboard.tsx    # route "/"
            ├── Traces.tsx       # route "/traces"
            ├── TraceView.tsx    # route "/traces/:id"
            └── Compare.tsx      # route "/compare?a=...&b=..."
```

---

## 4. Data model

### 4.1 Trace (one agent run)

| field | type | notes |
|---|---|---|
| `id` | str | uuid4 hex, generated by SDK |
| `name` | str | e.g. "research_agent" |
| `input` | JSON | the task/input given to the agent |
| `output` | JSON/str | final answer |
| `status` | enum | `running`, `success`, `error` |
| `started_at` / `ended_at` | float | unix epoch seconds |
| `duration_ms` | int | computed |
| `total_cost_usd` | float | sum of span costs |
| `total_tokens_in` / `total_tokens_out` | int | |
| `span_count` | int | |
| `tags` | list[str] | free-form, e.g. `["baseline"]`, `["fixed"]` |
| `metadata` | dict | free-form |
| `flags` | list[Flag] | computed by server |
| `wasted_cost_usd` | float | computed by server (see 6.2) |
| `diagnosis` | object or null | cached Claude diagnosis |

### 4.2 Span (one step)

| field | type | notes |
|---|---|---|
| `id` | str | uuid4 hex |
| `trace_id` | str | |
| `parent_id` | str or null | for nesting |
| `seq` | int | order of start within the trace (assigned by SDK) |
| `kind` | enum | `llm`, `tool`, `agent`, `retriever`, `custom` |
| `name` | str | tool name, model name or step label |
| `input` | JSON | args / messages (truncated, see 5.5) |
| `output` | JSON | result / completion |
| `error` | str or null | exception type and message if raised, or error text returned by the tool |
| `status` | enum | `ok`, `error` |
| `started_at` / `ended_at` | float | |
| `duration_ms` | int | |
| `model` | str or null | llm spans |
| `tokens_in` / `tokens_out` | int | llm spans |
| `cost_usd` | float | llm spans (estimated); tool spans may set a manual cost |
| `metadata` | dict | |

### 4.3 Flag

```json
{
  "id": "uuid",
  "type": "loop | ignored_error | retry_storm | cost_spike | step_explosion | slow_step | ungrounded_output | context_bloat | empty_output | error_in_output",
  "severity": "info | warning | critical",
  "title": "short human title",
  "description": "one or two sentences explaining it with concrete numbers",
  "span_ids": ["..."],
  "wasted_cost_usd": 0.0,
  "wasted_tokens": 0
}
```

### 4.4 SQLite schema

Tables `traces` and `spans` with JSON columns stored as TEXT (`input`, `output`, `metadata`, `flags`, `diagnosis`, `tags`). Indexes: `spans(trace_id, seq)`, `traces(started_at DESC)`, `traces(status)`. Open the DB with `PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;`. Create tables automatically on server start. DB path from env `BLACKBOX_DB` (default `./blackbox.db`). Use a small connection helper with a thread lock so FastAPI threadpool access is safe. Ingest is an **upsert** by `id` so the SDK can send a span first as "running" and then again when finished.

---

## 5. SDK (`sdk/blackbox`)

### 5.1 Public API (exported from `blackbox/__init__.py`)

```python
import blackbox

blackbox.init(server_url="http://localhost:8000", enabled=True, flush_interval=0.5, max_payload_chars=20000)

@blackbox.trace(name="research_agent", tags=["baseline"])     # decorator for sync + async functions
def run_agent(task: str) -> str: ...

@blackbox.tool(name="web_search")                              # decorator for sync + async functions; kind="tool"
def web_search(query: str) -> dict: ...

with blackbox.span("planning", kind="custom", input={"x": 1}) as s:   # context manager (also async-compatible via `async with`)
    s.set_output(...); s.set_metadata(k=v); s.set_error("...")

blackbox.record_llm_call(model="...", input=..., output=..., tokens_in=..., tokens_out=..., cost_usd=None, error=None)  # manual LLM span

client = blackbox.wrap_anthropic(anthropic.Anthropic())        # patches client.messages.create (sync) and AsyncAnthropic equivalent
client = blackbox.wrap_openai(openai.OpenAI())                 # patches client.chat.completions.create

blackbox.flush()                                               # blocks until queue is sent (also registered with atexit)
blackbox.current_trace_id()
```

### 5.2 Behavior requirements

- Uses `contextvars` so nesting works across threads/async tasks. A span created inside a `@trace` function becomes a child of the current span automatically. A `@tool` or `span` used **outside** any trace creates an implicit single-span trace so nothing is silently dropped.
- `@trace` marks the trace `success` on normal return (stores the return value as `output`), or `error` if an exception propagates (stores the exception as `error` on the trace's root and re-raises the original exception untouched).
- `@tool`: records args (bound by parameter names using `inspect.signature`) as `input`, return value as `output`. **If the tool returns a dict containing an `error` key, or a string starting with `Error`, mark the span `status="error"` with that text but do not raise.** (Many agents get errors as return values. This is critical for the "ignored error" detector.) If the tool raises, record the exception, mark `error`, and re-raise.
- `wrap_anthropic`: after each `messages.create` call, record an `llm` span with `model`, the `messages` and `system` as input, the response content blocks (text and tool_use) as output, and `usage.input_tokens` / `usage.output_tokens` for tokens. Streaming calls (`stream=True`) are passed through untouched with a single span recorded without tokens (do not break streaming). `wrap_openai` does the same using `usage.prompt_tokens` / `usage.completion_tokens`.
- **Never crash or slow the host agent.** All transport happens on a daemon background thread with a bounded `queue.Queue` (max 10,000 items; drop oldest on overflow). Network errors are swallowed and retried with exponential backoff up to 3 times, then dropped; log at `logging.DEBUG` only. `init(enabled=False)` or env `BLACKBOX_DISABLED=1` turns everything into no-ops while decorators still call the wrapped function normally.
- Transport sends `POST {server_url}/api/ingest` with JSON `{"traces": [...], "spans": [...]}` batches every `flush_interval` seconds or when 50 items are queued. Env fallbacks: `BLACKBOX_URL`, `BLACKBOX_API_KEY` (sent as `x-api-key` header if set; server enforces it only if `BLACKBOX_API_KEY` is set on the server).
- Spans are sent on start (status running) and again on end, so a crash mid-run still leaves visible evidence in the dashboard.

### 5.3 `pricing.py`

A dict mapping model-name prefixes to `(input_per_million_usd, output_per_million_usd)` with sensible approximate defaults for current Claude models (Opus, Sonnet, Haiku families), common OpenAI models, and a `DEFAULT` fallback. Put a clear comment at the top that these are estimates and can be overridden via `blackbox.set_pricing({...})`. `estimate_cost(model, tokens_in, tokens_out)` matches by longest prefix, case-insensitive.

### 5.4 Fake/offline friendliness

`record_llm_call` and the wrappers must work with no API keys so the demo agents can run fully offline using `examples/fake_llm.py`.

### 5.5 Serialization

`serialize.py`: `safe_json(obj, max_chars)` converts arbitrary Python objects (dataclasses, Pydantic models, bytes, exceptions, objects with `__dict__`, anthropic/openai response objects via `model_dump()` when available) to JSON-safe values; truncates any string beyond `max_chars` with a `"… [truncated N chars]"` suffix; never raises.

---

## 6. Server (`server/blackbox_server`)

### 6.1 REST API (all under `/api`, JSON)

| method + path | purpose |
|---|---|
| `GET /api/health` | `{ok: true, version, diagnosis_mode: "claude" or "heuristic"}` |
| `POST /api/ingest` | upsert traces and spans; after upserting, recompute aggregates and flags for each affected trace |
| `GET /api/traces` | list with query params `q` (search name/input/output/tag), `status`, `flagged` (bool), `tag`, `sort` (`recent`, `cost`, `wasted`, `duration`), `limit`, `offset`. Returns summary objects (no spans) and `total` |
| `GET /api/traces/{id}` | full trace with spans ordered by `seq`, flags, wasted cost, diagnosis |
| `DELETE /api/traces/{id}` | delete trace and spans |
| `DELETE /api/traces` | delete everything (used by a "Reset demo data" button) |
| `POST /api/traces/{id}/diagnose` | run diagnosis (body `{force: bool}`), cache in the trace row, return it |
| `GET /api/compare?a={id}&b={id}` | comparison result (see 6.4) |
| `GET /api/stats` | dashboard aggregates (see 6.5) |
| `POST /api/traces/{id}/tags` | body `{tags: [..]}` replaces tags |

Serve `web/dist` at `/` with SPA fallback to `index.html` for non-`/api` paths when the folder exists; otherwise `/` returns a small JSON message explaining to run `make web-build`. Enable permissive CORS for dev.

### 6.2 Aggregation on ingest

After each upsert for a trace: recompute `span_count`, `total_cost_usd`, `total_tokens_in/out`, `duration_ms`, and `status` (if any root span errored and the trace has ended, `error`; the SDK also sends the explicit trace status, which wins). Then run all detectors and store flags and `wasted_cost_usd` (sum of flag `wasted_cost_usd` with **de-duplication per span**: a span counted as wasted by two flags is counted once). Spans of kind `agent`/`custom` that only wrap other spans carry zero cost, so no double counting of parents.

### 6.3 Detectors (`detectors.py`) — implement ALL of these as pure functions `detect_*(trace, spans) -> list[Flag]` plus `run_all_detectors(trace, spans)`

Use only non-LLM heuristics here so they are fast, deterministic and testable. Thresholds are constants at the top of the file.

1. **loop**: Consider `tool` spans (and `llm` spans). Normalize the input by JSON-dumping with sorted keys and lowercasing/stripping strings. If the same `(name, normalized_input)` appears **≥ 3 times**, flag `critical`. Also detect near-duplicate loops: same tool name called ≥ 5 times consecutively with inputs whose string similarity (`difflib.SequenceMatcher` ratio) ≥ 0.85. Wasted cost/tokens = cost and tokens of the **llm spans that occurred between the repeated calls** (the reasoning turns that drove the repetition) plus the cost of the repeated tool spans themselves, excluding the first occurrence. Title like "Loop: `web_search` called 14× with the same input".
2. **ignored_error**: A span with `status="error"` that is followed (next sibling/next span in `seq` order) by a span that proceeds as if it didn't happen. Define "ignored" as: the next `llm` span's input does not mention the error text/keywords (check the first 40 chars of the error and common words like "error", "failed", "429", "rate limit", "timeout" in the serialized input), **or** the next tool span is an identical retry (same name and input), **or** the trace's final output is produced and never references the failure. Severity `critical` if the trace ended `success` despite an unresolved tool error that was never succeeded afterwards by the same tool; otherwise `warning`.
3. **retry_storm**: ≥ 3 consecutive error spans of the same tool, or an error span followed immediately by ≥ 2 identical retries within a 5-second window. Wasted = cost of all but the last attempt.
4. **cost_spike**: (a) any single llm span whose cost ≥ 5× the median llm span cost in the trace (and ≥ $0.01); (b) the trace total cost ≥ `COST_ALERT_USD` (default 0.50, env-overridable through config). `warning`.
5. **step_explosion**: `span_count` ≥ 40 → `warning`; ≥ 80 → `critical`.
6. **slow_step**: any span with `duration_ms` ≥ 10,000 and ≥ 3× the trace's median span duration → `info`/`warning`.
7. **ungrounded_output**: Heuristic hallucination check on the final trace output (only if the trace has at least one tool span with a non-error output). Extract from the final output: numbers with ≥ 3 digits or containing a decimal/percent/currency symbol, URLs, and capitalized multi-word entities (2–4 consecutive Capitalized words). Build a corpus from all tool outputs and the trace input (lowercased, serialized). Any extracted number or URL not found in that corpus is "unsupported". If ≥ 2 unsupported items (or ≥ 1 URL), flag `warning` listing up to 5 items in the description. Also flag `critical` if every tool call errored but the output still presents specific facts/numbers (final answer has ≥ 2 numbers and zero successful tool outputs).
8. **context_bloat**: for llm spans in order, if `tokens_in` grows ≥ 3× between the first and last llm span with ≥ 5 llm spans, flag `info` with the numbers.
9. **empty_output**: trace ended with empty/None/very short (< 3 chars) output, or an llm span returned an empty completion → `warning`.
10. **error_in_output**: the final output contains strings like "I apologize", "I couldn't", "unable to", "as an AI" and a tool error exists in the trace → `info`.

Every flag has a human-readable `description` with concrete numbers (counts, dollars, step indices as "step #N" using `seq + 1`).

### 6.4 Compare (`compare.py`)

`GET /api/compare?a=&b=` returns:

```json
{
  "a": {trace summary}, "b": {trace summary},
  "deltas": {
    "cost_usd": {"a": 2.04, "b": 0.15, "diff": -1.89, "pct": -92.6},
    "tokens_in": {...}, "tokens_out": {...}, "span_count": {...},
    "duration_ms": {...}, "wasted_cost_usd": {...}, "flag_count": {...}, "tool_error_count": {...}
  },
  "flags_resolved": [flag types present in a but not in b],
  "flags_introduced": [flag types present in b but not in a],
  "tool_usage": [{"name": "web_search", "a": 14, "b": 2}],
  "alignment": [ {"a_seq": 0, "b_seq": 0, "name": "...", "kind": "..."} ... ],
  "verdict": "improved | regressed | mixed | unchanged",
  "headline": "Run B cost 92.6% less and used 78% fewer steps; resolved: loop, ignored_error"
}
```

Alignment: simple sequence alignment over `(kind, name)` using `difflib.SequenceMatcher` on the two lists, producing matched, only-in-A and only-in-B rows for side-by-side display. Verdict: `improved` if cost and (steps or flags) went down with no new critical flags; `regressed` if cost up > 10% or new critical flags; else `mixed`/`unchanged`.

### 6.5 Stats (`stats.py`)

`GET /api/stats` returns: total traces, total cost, total wasted cost, flagged trace count and percentage, error rate, avg cost per trace, flag counts by type, a 14-bucket time series (cost and wasted cost per bucket across the data's time range), and the top 5 most wasteful traces.

### 6.6 Diagnosis (`diagnose.py`)

`diagnose(trace, spans, force=False)`:

1. Return the cached diagnosis if present and not `force`.
2. If `ANTHROPIC_API_KEY` is set: call the Anthropic Messages API with model from env `BLACKBOX_DIAGNOSIS_MODEL` (default `claude-sonnet-5-5`), `max_tokens=2000`, and a system prompt instructing it to act as an expert agent debugger and **respond with only a single JSON object** matching the schema below. The user message contains a compact serialization of the trace: the task input, final output, flags already detected, and every step as `#seq kind name | status | duration | tokens | cost | input (truncated to 600 chars) | output (truncated to 600 chars) | error`. Cap the whole prompt at ~60k characters by truncating middle steps with a note. Parse robustly (strip code fences, find the first `{`…last `}`); on parse failure retry once with a repair instruction; on API failure fall back to the heuristic diagnosis and set `source: "heuristic"` with a `note` field explaining why.
3. If no key: build a **heuristic diagnosis** from the flags (so the demo works offline and looks good): root cause = highest-severity flag's first span; fixes = a lookup of canned but specific suggestions per flag type (e.g. loop → "Add a max-retries guard and track previous queries; tell the model in the system prompt not to repeat identical tool calls", ignored_error → "Return structured errors the model must acknowledge; add 'if a tool fails, say so, don't invent results'", retry_storm → "Exponential backoff with jitter and a circuit breaker", ungrounded_output → "Require citations that quote tool output; add a verification step", cost_spike/context_bloat → "Summarize history or trim tool outputs", step_explosion → "Add a step budget"), filling in real tool names, counts and dollar amounts from the trace.

Diagnosis schema (both modes return this):

```json
{
  "source": "claude | heuristic",
  "model": "…",
  "generated_at": 1700000000.0,
  "summary": "2–3 sentence plain-English explanation of what went wrong",
  "root_cause": {"span_seq": 6, "span_id": "…", "title": "…", "explanation": "…"},
  "issues": [{"title": "…", "severity": "critical|warning|info", "span_seqs": [6,7,8], "explanation": "…"}],
  "fixes": [{"title": "…", "target": "prompt|tool|code|config", "description": "…", "suggested_change": "concrete snippet or diff-style text the developer can paste", "expected_impact": "e.g. removes ~$1.80 of waste per run"}],
  "estimated_savings_usd_per_run": 1.89,
  "confidence": "high|medium|low",
  "note": null
}
```

Validate and normalize the output with Pydantic (fill missing optional fields with defaults; never 500 on a malformed model answer).

### 6.7 MCP server (`mcp_server.py`)

Using `FastMCP`, expose a stdio MCP server runnable via `python -m blackbox_server.mcp_server` that reads the same SQLite DB (read-only access via the same db module). Tools:

- `list_failed_traces(limit: int = 10)`: recent traces with `status=error` or any `critical` flag.
- `get_trace_summary(trace_id: str)`: compact text of the steps, flags and wasted cost.
- `get_diagnosis(trace_id: str)`: returns the cached diagnosis or runs it.
- `search_similar_failures(description: str, limit: int = 5)`: keyword/flag-type match over flag titles/descriptions and span errors, returning matching traces with their fixes if diagnosed.
- `get_lessons()`: aggregated top recurring flag types and the most common fix titles across all diagnosed traces (a "lessons learned" list an agent can add to its prompt).

Document in the README how to add it to Claude Desktop / Claude Code (`claude mcp add blackbox -- python -m blackbox_server.mcp_server`).

### 6.8 Config (`config.py`)

Env vars with defaults: `BLACKBOX_DB=./blackbox.db`, `BLACKBOX_HOST=0.0.0.0`, `BLACKBOX_PORT=8000`, `BLACKBOX_API_KEY` (optional), `ANTHROPIC_API_KEY` (optional), `BLACKBOX_DIAGNOSIS_MODEL=claude-sonnet-5-5`, `COST_ALERT_USD=0.50`. Load `.env` with python-dotenv. Provide `.env.example`.

---

## 7. Frontend (`web/`)

### 7.1 Visual design (important; this is judged visually)

A "flight recorder / cockpit" aesthetic: **dark theme** (near-black blue-gray background `#0b0f14`, panels `#121923`, borders `#1f2a37`), a signal-amber accent (`#ffb020`) for brand and highlights, red (`#ff4d4f`) critical, orange (`#ff9f43`) warning, blue (`#4da3ff`) info, green (`#2ecc71`) success. Fonts: system UI sans for text and `ui-monospace, SFMono-Regular, Menlo, monospace` for numbers, IDs and JSON. Subtle glow on critical elements, 8px radius, tight, dense but readable layout, smooth hover/selection transitions. Header shows a small inline-SVG black-box logo and the wordmark "BlackBox" with the tagline. Fully responsive down to tablet width. Also add `prefers-color-scheme` is NOT needed (dark only).

### 7.2 Routing and pages

**Layout**: top bar with logo, nav links (Dashboard, Traces, Compare), a server health pill (green "connected" / red "offline", polling `/api/health` every 10 s, with a tooltip showing diagnosis mode "Claude" or "Heuristic"), and a "Reset demo data" menu with confirmation that calls `DELETE /api/traces`.

**Dashboard (`/`)**:
- Row of `StatCard`s: Total runs, Total spend, **Wasted spend** (big, red, with % of total), Flagged runs (% of runs), Error rate, Avg cost / run.
- Two panels: "Spend vs wasted over time" (inline-SVG stacked area/bars from the 14 buckets) and "Flags by type" (horizontal bars with counts, clicking a bar navigates to `/traces?flag=type`; support a `flag` filter param by adding it to the list endpoint).
- "Most wasteful runs" table (top 5) linking to the trace view.
- Empty state with a friendly message and a code snippet showing how to instrument an agent and how to run `make seed`.

**Traces (`/traces`)**:
- Search box, status filter, "flagged only" toggle, sort select, tag chips. Table columns: status dot, name, time ago, steps, duration, cost, wasted (red if > 0), flag badges (icons + count), tags. Row click opens the trace. Checkbox on rows; selecting exactly two enables a "Compare selected" button that goes to `/compare?a=…&b=…` (older = A, newer = B unless tags say otherwise). Paginated (25 per page). Auto-refresh every 5 s when any trace is `running`.

**Trace view (`/traces/:id`)** — the centerpiece:
- Header: trace name, status badge, id (copy button), tags (editable, adds via `POST /tags`), key metrics (duration, steps, tokens in/out, cost, wasted cost), "Diagnose with Claude" primary button, and a "Compare with…" dropdown listing other traces.
- **Flags strip**: all flags as clickable cards sorted by severity; clicking highlights the related steps (selected state in list and waterfall) and scrolls the step list to the first one.
- **Playback bar** (`PlaybackBar`): Play/Pause, Step back, Step forward, speed select (0.5×, 1×, 2×, 4×), and a scrubber. Playback advances a cursor through steps in `seq` order (real-time scaled by span durations, min 250 ms per step, max 1.5 s); steps after the cursor are dimmed in the waterfall and list; the detail panel follows the cursor. Keyboard: Space = play/pause, ← → = step, `j`/`k` = next/prev flagged step.
- **Waterfall** (`Waterfall`): horizontal time axis with a row per span (indented by nesting depth), bar color by kind (llm = blue, tool = purple, agent/custom = gray), red outline for error, red/orange hatch overlay for spans inside a flag, bar width proportional to duration with a minimum visible width, duration label, hover tooltip with name, tokens, cost. Clicking selects the step. A vertical playhead line shows the cursor.
- **Step list** (`StepList`): compact numbered list `#1 llm claude-… 1.2s $0.0041` with status/flag markers; supports "show only flagged/errored" toggle and kind filter.
- **Step detail** (`StepDetail`): selected step's metadata grid (kind, status, model, duration, tokens in/out, cost, started offset) plus `JsonView` panels for Input, Output, Error, Metadata, and a list of flags that include this step. `JsonView`: collapsible tree for objects, preformatted text for strings, "Copy" button, long strings collapsed with "Show more", keys highlighted, and handles huge payloads without freezing (render lazily).
- **Diagnosis panel** (`DiagnosisPanel`): empty state with a button; loading skeleton while running; result shows summary, a "Root cause" card (button "Jump to step #N"), issues list, fixes as expandable cards (target badge, description, `suggested_change` in a code block with copy button, expected impact), estimated savings per run, source badge ("Claude" or "Heuristic"), confidence, "Re-run diagnosis" (`force: true`). Errors shown inline, never a blank screen.

**Compare (`/compare?a=&b=`)**:
- Two selectors (searchable dropdowns) to pick traces if params missing.
- Big verdict banner with the `headline`, colored by verdict (green improved, red regressed, amber mixed).
- Metric cards for cost, wasted, steps, tokens, duration, flags with A → B values, arrow, and percentage delta (green when lower is better).
- "Tool usage" mini bar comparison (A vs B counts per tool).
- Side-by-side aligned step table from `alignment` (A on left, B on right, empty cells where a step exists on only one side, red tint for only-in-A steps that were flagged, green tint for steps removed).
- Flags resolved / introduced chips.

### 7.3 Frontend engineering requirements

- `api.ts`: typed fetch helpers with error handling (throw `Error` with server `detail`), base URL `""` (same origin; Vite proxy in dev).
- `types.ts`: TypeScript types mirroring the server models exactly.
- Every page has loading, empty and error states. No unhandled promise rejections. No `any` in public component props.
- `npm run build` must succeed with zero TypeScript errors (`strict: true`).
- Use `useEffect` polling only where specified, always cleaned up on unmount.

---

## 8. Demo content (critical for the hackathon)

### 8.1 `examples/fake_llm.py`

A deterministic fake LLM client with a method `complete(messages, system=None, scripted=None) -> {text, tokens_in, tokens_out}` that returns scripted responses in order, and estimates token counts from character length (≈ chars/4), with small `time.sleep` delays (50–300 ms) to make timings visible. Model name `claude-sonnet-fake`, priced using a realistic Sonnet-class price so costs look real. Calls are recorded via `blackbox.record_llm_call`.

### 8.2 `examples/flaky_agent.py` — the BAD agent (the demo "before")

Task: *"Find the latest quarterly revenue for Acme Corp and summarize the trend with a source."*
Behavior (fully deterministic, offline):
1. Plans, then calls `web_search("Acme Corp quarterly revenue")`. The tool is rigged to return `{"error": "429 Too Many Requests: rate limit exceeded"}` every time for the first N calls.
2. The agent **ignores** the error, rephrases the query slightly, and tries again; repeats ~14 times with the LLM context growing each turn (so token cost visibly climbs and `loop`, `retry_storm`, `ignored_error`, `context_bloat` all trigger).
3. Finally it gives up searching and **fabricates** an answer: specific revenue figures ("$4.82 billion, up 12.7% YoY") and a made-up URL, none of which appear in any tool output (triggers `ungrounded_output`). The trace ends with status `success`.
Total simulated cost should land around **$1.50–$2.50** so the numbers look dramatic, with wasted cost ≥ 85% of total. Decorated with `@blackbox.trace(name="research_agent", tags=["baseline"])`.

### 8.3 `examples/fixed_agent.py` — the GOOD agent (the demo "after")

Same task, same tool, same rigged 429s, but with: exponential backoff (simulated with short sleeps), a max-retries budget of 2, a fallback to a second tool `news_lookup` that succeeds and returns a real result containing the figures, and a final answer **grounded only in tool output** with a cited source from that output. Cost lands around **$0.10–$0.20**, ~7 steps, no critical flags. Tagged `["fixed"]`, named `research_agent` so the compare view lines up.

### 8.4 `examples/real_claude_agent.py`

A small real tool-using agent with the `anthropic` SDK wrapped with `blackbox.wrap_anthropic`, two simple tools (`calculator`, `get_time`), reading `ANTHROPIC_API_KEY`; exits with a clear message if the key or `anthropic` package is missing. Demonstrates real instrumentation in about 40 lines.

### 8.5 `examples/seed_demo.py`

Runs against `BLACKBOX_URL` (default `http://localhost:8000`): waits for `/api/health`, then generates **a curated dataset**: 1 flaky run + 1 fixed run (the star pair, with timestamps just now), plus ~12 additional varied runs spread over the previous 3 days (backdated by overriding start timestamps through a documented SDK parameter or by posting directly to `/api/ingest`): a mix of healthy cheap runs, a couple of slow-step runs, a cost-spike run, a step-explosion run, an error run, and a few flagged ones, so the dashboard charts and flag distribution look rich. Prints the URLs of the star pair and the compare link at the end. `make seed` runs it; `make seed-fresh` clears data first.

---

## 9. Makefile targets

```
make setup        # create .venv, pip install -e sdk -e server[dev], cd web && npm install
make server       # run uvicorn blackbox_server.main:app --reload on :8000
make web          # vite dev server on :5173 with proxy
make web-build    # npm run build -> web/dist (served by the server)
make seed         # python examples/seed_demo.py
make seed-fresh   # clear data then seed
make demo         # web-build, then start server, then seed (one command for the demo)
make test         # pytest server/tests
make mcp          # run MCP server over stdio
```

`make demo` should leave the user with the dashboard at `http://localhost:8000` already populated.

---

## 10. README.md (write it fully)

Include: what BlackBox is, a 60-second quickstart (`make setup`, `make demo`, open the URL), the exact **3-minute demo script** (flaky run fails confusingly → open trace → waterfall shows red loop → flags strip → play back → Diagnose → apply fix → fixed run → Compare shows the savings headline), SDK usage snippets (decorators, context manager, `wrap_anthropic`, `wrap_openai`), the full API table, how detectors work and their thresholds, MCP setup instructions, env var reference, architecture diagram in ASCII, and an honest "Limitations" section (heuristics can false-positive, cost is estimated, SQLite single-node, no auth by default).

---

## 11. Tests (pytest, in `server/tests`)

- `test_detectors.py`: builds synthetic span lists and asserts each detector fires (loop with 3+ identical calls, near-duplicate loop, ignored_error, retry_storm, cost_spike, step_explosion, slow_step, ungrounded_output with fabricated numbers, context_bloat, empty_output) **and does not fire** on a healthy trace.
- `test_ingest.py`: upsert behavior (span sent twice updates in place), aggregate recomputation, wasted cost de-duplication.
- `test_compare.py`: deltas, verdict logic, alignment.
- `test_diagnose_fallback.py`: with no API key, diagnosis returns the schema-valid heuristic result referencing real span seqs; a malformed Claude response (mock the client) falls back gracefully.
Use a temp SQLite file per test via a fixture.

---

## 12. Non-negotiable engineering rules

- Everything runs locally with **no external services required**: with no `ANTHROPIC_API_KEY`, the whole product (including diagnosis) must work via the heuristic path, clearly labeled in the UI.
- No secrets in code. `.env.example` documents all variables. `.gitignore` covers `.venv`, `node_modules`, `web/dist`, `*.db`, `.env`, `__pycache__`.
- Type hints throughout Python; `strict` TypeScript.
- Handle errors explicitly: the server returns proper HTTP status codes (404 for missing trace, 422 validation, 401 if API key configured and missing), and the UI surfaces messages.
- Payload safety: the server rejects ingest bodies > 10 MB; spans' input/output are truncated server-side to 50k chars each.
- Time handling: all timestamps are float unix seconds; the UI formats relative to the trace start (e.g. "+3.2s").
- Keep dependencies minimal and pinned with compatible-release ranges (`~=`).
- Code must be clean and commented only where the logic is non-obvious.

---

## 13. Definition of Done (verify all before finishing)

1. `make setup && make demo` completes without errors and `http://localhost:8000` shows a populated dashboard with a non-zero "Wasted spend" figure.
2. The flaky run trace page shows: ≥ 14 tool spans, `loop`, `retry_storm`, `ignored_error`, `context_bloat` and `ungrounded_output` flags, total cost ≈ $1.50–$2.50, wasted ≥ 85% of cost.
3. Playback (play/pause/step/scrubber/keyboard) works and the waterfall playhead follows it.
4. "Diagnose" returns a valid diagnosis in both modes (verify heuristic mode offline; Claude mode is used automatically when `ANTHROPIC_API_KEY` is set).
5. Compare (flaky vs fixed) shows a green "improved" banner with a headline of roughly 90%+ cost reduction and lists the resolved flags.
6. `make test` passes.
7. `cd web && npm run build` passes with zero TypeScript errors.
8. The MCP server starts over stdio and its five tools return sensible results against the seeded DB (run a quick self-test script or a pytest that calls the tool functions directly).
9. The README quickstart is accurate for what you built.

Build it all now. When finished, print a short summary: how to start it, the demo URLs, and any assumptions you made.
