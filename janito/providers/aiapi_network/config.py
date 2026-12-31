"""Built-in configuration for the AI API (aiapi.network) provider.

``PROVIDER_CONFIG`` is the config entry for ``aiapi-network``.  AI API is an
aggregator: it serves models from many labs behind a single OpenAI-compatible
endpoint, and the list changes often.  Like ``openrouter`` it therefore uses
the ``custom`` placeholder as its default model: the user picks a model
explicitly (``--model`` or ``providers.aiapi-network.model`` in config.json)
and any model name is accepted.

See :mod:`janito.providers.openrouter.config` for how the placeholder works
and :mod:`janito.providers.template.config` for the full reference of every
CONFIG option.
"""

#: The built-in endpoint, also used to recognise the provider's SDK clients.
ENDPOINT = "https://api.aiapi.network/v1"

#: The config entry for the ``aiapi-network`` provider.
PROVIDER_CONFIG: dict = {
    # The "custom" placeholder: not a real model name.
    "default_model": "custom",
    "endpoint": ENDPOINT,
    "models": {
        "custom": {
            "supported_api_types": ["Completions"],
            "default_api_type": "Completions",
        },
    },
}
