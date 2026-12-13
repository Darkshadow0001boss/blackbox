"""Tracing decorators, context managers, and manual span recording."""

from __future__ import annotations

import functools
import inspect
import time
import uuid
from contextlib import AbstractAsyncContextManager, AbstractContextManager
from typing import Any, Callable, TypeVar

from .client import get_client
from .context import (
    clear_trace_seq,
    get_current_span_id,
    get_current_trace_id,
    next_seq,
    reset_current_span_id,
    reset_current_trace_id,
    set_current_span_id,
    set_current_trace_id,
)
from .pricing import estimate_cost
from .serialize import safe_json

F = TypeVar("F", bound=Callable[..., Any])


def _bind_args(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    try:
        sig = inspect.signature(fn)
        bound = sig.bind_partial(*args, **kwargs)
        bound.apply_defaults()
        data = dict(bound.arguments)
        # Drop self/cls for cleaner payloads on methods
        data.pop("self", None)
        data.pop("cls", None)
        return data
    except Exception:
        return {"args": list(args), "kwargs": dict(kwargs)}


def _detect_tool_error(result: Any) -> str | None:
    """Detect returned error conventions (dict with 'error' key or str starting with 'Error')."""
    if isinstance(result, dict) and "error" in result and result["error"] not in (None, False, ""):
        return str(result["error"])
    if isinstance(result, str) and result.startswith("Error"):
        return result
    return None


class SpanHandle:
    """Mutable handle yielded by ``blackbox.span(...)``."""

    def __init__(
        self,
        span_id: str,
        trace_id: str,
        parent_id: str | None,
        seq: int,
        kind: str,
        name: str,
        input_data: Any,
        metadata: dict[str, Any] | None,
        model: str | None,
        started_at: float,
        implicit_trace: bool,
    ) -> None:
        self.id = span_id
        self.trace_id = trace_id
        self.parent_id = parent_id
        self.seq = seq
        self.kind = kind
        self.name = name
        self.input = input_data
        self.output: Any = None
        self.error: str | None = None
        self.status: str = "running"
        self.started_at = started_at
        self.ended_at: float | None = None
        self.duration_ms: int = 0
        self.model = model
        self.tokens_in: int = 0
        self.tokens_out: int = 0
        self.cost_usd: float = 0.0
        self._cost_explicit = False
        self.metadata: dict[str, Any] = dict(metadata or {})
        self._implicit_trace = implicit_trace
        self._trace_token: Any = None
        self._span_token: Any = None

    def set_output(self, output: Any) -> None:
        self.output = output

    def set_metadata(self, **kwargs: Any) -> None:
        self.metadata.update(kwargs)

    def set_error(self, error: Any) -> None:
        self.error = f"{type(error).__name__}: {error}" if isinstance(error, BaseException) else str(error)
        self.status = "error"

    def set_tokens(self, tokens_in: int, tokens_out: int) -> None:
        self.tokens_in = int(tokens_in or 0)
        self.tokens_out = int(tokens_out or 0)

    def set_cost(self, cost_usd: float) -> None:
        self.cost_usd = float(cost_usd)
        self._cost_explicit = True

    def to_payload(self, max_chars: int) -> dict[str, Any]:
        return {
            "id": self.id,
            "trace_id": self.trace_id,
            "parent_id": self.parent_id,
            "seq": self.seq,
            "kind": self.kind,
            "name": self.name,
            "input": safe_json(self.input, max_chars),
            "output": safe_json(self.output, max_chars),
            "error": safe_json(self.error, max_chars) if self.error is not None else None,
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "model": self.model,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "cost_usd": self.cost_usd,
            "metadata": safe_json(self.metadata, max_chars),
        }


class _SpanContext(AbstractContextManager[SpanHandle], AbstractAsyncContextManager[SpanHandle]):
    def __init__(
        self,
        name: str,
        kind: str = "custom",
        input: Any = None,
        metadata: dict[str, Any] | None = None,
        model: str | None = None,
    ) -> None:
        self._name = name
        self._kind = kind
        self._input = input
        self._metadata = metadata
        self._model = model
        self._handle: SpanHandle | None = None

    def _start(self) -> SpanHandle:
        client = get_client()
        now = time.time()
        trace_id = get_current_trace_id()
        implicit = False
        trace_token = None
        if trace_id is None:
            trace_id = uuid.uuid4().hex
            implicit = True
            trace_token = set_current_trace_id(trace_id)
            if client.enabled:
                client.enqueue(
                    "trace",
                    {
                        "id": trace_id,
                        "name": self._name,
                        "input": safe_json(self._input, client.max_payload_chars),
                        "output": None,
                        "status": "running",
                        "started_at": now,
                        "ended_at": None,
                        "duration_ms": 0,
                        "tags": [],
                        "metadata": {"implicit": True},
                    },
                )

        parent_id = get_current_span_id()
        span_id = uuid.uuid4().hex
        seq = next_seq(trace_id)
        span_token = set_current_span_id(span_id)

        handle = SpanHandle(
            span_id=span_id,
            trace_id=trace_id,
            parent_id=parent_id,
            seq=seq,
            kind=self._kind,
            name=self._name,
            input_data=self._input,
            metadata=self._metadata,
            model=self._model,
            started_at=now,
            implicit_trace=implicit,
        )
        handle._trace_token = trace_token
        handle._span_token = span_token
        self._handle = handle

        if client.enabled:
            client.enqueue("span", handle.to_payload(client.max_payload_chars))
        return handle

    def _finish(self, exc_type: Any, exc_val: Any) -> None:
        handle = self._handle
        if handle is None:
            return
        client = get_client()
        now = time.time()
        handle.ended_at = now
        handle.duration_ms = max(0, int(round((now - handle.started_at) * 1000)))

        if exc_val is not None:
            handle.set_error(exc_val)
        elif handle.status == "running":
            handle.status = "ok"

        if handle.kind == "llm" and not handle._cost_explicit:
            handle.cost_usd = estimate_cost(handle.model, handle.tokens_in, handle.tokens_out)

        if handle._span_token is not None:
            reset_current_span_id(handle._span_token)

        if client.enabled:
            client.enqueue("span", handle.to_payload(client.max_payload_chars))

        if handle._implicit_trace:
            trace_status = "error" if handle.status == "error" else "success"
            if client.enabled:
                client.enqueue(
                    "trace",
                    {
                        "id": handle.trace_id,
                        "name": handle.name,
                        "input": safe_json(handle.input, client.max_payload_chars),
                        "output": safe_json(handle.output, client.max_payload_chars),
                        "status": trace_status,
                        "started_at": handle.started_at,
                        "ended_at": now,
                        "duration_ms": handle.duration_ms,
                        "tags": [],
                        "metadata": {"implicit": True},
                    },
                )
            if handle._trace_token is not None:
                reset_current_trace_id(handle._trace_token)
            clear_trace_seq(handle.trace_id)

    def __enter__(self) -> SpanHandle:
        return self._start()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        self._finish(exc_type, exc_val)
        return False

    async def __aenter__(self) -> SpanHandle:
        return self._start()

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
        self._finish(exc_type, exc_val)
        return False


def span(
    name: str,
    kind: str = "custom",
    input: Any = None,
    metadata: dict[str, Any] | None = None,
    model: str | None = None,
) -> _SpanContext:
    """Create a sync/async context manager that records a span."""
    return _SpanContext(name=name, kind=kind, input=input, metadata=metadata, model=model)


def trace(
    name: str | None = None,
    tags: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Callable[[F], F]:
    """Decorator for top-level agent runs (sync and async)."""

    def decorator(fn: F) -> F:
        trace_name = name or fn.__name__
        trace_tags = list(tags or [])
        trace_meta = dict(metadata or {})

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                client = get_client()
                if not client.enabled:
                    return await fn(*args, **kwargs)

                trace_id = uuid.uuid4().hex
                started_at = time.time()
                input_payload = safe_json(_bind_args(fn, args, kwargs), client.max_payload_chars)
                trace_tok = set_current_trace_id(trace_id)
                span_tok = set_current_span_id(None)

                client.enqueue(
                    "trace",
                    {
                        "id": trace_id,
                        "name": trace_name,
                        "input": input_payload,
                        "output": None,
                        "status": "running",
                        "started_at": started_at,
                        "ended_at": None,
                        "duration_ms": 0,
                        "tags": trace_tags,
                        "metadata": safe_json(trace_meta, client.max_payload_chars),
                    },
                )

                try:
                    result = await fn(*args, **kwargs)
                    ended_at = time.time()
                    client.enqueue(
                        "trace",
                        {
                            "id": trace_id,
                            "name": trace_name,
                            "input": input_payload,
                            "output": safe_json(result, client.max_payload_chars),
                            "status": "success",
                            "started_at": started_at,
                            "ended_at": ended_at,
                            "duration_ms": max(0, int(round((ended_at - started_at) * 1000))),
                            "tags": trace_tags,
                            "metadata": safe_json(trace_meta, client.max_payload_chars),
                        },
                    )
                    return result
                except Exception as exc:
                    ended_at = time.time()
                    err_meta = dict(trace_meta)
                    err_meta["error"] = f"{type(exc).__name__}: {exc}"
                    client.enqueue(
                        "trace",
                        {
                            "id": trace_id,
                            "name": trace_name,
                            "input": input_payload,
                            "output": None,
                            "status": "error",
                            "started_at": started_at,
                            "ended_at": ended_at,
                            "duration_ms": max(0, int(round((ended_at - started_at) * 1000))),
                            "tags": trace_tags,
                            "metadata": safe_json(err_meta, client.max_payload_chars),
                        },
                    )
                    raise
                finally:
                    reset_current_span_id(span_tok)
                    reset_current_trace_id(trace_tok)
                    clear_trace_seq(trace_id)

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            client = get_client()
            if not client.enabled:
                return fn(*args, **kwargs)

            trace_id = uuid.uuid4().hex
            started_at = time.time()
            input_payload = safe_json(_bind_args(fn, args, kwargs), client.max_payload_chars)
            trace_tok = set_current_trace_id(trace_id)
            span_tok = set_current_span_id(None)

            client.enqueue(
                "trace",
                {
                    "id": trace_id,
                    "name": trace_name,
                    "input": input_payload,
                    "output": None,
                    "status": "running",
                    "started_at": started_at,
                    "ended_at": None,
                    "duration_ms": 0,
                    "tags": trace_tags,
                    "metadata": safe_json(trace_meta, client.max_payload_chars),
                },
            )

            try:
                result = fn(*args, **kwargs)
                ended_at = time.time()
                client.enqueue(
                    "trace",
                    {
                        "id": trace_id,
                        "name": trace_name,
                        "input": input_payload,
                        "output": safe_json(result, client.max_payload_chars),
                        "status": "success",
                        "started_at": started_at,
                        "ended_at": ended_at,
                        "duration_ms": max(0, int(round((ended_at - started_at) * 1000))),
                        "tags": trace_tags,
                        "metadata": safe_json(trace_meta, client.max_payload_chars),
                    },
                )
                return result
            except Exception as exc:
                ended_at = time.time()
                err_meta = dict(trace_meta)
                err_meta["error"] = f"{type(exc).__name__}: {exc}"
                client.enqueue(
                    "trace",
                    {
                        "id": trace_id,
                        "name": trace_name,
                        "input": input_payload,
                        "output": None,
                        "status": "error",
                        "started_at": started_at,
                        "ended_at": ended_at,
                        "duration_ms": max(0, int(round((ended_at - started_at) * 1000))),
                        "tags": trace_tags,
                        "metadata": safe_json(err_meta, client.max_payload_chars),
                    },
                )
                raise
            finally:
                reset_current_span_id(span_tok)
                reset_current_trace_id(trace_tok)
                clear_trace_seq(trace_id)

        return sync_wrapper  # type: ignore[return-value]

    return decorator


def tool(
    name: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> Callable[[F], F]:
    """Decorator for tool calls (kind='tool'). Captures returned errors without raising."""

    def decorator(fn: F) -> F:
        tool_name = name or fn.__name__

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                client = get_client()
                if not client.enabled:
                    return await fn(*args, **kwargs)
                bound_input = _bind_args(fn, args, kwargs)
                async with span(tool_name, kind="tool", input=bound_input, metadata=metadata) as sp:
                    result = await fn(*args, **kwargs)
                    sp.set_output(result)
                    err_msg = _detect_tool_error(result)
                    if err_msg is not None:
                        sp.set_error(err_msg)
                    return result

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            client = get_client()
            if not client.enabled:
                return fn(*args, **kwargs)
            bound_input = _bind_args(fn, args, kwargs)
            with span(tool_name, kind="tool", input=bound_input, metadata=metadata) as sp:
                result = fn(*args, **kwargs)
                sp.set_output(result)
                err_msg = _detect_tool_error(result)
                if err_msg is not None:
                    sp.set_error(err_msg)
                return result

        return sync_wrapper  # type: ignore[return-value]

    return decorator


def record_llm_call(
    model: str,
    input: Any,
    output: Any = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    cost_usd: float | None = None,
    error: str | None = None,
    duration_ms: int | None = None,
    metadata: dict[str, Any] | None = None,
    started_at: float | None = None,
    ended_at: float | None = None,
) -> str:
    """Record a completed LLM call span manually (works offline without API keys)."""
    client = get_client()
    now = time.time()
    end_ts = ended_at if ended_at is not None else now
    if started_at is not None:
        start_ts = started_at
    elif duration_ms is not None:
        start_ts = end_ts - (max(0, int(duration_ms)) / 1000.0)
    else:
        start_ts = end_ts

    computed_duration = (
        max(0, int(duration_ms))
        if duration_ms is not None
        else max(0, int(round((end_ts - start_ts) * 1000)))
    )
    computed_cost = (
        float(cost_usd)
        if cost_usd is not None
        else estimate_cost(model, int(tokens_in or 0), int(tokens_out or 0))
    )

    span_id = uuid.uuid4().hex
    if not client.enabled:
        return span_id

    trace_id = get_current_trace_id()
    implicit = False
    if trace_id is None:
        trace_id = uuid.uuid4().hex
        implicit = True

    parent_id = get_current_span_id()
    seq = next_seq(trace_id)
    status = "error" if error else "ok"

    span_payload = {
        "id": span_id,
        "trace_id": trace_id,
        "parent_id": parent_id,
        "seq": seq,
        "kind": "llm",
        "name": model,
        "input": safe_json(input, client.max_payload_chars),
        "output": safe_json(output, client.max_payload_chars),
        "error": safe_json(error, client.max_payload_chars) if error is not None else None,
        "status": status,
        "started_at": start_ts,
        "ended_at": end_ts,
        "duration_ms": computed_duration,
        "model": model,
        "tokens_in": int(tokens_in or 0),
        "tokens_out": int(tokens_out or 0),
        "cost_usd": computed_cost,
        "metadata": safe_json(metadata or {}, client.max_payload_chars),
    }

    if implicit:
        client.enqueue(
            "trace",
            {
                "id": trace_id,
                "name": model,
                "input": span_payload["input"],
                "output": span_payload["output"],
                "status": "error" if error else "success",
                "started_at": start_ts,
                "ended_at": end_ts,
                "duration_ms": computed_duration,
                "tags": [],
                "metadata": {"implicit": True},
            },
        )

    client.enqueue("span", span_payload)
    if implicit:
        clear_trace_seq(trace_id)
    return span_id
