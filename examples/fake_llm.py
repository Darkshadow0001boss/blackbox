"""Deterministic offline fake LLM client for demo agents."""

from __future__ import annotations

import json
import time
from typing import Any

import blackbox


class FakeLLM:
    """Scripted deterministic LLM client that records spans via ``blackbox.record_llm_call``."""

    def __init__(self, model: str = "claude-sonnet-fake") -> None:
        self.model = model
        self._turn = 0

    def complete(
        self,
        messages: list[dict[str, Any]],
        system: str | None = None,
        scripted: str | None = None,
        delay_ms: int | None = None,
        pad_tokens_in: int = 0,
        pad_tokens_out: int = 0,
    ) -> dict[str, Any]:
        self._turn += 1
        text = scripted if scripted is not None else "No scripted response provided."

        input_payload = {"system": system, "messages": messages}
        serialized_in = json.dumps(input_payload, ensure_ascii=False, default=str)

        tokens_in = max(16, len(serialized_in) // 4) + max(0, pad_tokens_in)
        tokens_out = max(12, len(text) // 4) + max(0, pad_tokens_out)

        sleep_ms = delay_ms if delay_ms is not None else 60 + ((self._turn * 37) % 180)
        started_at = time.time()
        time.sleep(sleep_ms / 1000.0)
        ended_at = time.time()

        blackbox.record_llm_call(
            model=self.model,
            input=input_payload,
            output={"role": "assistant", "content": text},
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            duration_ms=sleep_ms,
            started_at=started_at,
            ended_at=ended_at,
        )

        return {
            "text": text,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
        }
