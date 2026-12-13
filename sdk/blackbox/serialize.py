"""Safe JSON serialization and string truncation for BlackBox payloads."""

from __future__ import annotations

import dataclasses
from typing import Any


def _truncate_str(value: str, max_chars: int) -> str:
    if max_chars > 0 and len(value) > max_chars:
        omitted = len(value) - max_chars
        return f"{value[:max_chars]}… [truncated {omitted} chars]"
    return value


def safe_json(obj: Any, max_chars: int = 20000, _seen: set[int] | None = None, _depth: int = 0) -> Any:
    """Convert arbitrary Python objects into JSON-safe structures without raising."""
    try:
        if obj is None or isinstance(obj, (bool, int, float)):
            if isinstance(obj, float) and (obj != obj or obj in (float("inf"), float("-inf"))):
                return str(obj)
            return obj

        if isinstance(obj, str):
            return _truncate_str(obj, max_chars)

        if isinstance(obj, bytes):
            decoded = obj.decode("utf-8", errors="replace")
            return _truncate_str(decoded, max_chars)

        if isinstance(obj, BaseException):
            return _truncate_str(f"{type(obj).__name__}: {obj}", max_chars)

        if _depth > 12:
            return _truncate_str(repr(obj), max_chars)

        seen = _seen if _seen is not None else set()
        obj_id = id(obj)
        if obj_id in seen:
            return "<circular reference>"

        seen.add(obj_id)
        try:
            if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
                return safe_json(dataclasses.asdict(obj), max_chars, seen, _depth + 1)

            # Support Pydantic v2 / Anthropic / OpenAI response objects via model_dump()
            model_dump = getattr(obj, "model_dump", None)
            if callable(model_dump):
                return safe_json(model_dump(), max_chars, seen, _depth + 1)

            to_dict = getattr(obj, "to_dict", None)
            if callable(to_dict):
                return safe_json(to_dict(), max_chars, seen, _depth + 1)

            if isinstance(obj, dict):
                result: dict[str, Any] = {}
                for k, v in obj.items():
                    key = _truncate_str(str(k), max_chars)
                    result[key] = safe_json(v, max_chars, seen, _depth + 1)
                return result

            if isinstance(obj, (list, tuple, set, frozenset)):
                return [safe_json(item, max_chars, seen, _depth + 1) for item in obj]

            if hasattr(obj, "__dict__"):
                attrs = {
                    k: v
                    for k, v in vars(obj).items()
                    if not k.startswith("_") and not callable(v)
                }
                return safe_json(attrs, max_chars, seen, _depth + 1)

            return _truncate_str(repr(obj), max_chars)
        finally:
            seen.discard(obj_id)
    except Exception as exc:
        return f"<unserializable: {type(exc).__name__}>"
