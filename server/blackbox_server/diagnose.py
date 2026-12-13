"""Claude-powered root-cause diagnosis with deterministic offline heuristic fallback."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from .config import get_settings
from .db import save_trace_diagnosis
from .models import Diagnosis, DiagnosisFix, DiagnosisIssue, DiagnosisRootCause, Flag, SpanOut, TraceDetail

_MAX_PROMPT_CHARS = 60_000

_SYSTEM_PROMPT = """You are an expert AI agent reliability debugger analyzing a BlackBox execution trace.
Respond with ONLY a single valid JSON object (no markdown fences, no commentary outside JSON) matching this exact schema:
{
  "summary": "2-3 sentence plain-English explanation of what went wrong",
  "root_cause": {"span_seq": 0, "span_id": "string or null", "title": "short title", "explanation": "clear explanation"},
  "issues": [{"title": "string", "severity": "critical|warning|info", "span_seqs": [0, 1], "explanation": "string"}],
  "fixes": [{"title": "string", "target": "prompt|tool|code|config", "description": "string", "suggested_change": "concrete code/prompt snippet", "expected_impact": "string"}],
  "estimated_savings_usd_per_run": 0.0,
  "confidence": "high|medium|low"
}"""


def _short(val: Any, limit: int = 600) -> str:
    if val is None:
        return ""
    s = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False, default=str)
    if len(s) > limit:
        return f"{s[:limit]}…[+{len(s) - limit}]"
    return s


def _build_trace_prompt(trace: TraceDetail) -> str:
    ordered = sorted(trace.spans, key=lambda s: (s.seq, s.started_at))
    header = (
        f"Trace: {trace.name} (id={trace.id}, status={trace.status}, "
        f"cost=${trace.total_cost_usd:.4f}, wasted=${trace.wasted_cost_usd:.4f}, "
        f"steps={len(ordered)}, duration={trace.duration_ms}ms)\n"
        f"Task Input: {_short(trace.input, 1200)}\n"
        f"Final Output: {_short(trace.output, 1200)}\n"
        f"Detected Flags ({len(trace.flags)}):\n"
        + "\n".join(
            f"- [{f.severity.upper()}] {f.type}: {f.title} | {f.description} (wasted=${f.wasted_cost_usd:.4f})"
            for f in trace.flags
        )
    )

    step_lines = [
        (
            f"#{s.seq} {s.kind} {s.name} | {s.status} | {s.duration_ms}ms | "
            f"tok={s.tokens_in}/{s.tokens_out} | ${s.cost_usd:.4f} | "
            f"in={_short(s.input, 600)} | out={_short(s.output, 600)} | err={s.error or ''}"
        )
        for s in ordered
    ]

    full = f"{header}\n\nSteps:\n" + "\n".join(step_lines)
    if len(full) <= _MAX_PROMPT_CHARS:
        return full

    # Truncate middle steps to stay within ~60k character budget
    head_keep = min(15, len(step_lines) // 3)
    tail_keep = min(15, len(step_lines) // 3)
    omitted = max(0, len(step_lines) - head_keep - tail_keep)
    trimmed = step_lines[:head_keep] + [f"[... {omitted} middle steps omitted for length ...]"] + step_lines[-tail_keep:]
    candidate = f"{header}\n\nSteps:\n" + "\n".join(trimmed)
    return candidate[:_MAX_PROMPT_CHARS]


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in model output")
    return json.loads(cleaned[start : end + 1])


def _normalize_claude_payload(data: dict[str, Any], trace: TraceDetail, model: str) -> Diagnosis:
    span_by_seq = {s.seq: s for s in trace.spans}
    rc_raw = data.get("root_cause") if isinstance(data.get("root_cause"), dict) else {}
    rc_seq = int(rc_raw.get("span_seq", 0) or 0)
    rc_span = span_by_seq.get(rc_seq)

    root_cause = DiagnosisRootCause(
        span_seq=rc_seq,
        span_id=rc_raw.get("span_id") or (rc_span.id if rc_span else None),
        title=str(rc_raw.get("title") or "Root cause"),
        explanation=str(rc_raw.get("explanation") or ""),
    )

    issues: list[DiagnosisIssue] = []
    for item in data.get("issues") or []:
        if not isinstance(item, dict):
            continue
        sev = item.get("severity", "warning")
        if sev not in ("critical", "warning", "info"):
            sev = "warning"
        seqs = [int(x) for x in (item.get("span_seqs") or []) if isinstance(x, (int, float))]
        issues.append(
            DiagnosisIssue(
                title=str(item.get("title") or "Issue"),
                severity=sev,
                span_seqs=seqs,
                explanation=str(item.get("explanation") or ""),
            )
        )

    fixes: list[DiagnosisFix] = []
    for item in data.get("fixes") or []:
        if not isinstance(item, dict):
            continue
        target = item.get("target", "code")
        if target not in ("prompt", "tool", "code", "config"):
            target = "code"
        fixes.append(
            DiagnosisFix(
                title=str(item.get("title") or "Fix"),
                target=target,
                description=str(item.get("description") or ""),
                suggested_change=str(item.get("suggested_change") or ""),
                expected_impact=str(item.get("expected_impact") or ""),
            )
        )

    confidence = data.get("confidence", "high")
    if confidence not in ("high", "medium", "low"):
        confidence = "medium"

    est_savings = data.get("estimated_savings_usd_per_run", trace.wasted_cost_usd)
    try:
        est_savings_f = round(max(0.0, float(est_savings)), 4)
    except (TypeError, ValueError):
        est_savings_f = round(trace.wasted_cost_usd, 4)

    return Diagnosis(
        source="claude",
        model=model,
        generated_at=time.time(),
        summary=str(data.get("summary") or "Diagnosis generated by Claude."),
        root_cause=root_cause,
        issues=issues,
        fixes=fixes,
        estimated_savings_usd_per_run=est_savings_f,
        confidence=confidence,
        note=None,
    )


def _fixes_for_flag(flag: Flag, trace: TraceDetail, spans_by_id: dict[str, SpanOut]) -> list[DiagnosisFix]:
    involved = [spans_by_id[sid] for sid in flag.span_ids if sid in spans_by_id]
    tool_names = [s.name for s in involved if s.kind == "tool"]
    tool_name = tool_names[0] if tool_names else "web_search"
    waste = flag.wasted_cost_usd if flag.wasted_cost_usd > 0 else trace.wasted_cost_usd

    if flag.type == "loop":
        return [
            DiagnosisFix(
                title=f"Deduplicate and bound `{tool_name}` retries",
                target="code",
                description=(
                    f"Add a max-retries guard (e.g. 2 attempts) and track seen queries for `{tool_name}` "
                    f"so identical or near-identical calls cannot repeat across turns."
                ),
                suggested_change=(
                    f"MAX_RETRIES = 2\n"
                    f"seen_queries: set[str] = set()\n"
                    f"if query in seen_queries or attempts >= MAX_RETRIES:\n"
                    f"    return fallback_tool(query)"
                ),
                expected_impact=f"Eliminates ~${waste:.2f} in repeated loop turns per run",
            ),
            DiagnosisFix(
                title="Forbid repeating failed tool calls in system prompt",
                target="prompt",
                description="Instruct the model not to repeat the same tool with rephrased identical queries.",
                suggested_change=(
                    "Never call the same tool more than twice when it returns an error. "
                    "Switch to an alternative fallback tool or report the error immediately."
                ),
                expected_impact="Prevents multi-turn reasoning loops",
            ),
        ]

    if flag.type == "ignored_error":
        return [
            DiagnosisFix(
                title="Surface tool errors explicitly and enforce fallback",
                target="prompt",
                description=(
                    f"Ensure `{tool_name}` errors are passed verbatim into the next LLM turn and "
                    "instruct the model to stop or switch tools instead of ignoring failures."
                ),
                suggested_change=(
                    "If a tool returns an error (such as 429 rate limit or timeout), "
                    "acknowledge the failure, switch to a backup source, and never fabricate missing data."
                ),
                expected_impact=f"Prevents silent failure propagation (saves ~${waste:.2f}/run)",
            )
        ]

    if flag.type == "retry_storm":
        return [
            DiagnosisFix(
                title=f"Add exponential backoff & circuit breaker around `{tool_name}`",
                target="tool",
                description="Avoid firing rapid consecutive retries against a rate-limited endpoint.",
                suggested_change=(
                    "for attempt in range(2):\n"
                    "    res = call_tool()\n"
                    "    if 'error' not in res: return res\n"
                    "    time.sleep(0.5 * (2 ** attempt))  # backoff before fallback"
                ),
                expected_impact=f"Eliminates ~${waste:.2f} in redundant retry attempts",
            )
        ]

    if flag.type == "ungrounded_output":
        return [
            DiagnosisFix(
                title="Require grounded citations from successful tool outputs",
                target="prompt",
                description="Require every metric and URL in the final response to appear in a successful tool output.",
                suggested_change=(
                    "Cite the exact source URL returned by tools for every figure. "
                    "If all data tools failed, state clearly that verified figures could not be retrieved."
                ),
                expected_impact="Eliminates fabricated figures and unverified URLs",
            )
        ]

    if flag.type in ("cost_spike", "context_bloat"):
        return [
            DiagnosisFix(
                title="Trim conversation history and tool payloads between turns",
                target="config",
                description="Summarize or window older tool results so input tokens do not compound across steps.",
                suggested_change=(
                    "MAX_HISTORY_TURNS = 4\n"
                    "messages = [messages[0]] + messages[-MAX_HISTORY_TURNS:]"
                ),
                expected_impact="Reduces per-turn prompt token growth by 50-80%",
            )
        ]

    if flag.type == "step_explosion":
        return [
            DiagnosisFix(
                title="Enforce a hard step budget on the agent loop",
                target="config",
                description=f"Cap the agent execution loop well below {trace.span_count} steps (e.g. max_steps=12).",
                suggested_change="MAX_AGENT_STEPS = 12\nfor step in range(MAX_AGENT_STEPS): ...",
                expected_impact="Caps worst-case run cost and latency",
            )
        ]

    if flag.type == "slow_step":
        return [
            DiagnosisFix(
                title="Add per-tool timeout and async concurrency",
                target="tool",
                description="Set explicit HTTP/tool timeouts so slow external calls fail fast.",
                suggested_change="httpx.get(url, timeout=5.0)",
                expected_impact="Cuts tail latency on slow tool calls",
            )
        ]

    return [
        DiagnosisFix(
            title="Validate non-empty structured output before returning",
            target="code",
            description="Check final output length and handle tool errors explicitly.",
            suggested_change="if not answer or len(answer.strip()) < 3: raise ValueError('Empty agent answer')",
            expected_impact="Prevents silent empty or malformed agent responses",
        )
    ]


def build_heuristic_diagnosis(trace: TraceDetail, note: str | None = None) -> Diagnosis:
    """Build a deterministic, offline root-cause diagnosis from detected flags."""
    ordered = sorted(trace.spans, key=lambda s: (s.seq, s.started_at))
    spans_by_id = {s.id: s for s in ordered}
    spans_by_seq = {s.seq: s for s in ordered}

    if not trace.flags:
        if trace.status == "error":
            err_span = next((s for s in ordered if s.status == "error"), ordered[0] if ordered else None)
            rc_seq = err_span.seq if err_span else 0
            return Diagnosis(
                source="heuristic",
                model="heuristic-v1",
                generated_at=time.time(),
                summary=(
                    f"Run `{trace.name}` failed with status `error` at step #{rc_seq + 1} "
                    f"({err_span.error if err_span and err_span.error else 'unhandled exception'})."
                ),
                root_cause=DiagnosisRootCause(
                    span_seq=rc_seq,
                    span_id=err_span.id if err_span else None,
                    title=f"Exception in `{err_span.name}`" if err_span else "Run error",
                    explanation=err_span.error or "An exception terminated the trace." if err_span else "Run errored.",
                ),
                issues=[
                    DiagnosisIssue(
                        title=f"Unhandled error in `{err_span.name}`" if err_span else "Unhandled error",
                        severity="critical",
                        span_seqs=[rc_seq] if err_span else [],
                        explanation=err_span.error or "Exception raised." if err_span else "",
                    )
                ],
                fixes=[
                    DiagnosisFix(
                        title="Wrap external calls with structured error handling",
                        target="code",
                        description="Catch expected tool exceptions and return actionable context.",
                        suggested_change="try:\n    return run_step()\nexcept Exception as exc:\n    return {'error': str(exc)}",
                        expected_impact="Prevents ungraceful run crashes",
                    )
                ],
                estimated_savings_usd_per_run=0.0,
                confidence="medium",
                note=note,
            )

        return Diagnosis(
            source="heuristic",
            model="heuristic-v1",
            generated_at=time.time(),
            summary=(
                f"Run `{trace.name}` completed cleanly in {trace.span_count} steps "
                f"for ${trace.total_cost_usd:.4f} with zero critical or warning flags."
            ),
            root_cause=DiagnosisRootCause(
                span_seq=0,
                span_id=ordered[0].id if ordered else None,
                title="Healthy execution",
                explanation="No failure patterns or wasteful loops were detected in this trace.",
            ),
            issues=[],
            fixes=[],
            estimated_savings_usd_per_run=0.0,
            confidence="high",
            note=note,
        )

    sev_rank = {"critical": 0, "warning": 1, "info": 2}
    sorted_flags = sorted(trace.flags, key=lambda f: (sev_rank.get(f.severity, 3), -f.wasted_cost_usd))
    primary = sorted_flags[0]

    # Pick first span associated with highest-severity flag (using real span seq)
    rc_span: SpanOut | None = None
    for sid in primary.span_ids:
        if sid in spans_by_id:
            cand = spans_by_id[sid]
            if rc_span is None or cand.seq < rc_span.seq:
                rc_span = cand
    if rc_span is None and ordered:
        rc_span = ordered[0]

    rc_seq = rc_span.seq if rc_span is not None else 0
    if rc_seq not in spans_by_seq and ordered:
        rc_seq = ordered[0].seq
        rc_span = ordered[0]

    issues: list[DiagnosisIssue] = []
    fixes: list[DiagnosisFix] = []
    seen_fix_titles: set[str] = set()

    for flag in sorted_flags:
        seqs = sorted({spans_by_id[sid].seq for sid in flag.span_ids if sid in spans_by_id})
        issues.append(
            DiagnosisIssue(
                title=flag.title,
                severity=flag.severity,
                span_seqs=seqs,
                explanation=flag.description,
            )
        )
        for fx in _fixes_for_flag(flag, trace, spans_by_id):
            if fx.title not in seen_fix_titles:
                seen_fix_titles.add(fx.title)
                fixes.append(fx)

    flag_types = ", ".join(dict.fromkeys(f.type for f in sorted_flags))
    summary = (
        f"Run `{trace.name}` triggered {len(sorted_flags)} flag(s) ({flag_types}), "
        f"wasting ${trace.wasted_cost_usd:.2f} of ${trace.total_cost_usd:.2f} total spend. "
        f"Primary root cause starts at step #{rc_seq + 1}: {primary.title}."
    )

    return Diagnosis(
        source="heuristic",
        model="heuristic-v1",
        generated_at=time.time(),
        summary=summary,
        root_cause=DiagnosisRootCause(
            span_seq=rc_seq,
            span_id=rc_span.id if rc_span else None,
            title=primary.title,
            explanation=primary.description,
        ),
        issues=issues,
        fixes=fixes[:5],
        estimated_savings_usd_per_run=round(trace.wasted_cost_usd, 4),
        confidence="high" if any(f.severity == "critical" for f in sorted_flags) else "medium",
        note=note,
    )


def diagnose_trace(trace: TraceDetail, force: bool = False, db_path: str | None = None) -> Diagnosis:
    """Return cached diagnosis or generate a new one via Claude (if key set) or heuristic fallback."""
    if trace.diagnosis is not None and not force:
        return trace.diagnosis

    settings = get_settings()
    if settings.anthropic_api_key:
        try:
            import anthropic  # lazy import

            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
            prompt = _build_trace_prompt(trace)
            resp = client.messages.create(
                model=settings.diagnosis_model,
                max_tokens=2000,
                system=_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": prompt}],
            )
            text_parts = [
                getattr(block, "text", "")
                for block in (getattr(resp, "content", None) or [])
                if getattr(block, "type", None) == "text"
            ]
            raw_text = "\n".join(text_parts).strip()

            try:
                parsed = _extract_json_object(raw_text)
            except Exception:
                # Retry once with explicit JSON repair instruction
                repair = client.messages.create(
                    model=settings.diagnosis_model,
                    max_tokens=2000,
                    system="Return ONLY valid JSON matching the requested diagnosis schema. No markdown.",
                    messages=[
                        {"role": "user", "content": prompt},
                        {"role": "assistant", "content": raw_text},
                        {"role": "user", "content": "Your previous reply was not valid JSON. Output ONLY the single JSON object."},
                    ],
                )
                repair_text = "\n".join(
                    getattr(block, "text", "")
                    for block in (getattr(repair, "content", None) or [])
                    if getattr(block, "type", None) == "text"
                ).strip()
                parsed = _extract_json_object(repair_text)

            diag = _normalize_claude_payload(parsed, trace, settings.diagnosis_model)
            save_trace_diagnosis(trace.id, diag, db_path=db_path)
            return diag
        except Exception as exc:
            diag = build_heuristic_diagnosis(trace, note=f"Claude fallback ({type(exc).__name__}: {exc})")
            save_trace_diagnosis(trace.id, diag, db_path=db_path)
            return diag

    diag = build_heuristic_diagnosis(trace)
    save_trace_diagnosis(trace.id, diag, db_path=db_path)
    return diag
