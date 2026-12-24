"""Cost estimation for the Anthropic (Claude) provider.

Rates source
------------
The per-1M-token rates below were taken from the official Claude Platform
pricing page (https://platform.claude.com/docs/en/about-claude/pricing)
and apply as of the verification date (2026-12-22).  Anthropic adjusts
figures frequently, so cross-check that page before relying on them.

Claude Haiku 5.5 charges a higher rate for the whole request when the
prompt exceeds 100,000 tokens (including cached tokens). Other configured
models use the same rates throughout their 1M-token context window.

Prompt caching
--------------
Anthropic applies prompt caching: cached input tokens (cache reads / hits)
are billed at a fraction of the base input rate that depends on the model:
0.05x for Opus 5.6/5.5 ($0.20/1M) and Sonnet 5.6/5.5 ($0.10/1M), 0.025x for
Fable 5.2 / Mythos 5.2 ($0.20/1M), and 0.1x for the other models (Haiku
5.5: $0.01/1M).  There is no peak-hour surcharge.
"""

#: Per-1M-token rates (USD) keyed by model name:
#: ``(input cache miss, input cache hit, output)``.
#:
#: Anthropic applies prompt caching: cached input tokens (cache reads) are
#: billed at the model's cache-hit rate (see the module docstring for the
#: per-model multipliers).
_MODEL_RATES: dict[str, tuple[float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.01, 0.50),
    "claude-fable-5-2": (8.00, 0.20, 40.00),
    "claude-mythos-5-2": (8.00, 0.20, 40.00),
    "claude-opus-5-6": (4.00, 0.20, 20.00),
    "claude-opus-5-5": (4.00, 0.20, 20.00),
    "claude-sonnet-5-6": (2.00, 0.10, 10.00),
    "claude-sonnet-5-5": (2.00, 0.10, 10.00),
}


def get_cost(
    model: str,
    input: int,
    output: int,
    cached: int,
    is_reference: bool = False,
) -> str:
    """Estimate the monetary cost of a request in dollars.

    Args:
        model: The model name used for the request.
        input: The number of input tokens.
        output: The number of output tokens.
        cached: The number of cached input tokens (cache reads).
        is_reference: Marks the request as a reference request (e.g. tokens
            from attached reference documents).  Passed through for future
            reference-token billing; currently the estimate is unchanged.

    Returns:
        The estimated cost formatted as a dollar string with six decimal
        digits (e.g. ``\"12.000000$\"``), or ``\"N/A\"`` for an unknown model.
    """
    rates = _MODEL_RATES.get(model)
    if rates is None:
        return "N/A"
    if model == "claude-haiku-5-5" and input > 100_000:
        rates = (0.50, 0.05, 2.50)
    input_miss, input_hit, output_rate = rates
    cost = ((input - cached) * input_miss + cached * input_hit + output * output_rate) / 1_000_000
    return f"{cost:.6f}$"
