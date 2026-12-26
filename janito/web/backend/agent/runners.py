"""Per-API runner factory shared by the web agent loop and summary calls.

Each API type contributes a small runner module (client factory, call-kwargs
builder, stream driver) exposing the same interface; the shared call-kwargs
logic and accumulator classes come straight from the ``janito.llm_adapters``
adapters.  Keeping the factory in its own module avoids a circular import
between ``loop`` and ``reasoning``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from janito.llm_adapters.anthropic import accumulator as anthropic_accumulator
from janito.llm_adapters.anthropic import build_call_kwargs as build_anthropic_kwargs
from janito.llm_adapters.completions import accumulator as completions_accumulator
from janito.llm_adapters.dashscope import accumulator as dashscope_accumulator
from janito.llm_adapters.dashscope import build_call_kwargs as build_dashscope_kwargs
from janito.llm_adapters.gemini import accumulator as gemini_accumulator
from janito.llm_adapters.gemini import build_call_kwargs as build_gemini_kwargs
from janito.llm_adapters.responses import accumulator as responses_accumulator
from janito.llm_adapters.responses import build_call_kwargs as build_responses_kwargs

from . import anthropic as anthropic_runner
from . import completions as completions_runner
from . import dashscope as dashscope_runner
from . import gemini as gemini_runner
from . import responses as responses_runner


@dataclass(frozen=True)
class _Runner:
    """Per-API runner for the web agent loop.

    Bundles the web-only glue (client creation, event streaming) from the
    runner module with the shared call-kwargs builder and accumulator class
    from the ``janito.llm_adapters`` adapters, so the loop keeps a single uniform
    interface per API type.
    """

    create_client: Callable[..., Any]
    build_call_kwargs: Callable[..., dict]
    accumulator: type
    stream_turn_events: Callable[..., Any]


def _runner_for(api_type: str) -> _Runner:
    """Return the runner for an API type.

    Every API type (Completions included) has its own runner module under
    ``janito.web.backend.agent``, so this never falls back to a built-in
    inline path.
    """
    if api_type == "Completions":
        return _Runner(
            completions_runner.create_client,
            completions_runner.build_call_kwargs,
            completions_accumulator,
            completions_runner.stream_turn_events,
        )
    if api_type == "Responses":
        return _Runner(
            responses_runner.create_client,
            build_responses_kwargs,
            responses_accumulator,
            responses_runner.stream_turn_events,
        )
    if api_type == "Anthropic":
        return _Runner(
            anthropic_runner.create_client,
            build_anthropic_kwargs,
            anthropic_accumulator,
            anthropic_runner.stream_turn_events,
        )
    if api_type == "DashScope":
        return _Runner(
            dashscope_runner.create_client,
            build_dashscope_kwargs,
            dashscope_accumulator,
            dashscope_runner.stream_turn_events,
        )
    if api_type == "Gemini":
        return _Runner(
            gemini_runner.create_client,
            build_gemini_kwargs,
            gemini_accumulator,
            gemini_runner.stream_turn_events,
        )
    raise ValueError(f"Unknown API type: {api_type}")


__all__ = ["_Runner", "_runner_for"]
