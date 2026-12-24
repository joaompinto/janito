"""Built-in configuration for the Google (Gemini) provider.

``PROVIDER_CONFIG`` is the config entry for ``google``.  See
:mod:`janito.providers.template.config` for the full reference of every
CONFIG option.

Model lineup verified against https://ai.google.dev/gemini-api/docs/models
and the thinking-level reference on 2026-12-22.  ``gemini-4-argon`` was
deprecated on 2026-12-15 (requests auto-route to ``gemini-4-carbon`` at
Carbon rates) and ``gemini-3.7-flash`` auto-routes to ``gemini-3.8-flash``;
neither is offered as a built-in model any more.

The Gemini models can be accessed two ways:

- through Google's OpenAI-compatibility layer (see
  https://ai.google.dev/gemini-api/docs/openai): the OpenAI SDK is pointed
  at ``https://generativelanguage.googleapis.com/v1beta/openai/`` with a
  Gemini API key from Google AI Studio (``GEMINI_API_KEY``), so the provider
  talks to Gemini through the standard Chat Completions API
  (``"Completions"`` API type, the built-in default);
- through the **native** Gemini API (``"Gemini"`` API type): the optional
  ``google-genai`` package talks directly to the Gemini API
  (``https://generativelanguage.googleapis.com``) with the same API key.
  The native type is selectable with ``--set api-type=Gemini`` or
  ``--api-type Gemini``; it requires the optional ``google-genai`` package
  (see ``REQUIRES_BY_API_TYPE``).
"""


def _efforts(levels: list[tuple[str, str]]) -> list[dict]:
    return [{"effort": level, "description": desc} for level, desc in levels]


#: thinking_level scale for gemini-4-carbon / gemini-3.8-flash
#: (low/medium/high, default medium).
_MEDIUM_EFFORTS = _efforts(
    [
        ("low", "Lighter reasoning for fast responses"),
        ("medium", "Standard reasoning depth"),
        ("high", "Deep reasoning for complex problems"),
    ]
)

#: thinking_level scale for gemini-4-neon / gemini-4-hydrogen
#: (low/medium/high/xhigh, default high).
_HIGH_EFFORTS = _MEDIUM_EFFORTS + _efforts(
    [
        ("xhigh", "Extra-high reasoning depth for hard multi-step problems"),
    ]
)

#: thinking_level scale for gemini-helium
#: (minimal/low/medium/high/xhigh, default high).
_HELIUM_EFFORTS = _efforts(
    [
        ("minimal", "Near-off thinking for the lowest latency"),
    ]
) + _HIGH_EFFORTS


def _gemini_model(max_output: int, efforts: list[dict], default_effort: str, *, separate_output_budget: bool) -> dict:
    """A Gemini model entry.

    Completions is the built-in default (Google's OpenAI-compatibility
    layer, which works out of the box with the hard `openai` dependency).
    The native Gemini API type is selectable with --set api-type=Gemini /
    --api-type Gemini (it requires the optional `google-genai` package;
    see REQUIRES_BY_API_TYPE).  Gemini models reason by default;
    reasoning_effort maps to the model's thinking_level.
    """
    return {
        "supported_api_types": ["Completions", "Gemini"],
        "default_api_type": "Completions",  # built-in default (the first supported type)
        # Unified 1M-token window (input + thinking + output share it).
        "max_input_tokens": 1048576,  # 1M
        "max_output_tokens": max_output,
        "separate_output_budget": separate_output_budget,
        "default_reasoning_effort": default_effort,
        "supported_reasoning_efforts": efforts,
    }


#: The config entry for the ``google`` provider.
PROVIDER_CONFIG: dict = {
    "default_model": "gemini-3.8-flash",
    # Google's OpenAI-compatible base URL: the OpenAI SDK appends
    # /chat/completions to it.  Only the Chat Completions API is documented
    # by the OpenAI-compatibility layer, so the provider is Completions-only.
    "endpoint": "https://generativelanguage.googleapis.com/v1beta/openai/",
    # Per-API-type endpoints: the OpenAI-compatible Chat Completions URL and
    # the native Gemini API base URL (the google-genai SDK's default, so the
    # native type also works with no base URL at all).  A provider whose dict
    # holds a single entry uses that URL as the default for *any* API type
    # (unless a config endpoint is set); see get_endpoint_for_api_type.
    "endpoint_by_api_type": {
        "Completions": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "Gemini": "https://generativelanguage.googleapis.com",
    },
    # Gemini-flavored API: Google's OpenAI-compatibility layer has
    # provider-specific behaviours that differ from the standard
    # OpenAI-compatible surface.  In particular, the ``enable_thinking``
    # extra-body flag is **not** accepted (Gemini models reason by
    # default and the field does not exist); thinking depth is controlled
    # through the resolved reasoning level (``reasoning_effort``), which
    # the API maps to the model's ``thinking_level``.
    "gemini_flavor": True,
    "models": {
        # Gemini 4 Carbon: strongest reasoning model.  Long decode supports
        # up to 1M output tokens (requires background execution past 64K).
        "gemini-4-carbon": _gemini_model(
            1000000, _MEDIUM_EFFORTS, "medium", separate_output_budget=False
        ),
        # Gemini 4 Neon: frontier intelligence with fast task completion.
        "gemini-4-neon": _gemini_model(
            1000000, _HIGH_EFFORTS, "high", separate_output_budget=False
        ),
        # Gemini Helium: best-in-class intelligence with speed/efficiency
        # for high-volume workloads (five thinking levels).
        "gemini-helium": _gemini_model(
            1000000, _HELIUM_EFFORTS, "high", separate_output_budget=False
        ),
        # Gemini 4 Hydrogen: cutting-edge intelligence for everyday coding
        # and agentic workflows.
        "gemini-4-hydrogen": _gemini_model(
            1000000, _HIGH_EFFORTS, "high", separate_output_budget=False
        ),
        "gemini-3.8-flash": _gemini_model(
            65536, _MEDIUM_EFFORTS, "medium", separate_output_budget=True
        ),
    },
}
