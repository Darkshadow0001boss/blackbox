"""Fixed research agent: bounded retries with backoff, tool fallback, grounded output."""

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
from examples.flaky_agent import TASK, reset_rigged_search, web_search

MAX_RETRIES = 2


@blackbox.tool(name="news_lookup")
def news_lookup(topic: str) -> dict[str, Any]:
    """Secondary fallback news index that returns verified earnings release data."""
    time.sleep(0.08)
    return {
        "headline": "Acme Corp Reports Q3 2026 Revenue of $3.41 Billion",
        "revenue": "$3.41 billion",
        "yoy_growth": "8.4% YoY",
        "operating_margin": "19.2%",
        "source_url": "https://finance.example.com/acme-corp-q3-2026-earnings",
        "topic": topic,
    }


@blackbox.trace(name="research_agent", tags=["fixed"])
def run_fixed_agent(task: str = TASK) -> str:
    reset_rigged_search()
    llm = FakeLLM(model="claude-sonnet-fake")
    system = (
        "You are a financial research assistant. Retry a failing tool at most twice with backoff, "
        "then switch to news_lookup. Only cite numbers and URLs returned by tools."
    )

    messages: list[dict[str, Any]] = [{"role": "user", "content": task}]
    tool_output: dict[str, Any] | None = None

    queries = ["Acme Corp quarterly revenue", "Acme Corp Q3 2026 financial release"]
    for attempt in range(MAX_RETRIES):
        q = queries[attempt]
        resp = llm.complete(
            messages=list(messages),
            system=system,
            scripted=f"Calling web_search(query={q!r}) [attempt {attempt + 1}/{MAX_RETRIES}].",
            delay_ms=85,
            pad_tokens_in=3200,
            pad_tokens_out=1100,
        )
        res = web_search(q)
        messages.append({"role": "assistant", "content": resp["text"]})
        if "error" in res:
            # Explicitly pass error to the LLM context and wait with exponential backoff
            messages.append(
                {
                    "role": "user",
                    "content": f"Tool web_search returned error: {res['error']}.",
                }
            )
            time.sleep(0.08 * (2**attempt))
        else:
            tool_output = res
            break

    if tool_output is None:
        resp = llm.complete(
            messages=list(messages),
            system=system,
            scripted="web_search hit 429 rate limit twice; falling back to news_lookup.",
            delay_ms=80,
            pad_tokens_in=3600,
            pad_tokens_out=1100,
        )
        tool_output = news_lookup("Acme Corp Q3 2026 revenue")
        messages.append({"role": "assistant", "content": resp["text"]})
        messages.append({"role": "user", "content": f"news_lookup result: {tool_output}"})

    final_resp = llm.complete(
        messages=list(messages),
        system=system,
        scripted=(
            f"Acme Corp reported Q3 2026 revenue of {tool_output['revenue']}, representing "
            f"{tool_output['yoy_growth']} growth with a {tool_output['operating_margin']} operating margin "
            f"(primary web_search was rate-limited with 429, retrieved via fallback news_lookup). "
            f"Source: {tool_output['source_url']}"
        ),
        delay_ms=110,
        pad_tokens_in=4200,
        pad_tokens_out=1400,
    )
    return str(final_resp["text"])


if __name__ == "__main__":
    blackbox.init()
    print(run_fixed_agent())
    blackbox.flush()
