"""Web-side isolated completion for live reasoning summaries.

Uses the same per-API web runners/adapters as the main loop with a clean
two-message context and no tools.  Kept in the web backend so the web layer
does not import from ``llm_clients`` (see dev-docs/ARCHITECTURE.md).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from janito.general_config import resolve_api_type
from janito.reasoning_summary import (
    ReasoningSummaryConfig,
    SUMMARY_SYSTEM_PROMPT,
    SummaryRequest,
)
from janito.runtime_config import resolve_runtime_config

from .runners import _runner_for


def make_web_reasoning_summary_completion(
    summary_config: ReasoningSummaryConfig,
    fallback_provider: str | None = None,
) -> Callable[[SummaryRequest], str]:
    """Build a sync completion callable backed by the web API runners."""
    if not summary_config.model:
        raise ValueError("No reasoning summary model configured")

    provider = summary_config.provider or fallback_provider
    api_type = resolve_api_type(None, provider, summary_config.model)
    base_url, api_key, model = resolve_runtime_config(
        cli_model=summary_config.model,
        cli_provider=provider,
        cli_api_type=api_type,
    )
    if summary_config.endpoint:
        base_url = summary_config.endpoint
    if summary_config.api_key:
        api_key = summary_config.api_key

    from ..config import WebServerConfig

    runner = _runner_for(api_type)
    web_config = WebServerConfig(
        provider=provider,
        model=model,
        api_type=api_type,
        no_tools=True,
        verbose=False,
    )

    async def _one_call(request: SummaryRequest) -> str:
        client = runner.create_client(base_url, api_key)
        messages = [
            {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
            {"role": "user", "content": request.prompt},
        ]
        kwargs = runner.build_call_kwargs(
            model,
            messages,
            [],
            web_config,
            request.max_tokens,
            None,
            None,
        )
        kwargs.pop("tools", None)
        kwargs.pop("tool_choice", None)
        for body in (kwargs, kwargs.get("extra_body", {})):
            body.pop("enable_code_interpreter", None)
            body.pop("enable_search", None)
            body.pop("enable_web_extractor", None)
        acc = runner.accumulator()

        async def _consume() -> str:
            async for _event in runner.stream_turn_events(client, kwargs, acc):
                pass
            return acc.full_content()

        return await asyncio.wait_for(_consume(), timeout=request.timeout)

    def complete(request: SummaryRequest) -> str:
        return asyncio.run(_one_call(request))

    return complete


__all__ = ["make_web_reasoning_summary_completion"]
