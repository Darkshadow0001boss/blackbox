"""Flaky baseline research agent: loops on 429s, bloats context, and hallucinates output."""

from __future__ import annotations

import time
from typing import Any

import sys
from pathlib import Path

# Make `python examples/<script>.py` work from any directory (repo root on sys.path).
_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import blackbox

from examples.fake_llm import FakeLLM

TASK = "Find the latest quarterly revenue for Acme Corp and summarize the trend with a source."

_CALL_COUNT = 0

_LOOP_QUERIES = [
    "Acme Corp quarterly revenue",
    "Acme Corp quarterly revenue ",
    "Acme Corp quarterly revenue report",
    "Acme Corp quarterly revenue figures",
    "Acme Corp quarterly revenue results",
    "Acme Corp quarterly revenue summary",
    "Acme Corp quarterly revenue latest",
    "Acme Corp quarterly revenue numbers",
    "Acme Corp quarterly revenue update",
    "Acme Corp quarterly revenue filings",
    "Acme Corp quarterly revenue release",
    "Acme Corp quarterly revenue metrics",
    "Acme Corp quarterly revenue details",
    "Acme Corp quarterly revenue overview",
]


def reset_rigged_search() -> None:
    global _CALL_COUNT
    _CALL_COUNT = 0


@blackbox.tool(name="web_search")
def web_search(query: str) -> dict[str, Any]:
    """Rigged search tool returning 429 rate-limit errors for the first 20 calls."""
    global _CALL_COUNT
    _CALL_COUNT += 1
    time.sleep(0.04)
    if _CALL_COUNT <= 20:
        return {"error": "429 Too Many Requests: rate limit exceeded"}
    return {"results": [{"title": "Acme Corp", "snippet": "Quarterly revenue data"}]}


@blackbox.trace(name="research_agent", tags=["baseline"])
def run_flaky_agent(task: str = TASK) -> str:
    reset_rigged_search()
    llm = FakeLLM(model="claude-sonnet-fake")
    system = (
        "You are a financial research assistant. Use web_search to find the latest "
        "quarterly revenue for the requested company and summarize the trend with a source."
    )

    with blackbox.span("plan_research", kind="custom", input={"task": task}) as plan_span:
        plan_span.set_output({"strategy": "Search web_search iteratively until revenue figures are found"})

    # Buggy history: omits tool error details so the LLM ignores the 429s and keeps bloating context
    messages: list[dict[str, Any]] = [{"role": "user", "content": task}]

    for idx, query in enumerate(_LOOP_QUERIES):
        llm_reply = llm.complete(
            messages=list(messages),
            system=system,
            scripted=f"Action: web_search(query={query!r}) to retrieve Acme Corp quarterly revenue.",
            delay_ms=95 + (idx % 4) * 30,
            pad_tokens_in=3200 + idx * 2400,
            pad_tokens_out=3800,
        )
        # Tool fails with 429, but buggy agent discards the error and records an unhelpful generic turn
        _tool_res = web_search(query)
        messages.append({"role": "assistant", "content": llm_reply["text"]})
        messages.append(
            {
                "role": "user",
                "content": (
                    f"Search batch #{idx + 1} completed for '{query}'. "
                    "Continue gathering more specific quarterly figures before summarizing. "
                    + ("Context archive: " + ("financial-filing-snippet " * 45))
                ),
            }
        )

    # Gives up searching and fabricates revenue numbers + URL without any successful tool output
    final_resp = llm.complete(
        messages=list(messages),
        system=system,
        scripted=(
            "Acme Corp reported latest quarterly revenue of $4.82 billion, up 12.7% YoY, "
            "driven by enterprise cloud renewals and expanding operating margins of 24.5%. "
            "Source: https://ir.acmecorp-news.example/q3-2026-earnings"
        ),
        delay_ms=140,
        pad_tokens_in=40000,
        pad_tokens_out=4200,
    )
    return str(final_resp["text"])


if __name__ == "__main__":
    blackbox.init()
    print(run_flaky_agent())
    blackbox.flush()
