"""Contextvar propagation for active traces, spans, and step sequence counters."""

from __future__ import annotations

from contextvars import ContextVar, Token
from threading import Lock

_current_trace_id: ContextVar[str | None] = ContextVar("blackbox_trace_id", default=None)
_current_span_id: ContextVar[str | None] = ContextVar("blackbox_span_id", default=None)

_seq_lock = Lock()
_trace_seqs: dict[str, int] = {}


def get_current_trace_id() -> str | None:
    return _current_trace_id.get()


def get_current_span_id() -> str | None:
    return _current_span_id.get()


def set_current_trace_id(trace_id: str | None) -> Token[str | None]:
    return _current_trace_id.set(trace_id)


def reset_current_trace_id(token: Token[str | None]) -> None:
    _current_trace_id.reset(token)


def set_current_span_id(span_id: str | None) -> Token[str | None]:
    return _current_span_id.set(span_id)


def reset_current_span_id(token: Token[str | None]) -> None:
    _current_span_id.reset(token)


def next_seq(trace_id: str) -> int:
    """Return the next monotonically increasing 0-based span sequence index for a trace."""
    with _seq_lock:
        seq = _trace_seqs.get(trace_id, 0)
        _trace_seqs[trace_id] = seq + 1
        return seq


def clear_trace_seq(trace_id: str) -> None:
    with _seq_lock:
        _trace_seqs.pop(trace_id, None)
