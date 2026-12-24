"""Built-in configuration for the Anthropic provider.

``PROVIDER_CONFIG`` is the config entry for ``anthropic``.  See
:mod:`janito.providers.template.config` for the full reference of every
CONFIG option.
"""


def _claude_1m_model() -> dict:
    """A current Claude model entry: Completions (OpenAI-compatible, the
    built-in default) plus the native Anthropic SDK API type, with the
    full 1M-token context window at standard pricing (Claude 4.6+) and a
    128K output limit."""
    return {
        "supported_api_types": [
            "Completions",
            "Anthropic",  # native Anthropic SDK (requires the `anthropic` package)
        ],
        "default_api_type": "Completions",  # built-in default (the first supported type)
        "max_input_tokens": 1000000,
        "max_output_tokens": 128000,
    }


#: The config entry for the ``anthropic`` provider.  Model lineup verified
#: against https://platform.claude.com/docs/en/about-claude/models/overview
#: on 2026-12-22.
PROVIDER_CONFIG: dict = {
    "default_model": "claude-sonnet-5-6",
    "endpoint": "https://api.anthropic.com/v1/",
    # Per-API-type endpoints: the OpenAI-compatible Chat Completions URL
    # and the native Anthropic SDK base URL. A provider whose dict holds a
    # single entry uses that URL as the default for *any* API type (unless
    # a config endpoint is set); see get_endpoint_for_api_type.
    "endpoint_by_api_type": {
        "Completions": "https://api.anthropic.com/v1/",
        "Anthropic": "https://api.anthropic.com",
    },
    "models": {
        "claude-sonnet-5-6": _claude_1m_model(),
        "claude-opus-5-6": _claude_1m_model(),
        "claude-sonnet-5-5": _claude_1m_model(),
        "claude-opus-5-5": _claude_1m_model(),
        "claude-haiku-5-5": _claude_1m_model(),
        "claude-fable-5-2": _claude_1m_model(),
        "claude-mythos-5-2": _claude_1m_model(),
    },
}
