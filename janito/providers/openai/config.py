"""Built-in configuration for the OpenAI provider.

``PROVIDER_CONFIG`` is the config entry for ``openai``.  See
:mod:`janito.providers.template.config` for the full reference of every
CONFIG option.

Model lineup verified against the official pricing/model pages
(https://developers.openai.com/api/docs/pricing) on 2026-12-22.
"""

#: Shared reasoning efforts for the GPT-6 models with the standard scale
#: (low/medium/high, built-in default medium).
_STANDARD_EFFORTS = [
    {
        "effort": "low",
        "description": "Lighter reasoning for fast responses",
    },
    {
        "effort": "medium",
        "description": "Standard reasoning depth",
    },
    {
        "effort": "high",
        "description": "Deep reasoning for complex problems",
    },
]

#: Extended reasoning efforts for the 6.2/6.3 generation (adds xhigh/max;
#: ``none`` is rejected by the API).  Chat Completions may reject ``max``
#: with HTTP 400 (unsupported_value) -- use ``xhigh`` there.
_EXTENDED_EFFORTS = _STANDARD_EFFORTS + [
    {
        "effort": "xhigh",
        "description": "Extra-high reasoning depth for hard agentic problems",
    },
    {
        "effort": "max",
        "description": "Maximum reasoning depth (Responses API; Completions may reject it)",
    },
]

#: Reasoning efforts for gpt-6.1-terra: the standard scale plus ``none``
#: (thinking off) and the extended top end.
_TERRA_EFFORTS = [
    {
        "effort": "none",
        "description": "No reasoning for latency-critical tasks",
    },
] + _EXTENDED_EFFORTS


def _gpt6_model(efforts: list) -> dict:
    """A GPT-6-family model entry: Responses/Completions, server-side
    conversation state, 1,050K context / 128K output, configurable
    reasoning depth (built-in default medium)."""
    return {
        "supported_api_types": [
            "Responses",
            "Completions",
        ],
        "default_api_type": "Responses",  # built-in default (Responses is the default)
        "stateless_mode": False,  # server-side conversation state (previous_response_id)
        "max_input_tokens": 1050000,
        "max_output_tokens": 128000,
        "default_reasoning_effort": "medium",
        "supported_reasoning_efforts": efforts,
    }


#: The config entry for the ``openai`` provider.
PROVIDER_CONFIG: dict = {
    "default_model": "gpt-6.2-sol",
    "endpoint": None,  # Standard OpenAI - no base_url needed
    "models": {
        "gpt-6.3-astra": _gpt6_model(_EXTENDED_EFFORTS),
        "gpt-6.2-sol": _gpt6_model(_EXTENDED_EFFORTS),
        "gpt-6.1-terra": _gpt6_model(_TERRA_EFFORTS),
        "gpt-6.1-sol": _gpt6_model(_STANDARD_EFFORTS),
        "gpt-6-sol": _gpt6_model(_STANDARD_EFFORTS),
        "gpt-6-luna": _gpt6_model(_STANDARD_EFFORTS),
        "gpt-6-astra": _gpt6_model(_STANDARD_EFFORTS),
    },
}
