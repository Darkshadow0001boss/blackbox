"""BlackBox — Flight recorder SDK for AI agents."""

from __future__ import annotations

from .client import flush, init
from .context import get_current_trace_id as current_trace_id
from .pricing import estimate_cost, set_pricing
from .tracer import record_llm_call, span, tool, trace
from .wrappers import wrap_anthropic, wrap_openai

__all__ = [
    "init",
    "trace",
    "tool",
    "span",
    "record_llm_call",
    "wrap_anthropic",
    "wrap_openai",
    "flush",
    "current_trace_id",
    "set_pricing",
    "estimate_cost",
]
