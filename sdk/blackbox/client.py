"""Background batching HTTP transport for the BlackBox SDK."""

from __future__ import annotations

import atexit
import logging
import os
import queue
import threading
import time
from typing import Any

import httpx

logger = logging.getLogger("blackbox")

_MAX_QUEUE_SIZE = 10_000
_BATCH_LIMIT = 50
_MAX_RETRIES = 3


class _FlushMarker:
    def __init__(self) -> None:
        self.event = threading.Event()


class BlackBoxClient:
    """Non-blocking background queue + HTTP batch sender."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.server_url: str = os.getenv("BLACKBOX_URL", "http://localhost:8000").rstrip("/")
        self.api_key: str | None = os.getenv("BLACKBOX_API_KEY") or None
        self.enabled: bool = os.getenv("BLACKBOX_DISABLED", "0") not in ("1", "true", "TRUE", "yes")
        self.flush_interval: float = 0.5
        self.max_payload_chars: int = 20_000

        self._queue: queue.Queue[tuple[str, dict[str, Any]] | _FlushMarker] = queue.Queue(
            maxsize=_MAX_QUEUE_SIZE
        )
        self._worker: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._http: httpx.Client | None = None
        self._atexit_registered = False

    def configure(
        self,
        server_url: str | None = None,
        enabled: bool | None = None,
        flush_interval: float = 0.5,
        max_payload_chars: int = 20_000,
        api_key: str | None = None,
    ) -> None:
        with self._lock:
            env_disabled = os.getenv("BLACKBOX_DISABLED", "0") in ("1", "true", "TRUE", "yes")
            if server_url is not None:
                self.server_url = server_url.rstrip("/")
            else:
                self.server_url = os.getenv("BLACKBOX_URL", self.server_url).rstrip("/")

            if api_key is not None:
                self.api_key = api_key or None
            else:
                self.api_key = os.getenv("BLACKBOX_API_KEY") or self.api_key

            if enabled is not None:
                self.enabled = bool(enabled) and not env_disabled
            else:
                self.enabled = not env_disabled

            self.flush_interval = max(0.05, float(flush_interval))
            self.max_payload_chars = max(200, int(max_payload_chars))

            if self.enabled:
                self._ensure_worker_locked()

    def _ensure_worker_locked(self) -> None:
        if not self.enabled:
            return
        if self._worker is None or not self._worker.is_alive():
            self._stop_event.clear()
            self._worker = threading.Thread(
                target=self._run_loop,
                name="blackbox-transport",
                daemon=True,
            )
            self._worker.start()
        if not self._atexit_registered:
            atexit.register(self.flush)
            self._atexit_registered = True

    def enqueue(self, kind: str, payload: dict[str, Any]) -> None:
        """Enqueue a trace or span payload without ever blocking or raising."""
        if not self.enabled:
            return
        with self._lock:
            if not self.enabled:
                return
            self._ensure_worker_locked()

        item = (kind, payload)
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            # Drop oldest item to keep bounded memory and never block the agent.
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                logger.debug("BlackBox queue full; dropped telemetry event.")

    def flush(self, timeout: float = 5.0) -> None:
        """Block until all currently queued events have been sent (or timeout)."""
        if not self.enabled:
            return
        if self._worker is None or not self._worker.is_alive():
            return
        marker = _FlushMarker()
        try:
            self._queue.put_nowait(marker)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(marker)
            except queue.Full:
                return
        marker.event.wait(timeout=timeout)

    def _get_http(self) -> httpx.Client:
        if self._http is None or self._http.is_closed:
            is_local = any(h in self.server_url.lower() for h in ("://localhost", "://127.0.0.1", "://[::1]"))
            self._http = httpx.Client(timeout=10.0, trust_env=not is_local)
        return self._http

    def _run_loop(self) -> None:
        traces: dict[str, dict[str, Any]] = {}
        spans: dict[str, dict[str, Any]] = {}
        flush_markers: list[_FlushMarker] = []
        last_flush = time.monotonic()

        while not self._stop_event.is_set():
            elapsed = time.monotonic() - last_flush
            wait_time = max(0.02, self.flush_interval - elapsed)
            try:
                item = self._queue.get(timeout=wait_time)
                if isinstance(item, _FlushMarker):
                    flush_markers.append(item)
                else:
                    kind, payload = item
                    item_id = str(payload.get("id", ""))
                    if kind == "trace" and item_id:
                        traces[item_id] = payload
                    elif kind == "span" and item_id:
                        spans[item_id] = payload
            except queue.Empty:
                pass

            # Drain any additional immediately available items up to batch limit.
            total_items = len(traces) + len(spans)
            while total_items < _BATCH_LIMIT:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, _FlushMarker):
                    flush_markers.append(item)
                else:
                    kind, payload = item
                    item_id = str(payload.get("id", ""))
                    if kind == "trace" and item_id:
                        traces[item_id] = payload
                    elif kind == "span" and item_id:
                        spans[item_id] = payload
                    total_items = len(traces) + len(spans)

            should_send = (
                bool(flush_markers)
                or total_items >= _BATCH_LIMIT
                or (total_items > 0 and (time.monotonic() - last_flush) >= self.flush_interval)
            )
            if should_send:
                if traces or spans:
                    self._send_batch(list(traces.values()), list(spans.values()))
                    traces.clear()
                    spans.clear()
                last_flush = time.monotonic()
                for marker in flush_markers:
                    marker.event.set()
                flush_markers.clear()

    def _send_batch(self, traces: list[dict[str, Any]], spans: list[dict[str, Any]]) -> None:
        url = f"{self.server_url}/api/ingest"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["x-api-key"] = self.api_key

        body = {"traces": traces, "spans": spans}
        backoff = 0.2
        client = self._get_http()

        for attempt in range(_MAX_RETRIES):
            try:
                resp = client.post(url, json=body, headers=headers)
                if 200 <= resp.status_code < 300:
                    return
                if 400 <= resp.status_code < 500 and resp.status_code != 429:
                    logger.debug("BlackBox ingest rejected (%s): %s", resp.status_code, resp.text[:200])
                    return
                logger.debug("BlackBox ingest HTTP %s (attempt %s)", resp.status_code, attempt + 1)
            except Exception as exc:
                logger.debug("BlackBox ingest error (attempt %s): %s", attempt + 1, exc)

            if attempt < _MAX_RETRIES - 1:
                time.sleep(backoff)
                backoff *= 2


_default_client = BlackBoxClient()


def get_client() -> BlackBoxClient:
    return _default_client


def init(
    server_url: str | None = None,
    enabled: bool | None = None,
    flush_interval: float = 0.5,
    max_payload_chars: int = 20_000,
    api_key: str | None = None,
) -> None:
    """Configure the global BlackBox SDK client."""
    _default_client.configure(
        server_url=server_url,
        enabled=enabled,
        flush_interval=flush_interval,
        max_payload_chars=max_payload_chars,
        api_key=api_key,
    )


def flush(timeout: float = 5.0) -> None:
    """Block until queued telemetry events are sent."""
    _default_client.flush(timeout=timeout)
