"""Optional real tool-using Claude agent instrumented with BlackBox."""

from __future__ import annotations

import datetime as dt
import os
import sys

import blackbox


@blackbox.tool(name="calculator")
def calculator(expression: str) -> dict[str, object]:
    """Safely evaluate basic arithmetic expressions."""
    allowed = set("0123456789+-*/(). ")
    if not set(expression).issubset(allowed):
        return {"error": "Unsupported characters in arithmetic expression"}
    return {"expression": expression, "result": eval(expression, {"__builtins__": {}}, {})}


@blackbox.tool(name="get_time")
def get_time() -> dict[str, str]:
    """Return current UTC ISO timestamp."""
    return {"utc_time": dt.datetime.now(dt.timezone.utc).isoformat()}


@blackbox.trace(name="real_claude_agent", tags=["claude", "live"])
def run_real_agent(task: str = "What is the current UTC time and what is 42 * 19?") -> str:
    try:
        import anthropic
    except ImportError:
        print("Missing 'anthropic' package. Install with: pip install anthropic", file=sys.stderr)
        sys.exit(1)

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        print("ANTHROPIC_API_KEY is not set. Export it or add it to .env to run this example.", file=sys.stderr)
        sys.exit(1)

    client = blackbox.wrap_anthropic(anthropic.Anthropic(api_key=api_key))
    tools = [
        {
            "name": "calculator",
            "description": "Evaluate an arithmetic expression.",
            "input_schema": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]},
        },
        {
            "name": "get_time",
            "description": "Get the current UTC time.",
            "input_schema": {"type": "object", "properties": {}},
        },
    ]

    messages: list[dict[str, object]] = [{"role": "user", "content": task}]
    for _ in range(5):
        resp = client.messages.create(model="claude-3-5-haiku-latest", max_tokens=512, tools=tools, messages=messages)
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if not tool_uses:
            return "\n".join(b.text for b in resp.content if b.type == "text")

        messages.append({"role": "assistant", "content": resp.content})
        tool_results = []
        for tu in tool_uses:
            res = calculator(**tu.input) if tu.name == "calculator" else get_time()
            tool_results.append({"type": "tool_result", "tool_use_id": tu.id, "content": str(res)})
        messages.append({"role": "user", "content": tool_results})

    return "Max turns reached."


if __name__ == "__main__":
    blackbox.init()
    print(run_real_agent())
    blackbox.flush()
