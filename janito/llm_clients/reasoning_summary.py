"""Default isolated summary completion backed by the shared client pipeline.

The reusable core (:mod:`janito.reasoning_summary`) only knows how to buffer
reasoning and call an injected completion function.  For the CLI this module
builds that function from the existing resolved API configuration and
:func:`~janito.llm_clients.factory.create_client` pipeline, with no tools and
no conversation context beyond the summary request itself.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from janito.general_config import resolve_api_type
from janito.reasoning_summary import (
    ReasoningSummaryConfig,
    SUMMARY_SYSTEM_PROMPT,
    SummaryRequest,
)

from .api_config import build_api_config
from .factory import create_client



_NO_TOOL_KEYS = (
    "tools",
    "tool_choice",
    "enable_code_interpreter",
    "enable_search",
    "enable_web_extractor",
)


def _strip_client_tools(client: Any) -> None:
    """Guarantee the summary call carries no tools (including native ones)."""
    original_build = getattr(client, "_build_call_kwargs", None)
    if original_build is None:
        return

    def _build_without_tools(*args, **kwargs):
        call_kwargs = original_build(*args, **kwargs)
        for body in (call_kwargs, call_kwargs.get("extra_body")):
            if isinstance(body, dict):
                for key in _NO_TOOL_KEYS:
                    body.pop(key, None)
        return call_kwargs

    client._build_call_kwargs = _build_without_tools


def make_reasoning_summary_completion(config: ReasoningSummaryConfig) -> Callable[[SummaryRequest], str]:
    """Return a sync ``complete(request)`` callable for the resolved summary config."""
    if not config.model:
        raise ValueError("No reasoning summary model configured")

    api_type = resolve_api_type(None, config.provider, config.model)
    api_config = build_api_config(
        api_type=api_type,
        cli_provider=config.provider,
        cli_model=config.model,
        use_mcp=False,
    )
    overrides: dict = {}
    if config.endpoint:
        overrides["base_url"] = config.endpoint
    if config.api_key:
        overrides["api_key"] = config.api_key
    overrides["max_output_tokens"] = config.max_tokens
    if overrides:
        api_config = replace(api_config, **overrides)

    client = create_client(api_config)
    _strip_client_tools(client)

    def complete(request: SummaryRequest) -> str:
        system = SUMMARY_SYSTEM_PROMPT
        result = client.run_turn(
            request.prompt,
            verbose=False,
            previous_messages=[{"role": "system", "content": system}],
            instructions=system,
            tools=[],
        )
        content = getattr(result, "content", result)
        return str(content or "")

    return complete


__all__ = ["make_reasoning_summary_completion"]
