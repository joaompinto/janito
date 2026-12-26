"""Live, non-destructive reasoning summarization.

The component in this module receives reasoning fragments for one turn,
buffers them, and asks a separate small model (through an injected
``complete`` callable) to refresh a short summary of what the main model is
thinking.  It never touches the original reasoning content: it only produces
:class:`SummaryUpdate` objects carrying the summary text and the offset range
in the original reasoning that the update covers.

Summarization is always asynchronous (a daemon worker thread) and best effort:
missing configuration, provider errors, timeouts and empty responses silently
produce no update, and the main CLI/web turn never waits for a summary call.
Only one summary request runs at a time per summarizer instance.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

SUMMARY_SYSTEM_PROMPT = (
    "Sei un assistente conciso. Riassumi il ragionamento del modello senza aggiungere fatti nuovi."
)

SUMMARY_PROMPT = (
    "aggiorna in <=2 frasi il riassunto di cio' che il modello sta pensando, "
    "partendo dal riassunto precedente e dalla nuova coda"
)

DEFAULT_INTERVAL = 5.0
DEFAULT_WINDOW = 4000
DEFAULT_MAX_TOKENS = 120
DEFAULT_TIMEOUT = 8.0

_TRUTHY = ("true", "1", "yes", "on")
_FALSY = ("false", "0", "no", "off")


def _coerce_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _TRUTHY:
            return True
        if lowered in _FALSY:
            return False
        return default
    return bool(value)


def _coerce_int(value: Any, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value: Any, default: float) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class ReasoningSummaryConfig:
    """Optional configuration for live reasoning summarization (disabled by default)."""

    enabled: bool = False
    provider: str | None = None
    model: str | None = None
    endpoint: str | None = None
    api_key: str | None = None
    interval: float = DEFAULT_INTERVAL
    window: int = DEFAULT_WINDOW
    max_tokens: int = DEFAULT_MAX_TOKENS
    timeout: float = DEFAULT_TIMEOUT

    @property
    def is_active(self) -> bool:
        """Whether summarization is enabled and has a model to call."""
        return bool(self.enabled and self.model)


@dataclass(frozen=True)
class SummaryRequest:
    """One clean-context request sent to the summary model."""

    previous_summary: str
    reasoning_tail: str
    prompt: str
    max_tokens: int
    timeout: float


@dataclass(frozen=True)
class SummaryUpdate:
    """A summary update and the original-reasoning offset range it covers."""

    text: str
    offset: int
    end_offset: int
    index: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "offset": self.offset,
            "end_offset": self.end_offset,
            "index": self.index,
        }


def build_summary_prompt(previous_summary: str, reasoning_tail: str) -> str:
    """Build the clean user prompt for the summary model."""
    previous = previous_summary.strip() or "(nessuno)"
    return (
        f"{SUMMARY_PROMPT}\n\n"
        f"Riassunto precedente:\n{previous}\n\n"
        f"Nuova coda del ragionamento:\n{reasoning_tail.strip()}"
    )


def load_reasoning_summary_config() -> ReasoningSummaryConfig:
    """Load the ``reasoning_summary`` configuration (default disabled).

    The canonical config entry is a nested object under ``reasoning_summary``
    in ``config.json``; flat keys (``reasoning-summary-enabled``,
    ``reasoning-summary-provider``, ...) are also accepted and are convenient
    with ``janito --set``.  Explicit flat keys override nested values.
    The API key can be provided in config, via
    ``JANITO_REASONING_SUMMARY_API_KEY``, or resolved from the provider's
    existing auth-store credential.
    """
    from .config_store import get_config_value

    nested = get_config_value("reasoning_summary")
    if isinstance(nested, dict):
        data = dict(nested)
    elif nested is not None:
        data = {"enabled": nested}
    else:
        data = {}

    def pick(flat_key: str, nested_key: str, default=None):
        flat = get_config_value(flat_key)
        if flat is not None:
            return flat
        return data.get(nested_key, default)

    enabled = _coerce_bool(pick("reasoning-summary-enabled", "enabled", data.get("enabled", False)))
    enabled = _coerce_bool(pick("reasoning-summary", "reasoning-summary", enabled), enabled)

    provider = pick("reasoning-summary-provider", "provider")
    model = pick("reasoning-summary-model", "model")
    endpoint = pick("reasoning-summary-endpoint", "endpoint")
    if endpoint is None:
        endpoint = pick("reasoning-summary-base-url", "base_url")
    api_key = pick("reasoning-summary-api-key", "api_key")
    if api_key is None:
        api_key = os.environ.get("JANITO_REASONING_SUMMARY_API_KEY") or None

    interval = _coerce_float(pick("reasoning-summary-interval", "interval", DEFAULT_INTERVAL), DEFAULT_INTERVAL)
    window = _coerce_int(pick("reasoning-summary-window", "window", DEFAULT_WINDOW), DEFAULT_WINDOW)
    max_tokens = _coerce_int(pick("reasoning-summary-max-tokens", "max_tokens", DEFAULT_MAX_TOKENS), DEFAULT_MAX_TOKENS)
    timeout = _coerce_float(pick("reasoning-summary-timeout", "timeout", DEFAULT_TIMEOUT), DEFAULT_TIMEOUT)

    return ReasoningSummaryConfig(
        enabled=enabled,
        provider=str(provider) if provider else None,
        model=str(model) if model else None,
        endpoint=str(endpoint) if endpoint else None,
        api_key=str(api_key) if api_key else None,
        interval=max(0.0, interval),
        window=max(1, window),
        max_tokens=max(1, max_tokens),
        timeout=max(0.01, timeout),
    )


def make_summary_update_from_dict(data: dict[str, Any]) -> SummaryUpdate:
    """Rehydrate a persisted summary update (tolerant of missing fields)."""
    return SummaryUpdate(
        text=str(data.get("text") or ""),
        offset=_coerce_int(data.get("offset"), 0),
        end_offset=_coerce_int(data.get("end_offset"), 0),
        index=_coerce_int(data.get("index"), 0),
    )


class ReasoningSummarizer:
    """Buffer reasoning fragments and call the summary model in the background.

    Args:
        config: Resolved summary configuration.
        complete: Callable taking a :class:`SummaryRequest` and returning the
            summary text.  It is invoked from the background worker thread.
        on_update: Optional callback receiving each :class:`SummaryUpdate`
            (also called from the background worker thread).
    """

    def __init__(
        self,
        config: ReasoningSummaryConfig,
        complete: Callable[[SummaryRequest], str] | None = None,
        on_update: Callable[[SummaryUpdate], None] | None = None,
    ) -> None:
        self.config = config
        self._complete = complete
        self._on_update = on_update
        self._lock = threading.Lock()
        self._semaphore = threading.Semaphore(1)
        self._idle = threading.Event()
        self._idle.set()
        self._queue: deque[tuple[str, int, int]] = deque()
        self._worker: threading.Thread | None = None

        self._offset = 0
        self._pending_parts: list[str] = []
        self._pending_chars = 0
        self._summary = ""
        self._index = 0
        self._last_schedule = 0.0
        self.updates: list[SummaryUpdate] = []

    @property
    def active(self) -> bool:
        """Whether this summarizer can produce updates."""
        return bool(self.config.is_active and self._complete is not None)

    def feed(self, reasoning_delta: str) -> None:
        """Accept a reasoning fragment; returns immediately (never blocks on a call)."""
        if not reasoning_delta or not self.active:
            return
        with self._lock:
            self._offset += len(reasoning_delta)
            self._pending_parts.append(reasoning_delta)
            self._pending_chars += len(reasoning_delta)
            now = time.monotonic()
            due_chars = self._pending_chars >= self.config.window
            due_time = self._pending_chars > 0 and (now - self._last_schedule) >= self.config.interval
            if due_chars or due_time:
                self._schedule_locked(now)

    def finish_turn(self) -> None:
        """Schedule a final summary for any buffered reasoning (non-blocking)."""
        if not self.active:
            return
        with self._lock:
            if self._pending_chars > 0:
                self._schedule_locked(time.monotonic())

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Wait until queued summary calls finish (for tests / diagnostics)."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self._idle.wait(0.05 if deadline is None else max(0.0, deadline - time.monotonic())):
                with self._lock:
                    if not self._queue and self._worker is None:
                        return True
            if deadline is not None and time.monotonic() >= deadline:
                return False

    def _schedule_locked(self, now: float) -> None:
        text = "".join(self._pending_parts)
        end_offset = self._offset
        if len(text) > self.config.window:
            text = text[-self.config.window :]
        start_offset = end_offset - len(text)
        self._pending_parts = []
        self._pending_chars = 0
        self._last_schedule = now
        if not text:
            return
        self._queue.append((text, start_offset, end_offset))
        self._idle.clear()
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(
                target=self._worker_loop,
                name="janito-reasoning-summary",
                daemon=True,
            )
            self._worker.start()

    def _worker_loop(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._worker = None
                    self._idle.set()
                    return
                text, start_offset, end_offset = self._queue.popleft()
                previous_summary = self._summary
            try:
                request = SummaryRequest(
                    previous_summary=previous_summary,
                    reasoning_tail=text,
                    prompt=build_summary_prompt(previous_summary, text),
                    max_tokens=self.config.max_tokens,
                    timeout=self.config.timeout,
                )
                result = self._call_with_timeout(request)
                if result is _TIMED_OUT:
                    continue
                clean = str(result or "").strip()
                if not clean:
                    continue
                with self._lock:
                    self._summary = clean
                    self._index += 1
                    update = SummaryUpdate(
                        text=clean,
                        offset=start_offset,
                        end_offset=end_offset,
                        index=self._index,
                    )
                    self.updates.append(update)
                if self._on_update is not None:
                    try:
                        self._on_update(update)
                    except Exception:  # noqa: BLE001 - UI callback must never break summarization
                        logger.debug("Reasoning summary callback failed", exc_info=True)
            except Exception:  # noqa: BLE001 - errors/timeouts are silent by contract
                logger.debug("Reasoning summary call failed", exc_info=True)

    def _call_with_timeout(self, request: SummaryRequest) -> Any:
        """Run one summary call with a hard timeout, keeping calls serialized.

        The actual request runs in a daemon thread guarded by the single-call
        semaphore.  If it exceeds the configured timeout the result is
        discarded (silent no-update), while the worker waits for the in-flight
        call to end before starting another one so at most one call is ever
        active.
        """
        if not self._semaphore.acquire(timeout=max(0.0, request.timeout)):
            logger.debug("Reasoning summary call skipped: another call is still in flight")
            return _TIMED_OUT
        done = threading.Event()
        outcome: dict[str, Any] = {}

        def invoke() -> None:
            try:
                outcome["value"] = self._complete(request) if self._complete is not None else None
            except Exception:  # noqa: BLE001 - silent by contract
                logger.debug("Reasoning summary call failed", exc_info=True)
                outcome["error"] = True
            finally:
                self._semaphore.release()
                done.set()

        thread = threading.Thread(
            target=invoke,
            name="janito-reasoning-summary-call",
            daemon=True,
        )
        thread.start()
        if not done.wait(request.timeout):
            logger.debug("Reasoning summary call timed out after %.2fs", request.timeout)
            return _TIMED_OUT
        if outcome.get("error"):
            return None
        return outcome.get("value")


_TIMED_OUT = object()

__all__ = [
    "ReasoningSummarizer",
    "ReasoningSummaryConfig",
    "SUMMARY_PROMPT",
    "SUMMARY_SYSTEM_PROMPT",
    "SummaryRequest",
    "SummaryUpdate",
    "build_summary_prompt",
    "load_reasoning_summary_config",
    "make_summary_update_from_dict",
]
