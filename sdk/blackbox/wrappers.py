"""Lazy client wrappers for Anthropic and OpenAI Python SDKs."""

from __future__ import annotations

import functools
import inspect
import time
from typing import Any, TypeVar

from .client import get_client
from .pricing import estimate_cost
from .tracer import span

T = TypeVar("T")


def _extract_anthropic_content(response: Any) -> Any:
    content = getattr(response, "content", None)
    if content is None and isinstance(response, dict):
        content = response.get("content")
    if not isinstance(content, list):
        return content
    blocks: list[dict[str, Any]] = []
    for block in content:
        if hasattr(block, "model_dump"):
            blocks.append(block.model_dump())
        elif isinstance(block, dict):
            blocks.append(block)
        else:
            b_type = getattr(block, "type", None)
            if b_type == "text":
                blocks.append({"type": "text", "text": getattr(block, "text", "")})
            elif b_type == "tool_use":
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": getattr(block, "id", None),
                        "name": getattr(block, "name", None),
                        "input": getattr(block, "input", None),
                    }
                )
            else:
                blocks.append({"type": str(b_type or "unknown"), "value": str(block)})
    return blocks


def _extract_anthropic_usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    if usage is None:
        return 0, 0
    if isinstance(usage, dict):
        return int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
    return int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0)


def wrap_anthropic(client: T) -> T:
    """Wrap an ``anthropic.Anthropic`` or ``anthropic.AsyncAnthropic`` client."""
    messages_obj = getattr(client, "messages", None)
    if messages_obj is None or not hasattr(messages_obj, "create"):
        return client
    if getattr(messages_obj.create, "_blackbox_wrapped", False):
        return client

    orig_create = messages_obj.create

    if inspect.iscoroutinefunction(orig_create):

        @functools.wraps(orig_create)
        async def async_create(*args: Any, **kwargs: Any) -> Any:
            bb = get_client()
            if not bb.enabled:
                return await orig_create(*args, **kwargs)
            model = str(kwargs.get("model") or "claude")
            is_stream = bool(kwargs.get("stream"))
            req_input = {
                "messages": kwargs.get("messages"),
                "system": kwargs.get("system"),
                "tools": kwargs.get("tools"),
            }
            if is_stream:
                with span(model, kind="llm", input=req_input, model=model, metadata={"stream": True}) as sp:
                    resp = await orig_create(*args, **kwargs)
                    sp.set_output({"stream": True})
                    return resp

            with span(model, kind="llm", input=req_input, model=model) as sp:
                resp = await orig_create(*args, **kwargs)
                tokens_in, tokens_out = _extract_anthropic_usage(resp)
                resp_model = getattr(resp, "model", None) or model
                sp.model = resp_model
                sp.set_tokens(tokens_in, tokens_out)
                sp.set_cost(estimate_cost(resp_model, tokens_in, tokens_out))
                sp.set_output(_extract_anthropic_content(resp))
                return resp

        async_create._blackbox_wrapped = True  # type: ignore[attr-defined]
        messages_obj.create = async_create
    else:

        @functools.wraps(orig_create)
        def sync_create(*args: Any, **kwargs: Any) -> Any:
            bb = get_client()
            if not bb.enabled:
                return orig_create(*args, **kwargs)
            model = str(kwargs.get("model") or "claude")
            is_stream = bool(kwargs.get("stream"))
            req_input = {
                "messages": kwargs.get("messages"),
                "system": kwargs.get("system"),
                "tools": kwargs.get("tools"),
            }
            if is_stream:
                with span(model, kind="llm", input=req_input, model=model, metadata={"stream": True}) as sp:
                    resp = orig_create(*args, **kwargs)
                    sp.set_output({"stream": True})
                    return resp

            with span(model, kind="llm", input=req_input, model=model) as sp:
                resp = orig_create(*args, **kwargs)
                tokens_in, tokens_out = _extract_anthropic_usage(resp)
                resp_model = getattr(resp, "model", None) or model
                sp.model = resp_model
                sp.set_tokens(tokens_in, tokens_out)
                sp.set_cost(estimate_cost(resp_model, tokens_in, tokens_out))
                sp.set_output(_extract_anthropic_content(resp))
                return resp

        sync_create._blackbox_wrapped = True  # type: ignore[attr-defined]
        messages_obj.create = sync_create

    return client


def _extract_openai_usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    if usage is None:
        return 0, 0
    if isinstance(usage, dict):
        return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    return int(getattr(usage, "prompt_tokens", 0) or 0), int(getattr(usage, "completion_tokens", 0) or 0)


def _extract_openai_output(response: Any) -> Any:
    choices = getattr(response, "choices", None)
    if choices is None and isinstance(response, dict):
        choices = response.get("choices")
    if not choices:
        return response
    first = choices[0]
    msg = getattr(first, "message", None)
    if msg is None and isinstance(first, dict):
        msg = first.get("message")
    return msg if msg is not None else first


def wrap_openai(client: T) -> T:
    """Wrap an ``openai.OpenAI`` or ``openai.AsyncOpenAI`` client."""
    chat = getattr(client, "chat", None)
    completions = getattr(chat, "completions", None) if chat is not None else None
    if completions is None or not hasattr(completions, "create"):
        return client
    if getattr(completions.create, "_blackbox_wrapped", False):
        return client

    orig_create = completions.create

    if inspect.iscoroutinefunction(orig_create):

        @functools.wraps(orig_create)
        async def async_create(*args: Any, **kwargs: Any) -> Any:
            bb = get_client()
            if not bb.enabled:
                return await orig_create(*args, **kwargs)
            model = str(kwargs.get("model") or "gpt")
            is_stream = bool(kwargs.get("stream"))
            req_input = {"messages": kwargs.get("messages"), "tools": kwargs.get("tools")}
            if is_stream:
                with span(model, kind="llm", input=req_input, model=model, metadata={"stream": True}) as sp:
                    resp = await orig_create(*args, **kwargs)
                    sp.set_output({"stream": True})
                    return resp

            with span(model, kind="llm", input=req_input, model=model) as sp:
                resp = await orig_create(*args, **kwargs)
                tokens_in, tokens_out = _extract_openai_usage(resp)
                resp_model = getattr(resp, "model", None) or model
                sp.model = resp_model
                sp.set_tokens(tokens_in, tokens_out)
                sp.set_cost(estimate_cost(resp_model, tokens_in, tokens_out))
                sp.set_output(_extract_openai_output(resp))
                return resp

        async_create._blackbox_wrapped = True  # type: ignore[attr-defined]
        completions.create = async_create
    else:

        @functools.wraps(orig_create)
        def sync_create(*args: Any, **kwargs: Any) -> Any:
            bb = get_client()
            if not bb.enabled:
                return orig_create(*args, **kwargs)
            model = str(kwargs.get("model") or "gpt")
            is_stream = bool(kwargs.get("stream"))
            req_input = {"messages": kwargs.get("messages"), "tools": kwargs.get("tools")}
            if is_stream:
                with span(model, kind="llm", input=req_input, model=model, metadata={"stream": True}) as sp:
                    resp = orig_create(*args, **kwargs)
                    sp.set_output({"stream": True})
                    return resp

            with span(model, kind="llm", input=req_input, model=model) as sp:
                resp = orig_create(*args, **kwargs)
                tokens_in, tokens_out = _extract_openai_usage(resp)
                resp_model = getattr(resp, "model", None) or model
                sp.model = resp_model
                sp.set_tokens(tokens_in, tokens_out)
                sp.set_cost(estimate_cost(resp_model, tokens_in, tokens_out))
                sp.set_output(_extract_openai_output(resp))
                return resp

        sync_create._blackbox_wrapped = True  # type: ignore[attr-defined]
        completions.create = sync_create

    return client
