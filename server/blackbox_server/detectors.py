"""Pure, deterministic heuristic detectors for BlackBox trace analysis."""

from __future__ import annotations

import difflib
import json
import re
import statistics
import uuid
from typing import Any

from .config import get_settings
from .models import Flag, SpanOut, TraceSummary

# Detector thresholds (constants at top for easy tuning and testing)
LOOP_EXACT_MIN_COUNT = 3
LOOP_NEAR_MIN_COUNT = 5
LOOP_NEAR_SIMILARITY = 0.85

RETRY_STORM_CONSECUTIVE_ERRORS = 3
RETRY_STORM_WINDOW_SEC = 5.0
RETRY_STORM_MIN_RETRIES = 2

COST_SPIKE_MULTIPLIER = 5.0
COST_SPIKE_MIN_SPAN_USD = 0.01

STEP_EXPLOSION_WARN = 40
STEP_EXPLOSION_CRIT = 80

SLOW_STEP_MIN_MS = 10_000
SLOW_STEP_MULTIPLIER = 3.0

CONTEXT_BLOAT_MIN_LLM_SPANS = 5
CONTEXT_BLOAT_GROWTH = 3.0

EMPTY_OUTPUT_MIN_CHARS = 3

_ERROR_KEYWORDS = ("error", "failed", "failure", "429", "rate limit", "timeout", "timed out", "exception")
_APOLOGY_PHRASES = (
    "i apologize",
    "i couldn't",
    "i could not",
    "unable to",
    "as an ai",
    "i cannot",
    "sorry,",
    "unfortunately, i",
)
_NUMBER_RE = re.compile(
    r"(?:[$€£¥]\s*\d[\d,]*(?:\.\d+)?(?:\s*(?:billion|million|thousand|[bmk]))?|\d[\d,]*\.\d+%?|\d[\d,]*%|\b\d{3,}\b)",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://[^\s<>'\"\)\]]+", re.IGNORECASE)
_ENTITY_RE = re.compile(r"\b(?:[A-Z][a-zA-Z0-9]+(?:\s+[A-Z][a-zA-Z0-9]+){1,3})\b")


def _flag_id() -> str:
    return uuid.uuid4().hex[:12]


def _normalize_value(val: Any) -> Any:
    if isinstance(val, str):
        return val.strip().lower()
    if isinstance(val, dict):
        return {str(k).strip().lower(): _normalize_value(v) for k, v in sorted(val.items(), key=lambda x: str(x[0]))}
    if isinstance(val, list):
        return [_normalize_value(v) for v in val]
    return val


def _normalize_input(val: Any) -> str:
    try:
        return json.dumps(_normalize_value(val), sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        return str(val).strip().lower()


def _serialize_lower(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.lower()
    try:
        return json.dumps(val, sort_keys=True, ensure_ascii=False, default=str).lower()
    except Exception:
        return str(val).lower()


def _step_label(span: SpanOut) -> str:
    return f"step #{span.seq + 1}"


def detect_loop(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Detect exact repeated tool/LLM calls (>=3) and near-duplicate consecutive tool loops (>=5)."""
    flags: list[Flag] = []
    ordered = sorted(spans, key=lambda s: (s.seq, s.started_at))
    exact_covered_ids: set[str] = set()

    # 1. Exact loops on tool and llm spans
    groups: dict[tuple[str, str, str], list[SpanOut]] = {}
    for sp in ordered:
        if sp.kind not in ("tool", "llm"):
            continue
        norm = _normalize_input(sp.input)
        groups.setdefault((sp.kind, sp.name, norm), []).append(sp)

    for (kind, name, _norm), group in groups.items():
        if len(group) < LOOP_EXACT_MIN_COUNT:
            continue
        first_sp = group[0]
        last_sp = group[-1]
        repeated = group[1:]

        wasted_spans: list[SpanOut] = list(repeated)
        if kind == "tool":
            for sp in ordered:
                if sp.kind == "llm" and first_sp.seq < sp.seq < last_sp.seq:
                    wasted_spans.append(sp)

        dedup_wasted: dict[str, SpanOut] = {s.id: s for s in wasted_spans}
        wasted_ordered = sorted(dedup_wasted.values(), key=lambda s: s.seq)
        wasted_cost = round(sum(s.cost_usd for s in wasted_ordered), 8)
        wasted_tokens = sum(s.tokens_in + s.tokens_out for s in wasted_ordered)

        for s in group:
            exact_covered_ids.add(s.id)

        flags.append(
            Flag(
                id=_flag_id(),
                type="loop",
                severity="critical",
                title=f"Loop: `{name}` called {len(group)}× with the same input",
                description=(
                    f"{kind.upper()} `{name}` was called {len(group)} times with identical input "
                    f"(starting at {_step_label(first_sp)} through {_step_label(last_sp)}), "
                    f"wasting ${wasted_cost:.4f} and {wasted_tokens:,} tokens."
                ),
                span_ids=[s.id for s in wasted_ordered],
                wasted_cost_usd=wasted_cost,
                wasted_tokens=wasted_tokens,
            )
        )

    # 2. Near-duplicate consecutive tool loops (>=5 consecutive calls to same tool with >=0.85 similarity)
    tool_spans = [s for s in ordered if s.kind == "tool"]
    i = 0
    while i < len(tool_spans):
        run: list[SpanOut] = [tool_spans[i]]
        j = i + 1
        while j < len(tool_spans) and tool_spans[j].name == tool_spans[i].name:
            prev_norm = _normalize_input(run[-1].input)
            curr_norm = _normalize_input(tool_spans[j].input)
            base_norm = _normalize_input(run[0].input)
            sim_prev = difflib.SequenceMatcher(None, prev_norm, curr_norm).ratio()
            sim_base = difflib.SequenceMatcher(None, base_norm, curr_norm).ratio()
            if max(sim_prev, sim_base) >= LOOP_NEAR_SIMILARITY:
                run.append(tool_spans[j])
                j += 1
            else:
                break

        if len(run) >= LOOP_NEAR_MIN_COUNT and not all(s.id in exact_covered_ids for s in run):
            first_sp = run[0]
            last_sp = run[-1]
            wasted_spans = list(run[1:])
            for sp in ordered:
                if sp.kind == "llm" and first_sp.seq < sp.seq < last_sp.seq:
                    wasted_spans.append(sp)
            dedup_wasted = {s.id: s for s in wasted_spans}
            wasted_ordered = sorted(dedup_wasted.values(), key=lambda s: s.seq)
            wasted_cost = round(sum(s.cost_usd for s in wasted_ordered), 8)
            wasted_tokens = sum(s.tokens_in + s.tokens_out for s in wasted_ordered)

            flags.append(
                Flag(
                    id=_flag_id(),
                    type="loop",
                    severity="critical",
                    title=f"Loop: `{first_sp.name}` called {len(run)}× with near-identical inputs",
                    description=(
                        f"Tool `{first_sp.name}` was called {len(run)} consecutive times with "
                        f"≥{int(LOOP_NEAR_SIMILARITY * 100)}% similar inputs "
                        f"({_step_label(first_sp)}–{_step_label(last_sp)}), "
                        f"wasting ${wasted_cost:.4f} and {wasted_tokens:,} tokens."
                    ),
                    span_ids=[s.id for s in wasted_ordered],
                    wasted_cost_usd=wasted_cost,
                    wasted_tokens=wasted_tokens,
                )
            )
            i = j
        else:
            i += 1

    return flags


def detect_ignored_error(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Detect error spans whose failure is ignored by subsequent LLM/tool steps or final output."""
    ordered = sorted(spans, key=lambda s: (s.seq, s.started_at))
    flags: list[Flag] = []
    final_text = _serialize_lower(trace.output)

    # Track whether a tool succeeded after a given seq
    last_tool_ok_seq: dict[str, int] = {}
    for sp in ordered:
        if sp.kind == "tool" and sp.status == "ok":
            last_tool_ok_seq[sp.name] = sp.seq

    ignored_spans: list[SpanOut] = []
    wasted_followups: dict[str, SpanOut] = {}
    unresolved_success_end = False

    for idx, sp in enumerate(ordered):
        if sp.status != "error":
            continue
        err_text = (sp.error or _serialize_lower(sp.output) or "").strip()
        err_snippet = err_text[:40].lower().strip()

        def mentions_error(text: str) -> bool:
            if not text:
                return False
            if err_snippet and len(err_snippet) >= 5 and err_snippet in text:
                return True
            return any(kw in text for kw in _ERROR_KEYWORDS)

        next_llm = next((s for s in ordered[idx + 1 :] if s.kind == "llm"), None)
        next_tool = next((s for s in ordered[idx + 1 :] if s.kind == "tool"), None)

        llm_ignored = next_llm is not None and not mentions_error(_serialize_lower(next_llm.input))
        identical_retry = (
            sp.kind == "tool"
            and next_tool is not None
            and next_tool.name == sp.name
            and _normalize_input(next_tool.input) == _normalize_input(sp.input)
        )
        output_ignored = (
            trace.status == "success"
            and bool(final_text.strip())
            and not mentions_error(final_text)
            and not any(p in final_text for p in _APOLOGY_PHRASES)
        )

        if llm_ignored or identical_retry or output_ignored:
            ignored_spans.append(sp)
            if sp.kind == "tool" and trace.status == "success":
                later_ok = last_tool_ok_seq.get(sp.name, -1) > sp.seq
                if not later_ok:
                    unresolved_success_end = True
            if llm_ignored and next_llm is not None:
                wasted_followups[next_llm.id] = next_llm
            if identical_retry and next_tool is not None:
                wasted_followups[next_tool.id] = next_tool

    if ignored_spans:
        severity = "critical" if unresolved_success_end else "warning"
        wasted_list = list(wasted_followups.values())
        wasted_cost = round(sum(s.cost_usd for s in wasted_list), 8)
        wasted_tokens = sum(s.tokens_in + s.tokens_out for s in wasted_list)
        first_sp = ignored_spans[0]
        span_ids = list(dict.fromkeys([s.id for s in wasted_list] + [s.id for s in ignored_spans]))
        flags.append(
            Flag(
                id=_flag_id(),
                type="ignored_error",
                severity=severity,
                title=f"Ignored error: {len(ignored_spans)} error(s) in `{first_sp.name}` bypassed",
                description=(
                    f"{len(ignored_spans)} error span(s) (starting at {_step_label(first_sp)}: "
                    f"{(first_sp.error or 'tool error')[:80]}) were not acknowledged by subsequent steps"
                    + (" and the trace still reported success." if unresolved_success_end else ".")
                ),
                span_ids=span_ids,
                wasted_cost_usd=wasted_cost,
                wasted_tokens=wasted_tokens,
            )
        )

    return flags


def detect_retry_storm(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Detect >=3 consecutive error spans of the same tool or >=2 identical retries within 5s."""
    ordered = sorted(spans, key=lambda s: (s.seq, s.started_at))
    tool_spans = [s for s in ordered if s.kind == "tool"]
    flags: list[Flag] = []
    flagged_ids: set[str] = set()

    # 1. >=3 consecutive error spans of the same tool
    i = 0
    while i < len(tool_spans):
        if tool_spans[i].status != "error":
            i += 1
            continue
        run = [tool_spans[i]]
        j = i + 1
        while (
            j < len(tool_spans)
            and tool_spans[j].name == tool_spans[i].name
            and tool_spans[j].status == "error"
        ):
            run.append(tool_spans[j])
            j += 1

        if len(run) >= RETRY_STORM_CONSECUTIVE_ERRORS:
            # All but the last attempt are counted as wasted
            wasted = run[:-1]
            wasted_cost = round(sum(s.cost_usd for s in wasted), 8)
            wasted_tokens = sum(s.tokens_in + s.tokens_out for s in wasted)
            for s in run:
                flagged_ids.add(s.id)
            flags.append(
                Flag(
                    id=_flag_id(),
                    type="retry_storm",
                    severity="critical" if len(run) >= 5 else "warning",
                    title=f"Retry storm: `{run[0].name}` failed {len(run)}× consecutively",
                    description=(
                        f"Tool `{run[0].name}` produced {len(run)} consecutive errors from "
                        f"{_step_label(run[0])} to {_step_label(run[-1])} without backoff or circuit breaking, "
                        f"wasting ${wasted_cost:.4f}."
                    ),
                    span_ids=[s.id for s in wasted],
                    wasted_cost_usd=wasted_cost,
                    wasted_tokens=wasted_tokens,
                )
            )
            i = j
        else:
            i += 1

    # 2. Error span followed immediately by >=2 identical retries within a 5s window
    for idx, sp in enumerate(tool_spans):
        if sp.status != "error" or sp.id in flagged_ids:
            continue
        norm_in = _normalize_input(sp.input)
        burst: list[SpanOut] = [sp]
        for nxt in tool_spans[idx + 1 :]:
            if (
                nxt.name == sp.name
                and _normalize_input(nxt.input) == norm_in
                and (nxt.started_at - sp.started_at) <= RETRY_STORM_WINDOW_SEC
            ):
                burst.append(nxt)
            else:
                break
        if len(burst) >= RETRY_STORM_MIN_RETRIES + 1:
            wasted = burst[:-1]
            wasted_cost = round(sum(s.cost_usd for s in wasted), 8)
            wasted_tokens = sum(s.tokens_in + s.tokens_out for s in wasted)
            for s in burst:
                flagged_ids.add(s.id)
            flags.append(
                Flag(
                    id=_flag_id(),
                    type="retry_storm",
                    severity="warning",
                    title=f"Retry storm: `{sp.name}` retried {len(burst) - 1}× in {RETRY_STORM_WINDOW_SEC:.0f}s",
                    description=(
                        f"Error at {_step_label(sp)} triggered {len(burst) - 1} identical retries of `{sp.name}` "
                        f"within {burst[-1].started_at - sp.started_at:.2f}s, wasting ${wasted_cost:.4f}."
                    ),
                    span_ids=[s.id for s in wasted],
                    wasted_cost_usd=wasted_cost,
                    wasted_tokens=wasted_tokens,
                )
            )

    return flags


def detect_cost_spike(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Detect individual LLM spans >=5x median cost (and >=$0.01) or trace total >= COST_ALERT_USD."""
    settings = get_settings()
    flags: list[Flag] = []

    llm_spans = [s for s in spans if s.kind == "llm" and s.cost_usd > 0]
    if len(llm_spans) >= 2:
        med = statistics.median(s.cost_usd for s in llm_spans)
        if med > 0:
            spiky = [
                s
                for s in llm_spans
                if s.cost_usd >= COST_SPIKE_MULTIPLIER * med and s.cost_usd >= COST_SPIKE_MIN_SPAN_USD
            ]
            if spiky:
                top = max(spiky, key=lambda s: s.cost_usd)
                flags.append(
                    Flag(
                        id=_flag_id(),
                        type="cost_spike",
                        severity="warning",
                        title=f"Cost spike: {_step_label(top)} cost ${top.cost_usd:.4f}",
                        description=(
                            f"{len(spiky)} LLM step(s) cost ≥{COST_SPIKE_MULTIPLIER:.0f}× the median "
                            f"step cost (${med:.4f}); peak was ${top.cost_usd:.4f} at {_step_label(top)}."
                        ),
                        span_ids=[s.id for s in spiky],
                    )
                )

    total_cost = sum(s.cost_usd for s in spans) if spans else trace.total_cost_usd
    if total_cost >= settings.cost_alert_usd:
        flags.append(
            Flag(
                id=_flag_id(),
                type="cost_spike",
                severity="warning",
                title=f"High run cost: ${total_cost:.2f} exceeds ${settings.cost_alert_usd:.2f} alert",
                description=(
                    f"Total run cost (${total_cost:.4f}) exceeded the configured alert threshold "
                    f"of ${settings.cost_alert_usd:.2f}."
                ),
                span_ids=[s.id for s in sorted(llm_spans, key=lambda x: x.cost_usd, reverse=True)[:3]],
            )
        )

    # One cost_spike flag per run: merge the per-step and total-cost conditions if both fire.
    if len(flags) > 1:
        first, rest = flags[0], flags[1:]
        merged_ids = list(dict.fromkeys(first.span_ids + [i for f in rest for i in f.span_ids]))
        first = first.model_copy(
            update={
                "title": f"{first.title} · {rest[0].title}",
                "description": " ".join([first.description] + [f.description for f in rest]),
                "span_ids": merged_ids,
            }
        )
        flags = [first]

    return flags


def detect_step_explosion(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Detect excessive step counts (>=40 warning, >=80 critical)."""
    count = len(spans) if spans else trace.span_count
    if count >= STEP_EXPLOSION_CRIT:
        return [
            Flag(
                id=_flag_id(),
                type="step_explosion",
                severity="critical",
                title=f"Step explosion: {count} steps recorded",
                description=(
                    f"Run executed {count} steps (threshold ≥{STEP_EXPLOSION_CRIT}), "
                    f"indicating runaway execution or missing step budget."
                ),
                span_ids=[s.id for s in spans[-5:]],
            )
        ]
    if count >= STEP_EXPLOSION_WARN:
        return [
            Flag(
                id=_flag_id(),
                type="step_explosion",
                severity="warning",
                title=f"High step count: {count} steps recorded",
                description=(
                    f"Run executed {count} steps (warning threshold ≥{STEP_EXPLOSION_WARN})."
                ),
                span_ids=[s.id for s in spans[-5:]],
            )
        ]
    return []


def detect_slow_step(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Detect steps >= 10,000ms and >= 3x median span duration."""
    if not spans:
        return []
    durations = [s.duration_ms for s in spans if s.duration_ms > 0]
    if not durations:
        return []
    med = statistics.median(durations)
    slow = [
        s
        for s in spans
        if s.duration_ms >= SLOW_STEP_MIN_MS and (med == 0 or s.duration_ms >= SLOW_STEP_MULTIPLIER * med)
    ]
    if not slow:
        return []
    slowest = max(slow, key=lambda s: s.duration_ms)
    severity = "warning" if slowest.duration_ms >= 30_000 or (med > 0 and slowest.duration_ms >= 5 * med) else "info"
    return [
        Flag(
            id=_flag_id(),
            type="slow_step",
            severity=severity,
            title=f"Slow step: `{slowest.name}` took {slowest.duration_ms / 1000:.1f}s",
            description=(
                f"{len(slow)} step(s) took ≥{SLOW_STEP_MIN_MS / 1000:.0f}s and ≥{SLOW_STEP_MULTIPLIER:.0f}× "
                f"the median ({med / 1000:.2f}s); slowest was `{slowest.name}` at {_step_label(slowest)} "
                f"({slowest.duration_ms / 1000:.2f}s)."
            ),
            span_ids=[s.id for s in slow],
        )
    ]


def _extract_grounding_items(text: str) -> tuple[list[str], list[str], list[str]]:
    numbers = [m.group(0).strip() for m in _NUMBER_RE.finditer(text)]
    urls = [m.group(0).strip().rstrip(".,;)") for m in _URL_RE.finditer(text)]
    entities = [m.group(0).strip() for m in _ENTITY_RE.finditer(text)]
    return numbers, urls, entities


def _item_in_corpus(item: str, corpus: str) -> bool:
    low = item.lower().strip()
    if low in corpus:
        return True
    # Also check normalized digits without commas/currency spacing (e.g. "$4.82 billion" vs "4.82")
    num_match = re.search(r"\d[\d,]*(?:\.\d+)?", low)
    if num_match and not low.startswith("http"):
        core = num_match.group(0).replace(",", "")
        if len(core) >= 2 and core in corpus.replace(",", ""):
            return True
    return False


def detect_ungrounded_output(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Heuristic hallucination check comparing numbers and URLs in final output against tool outputs."""
    tool_spans = [s for s in spans if s.kind == "tool"]
    if not tool_spans or trace.output is None:
        return []

    output_text = trace.output if isinstance(trace.output, str) else json.dumps(trace.output, ensure_ascii=False, default=str)
    if not output_text.strip():
        return []

    numbers, urls, _entities = _extract_grounding_items(output_text)
    successful_tools = [s for s in tool_spans if s.status == "ok" and s.output is not None]

    # Critical: all tool calls errored yet output presents specific numbers/facts
    if len(successful_tools) == 0:
        if len(numbers) >= 2 or len(urls) >= 1:
            samples = (numbers + urls)[:5]
            return [
                Flag(
                    id=_flag_id(),
                    type="ungrounded_output",
                    severity="critical",
                    title="Ungrounded output: specific facts despite 0 successful tools",
                    description=(
                        f"All {len(tool_spans)} tool call(s) failed, yet the final output asserts "
                        f"{len(numbers)} figure(s) and {len(urls)} URL(s) ({', '.join(samples)})."
                    ),
                    span_ids=[s.id for s in tool_spans[-3:]],
                )
            ]
        return []

    corpus_parts = [_serialize_lower(trace.input)]
    for sp in successful_tools:
        corpus_parts.append(_serialize_lower(sp.output))
    corpus = " ".join(corpus_parts)

    unsupported_nums = [n for n in numbers if not _item_in_corpus(n, corpus)]
    unsupported_urls = [u for u in urls if not _item_in_corpus(u, corpus)]

    # Deduplicate preserving order
    unsupported = list(dict.fromkeys(unsupported_urls + unsupported_nums))
    if len(unsupported_urls) >= 1 or len(unsupported) >= 2:
        listed = ", ".join(unsupported[:5])
        llm_spans = [s for s in spans if s.kind == "llm"]
        return [
            Flag(
                id=_flag_id(),
                type="ungrounded_output",
                severity="warning",
                title=f"Possible hallucination: {len(unsupported)} ungrounded claim(s)",
                description=(
                    f"Final output contains {len(unsupported)} number(s)/URL(s) not found in any tool output: "
                    f"{listed}."
                ),
                span_ids=[llm_spans[-1].id] if llm_spans else [],
            )
        ]

    return []


def detect_context_bloat(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Flag info if LLM tokens_in grows >= 3x between first and last LLM span with >= 5 LLM spans."""
    llm_spans = sorted([s for s in spans if s.kind == "llm" and s.tokens_in > 0], key=lambda s: (s.seq, s.started_at))
    if len(llm_spans) < CONTEXT_BLOAT_MIN_LLM_SPANS:
        return []
    first_in = llm_spans[0].tokens_in
    last_in = llm_spans[-1].tokens_in
    if first_in > 0 and last_in >= CONTEXT_BLOAT_GROWTH * first_in:
        ratio = last_in / first_in
        return [
            Flag(
                id=_flag_id(),
                type="context_bloat",
                severity="info",
                title=f"Context bloat: prompt tokens grew {ratio:.1f}× ({first_in:,} → {last_in:,})",
                description=(
                    f"Across {len(llm_spans)} LLM calls, input context grew from {first_in:,} tokens "
                    f"at {_step_label(llm_spans[0])} to {last_in:,} tokens at {_step_label(llm_spans[-1])} "
                    f"({ratio:.1f}× growth)."
                ),
                span_ids=[llm_spans[0].id, llm_spans[-1].id],
            )
        ]
    return []


def detect_empty_output(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Flag warning if completed trace has empty/<3 char output or any ok LLM span has empty output."""
    empty_llm_spans: list[SpanOut] = []
    for sp in spans:
        if sp.kind == "llm" and sp.status == "ok":
            out_str = "" if sp.output is None else (sp.output if isinstance(sp.output, str) else json.dumps(sp.output))
            if len(out_str.strip()) == 0 or out_str.strip() in ("[]", "{}"):
                empty_llm_spans.append(sp)

    trace_empty = False
    if trace.status == "success":
        if trace.output is None:
            trace_empty = True
        else:
            out_s = trace.output if isinstance(trace.output, str) else json.dumps(trace.output)
            if len(out_s.strip()) < EMPTY_OUTPUT_MIN_CHARS:
                trace_empty = True

    if trace_empty or empty_llm_spans:
        reason = "Trace completed with empty/short final output" if trace_empty else f"{len(empty_llm_spans)} LLM span(s) returned empty output"
        return [
            Flag(
                id=_flag_id(),
                type="empty_output",
                severity="warning",
                title="Empty output detected",
                description=f"{reason} (minimum expected length ≥{EMPTY_OUTPUT_MIN_CHARS} chars).",
                span_ids=[s.id for s in empty_llm_spans],
            )
        ]
    return []


def detect_error_in_output(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Flag info if final output contains refusal/apology phrasing and a tool error occurred."""
    tool_errors = [s for s in spans if s.kind == "tool" and s.status == "error"]
    if not tool_errors or trace.output is None:
        return []
    final_low = _serialize_lower(trace.output)
    matched = [p for p in _APOLOGY_PHRASES if p in final_low]
    if matched:
        return [
            Flag(
                id=_flag_id(),
                type="error_in_output",
                severity="info",
                title="Apology/refusal in output after tool error",
                description=(
                    f"Final output contains \"{matched[0]}\" following {len(tool_errors)} tool error(s) "
                    f"(first at {_step_label(tool_errors[0])})."
                ),
                span_ids=[s.id for s in tool_errors[:3]],
            )
        ]
    return []


def run_all_detectors(trace: TraceSummary, spans: list[SpanOut]) -> list[Flag]:
    """Run all deterministic detectors and return flags sorted by severity."""
    ordered = sorted(spans, key=lambda s: (s.seq, s.started_at))
    all_flags: list[Flag] = []
    all_flags.extend(detect_loop(trace, ordered))
    all_flags.extend(detect_ignored_error(trace, ordered))
    all_flags.extend(detect_retry_storm(trace, ordered))
    all_flags.extend(detect_cost_spike(trace, ordered))
    all_flags.extend(detect_step_explosion(trace, ordered))
    all_flags.extend(detect_slow_step(trace, ordered))
    all_flags.extend(detect_ungrounded_output(trace, ordered))
    all_flags.extend(detect_context_bloat(trace, ordered))
    all_flags.extend(detect_empty_output(trace, ordered))
    all_flags.extend(detect_error_in_output(trace, ordered))

    rank = {"critical": 0, "warning": 1, "info": 2}
    all_flags.sort(key=lambda f: (rank.get(f.severity, 3), -f.wasted_cost_usd))
    return all_flags
