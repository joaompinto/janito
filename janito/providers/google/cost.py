"""Cost estimation for the Google (Gemini) provider.

Rates source
------------
The per-1M-token rates below were taken from the official Google Gemini
rate card at https://ai.google.dev/gemini-api/docs/pricing and apply as of
the verification date (2026-12-22).  Google adjusts figures frequently, so
cross-check that page before relying on them.

Gemini 4 lineup
---------------
``gemini-4-argon`` was deprecated on 2026-12-15: API requests from existing
projects auto-route to ``gemini-4-carbon`` and are billed at Carbon rates
($4.00 input / $0.20 cache read / $20.00 output per 1M tokens), so the
argon name is kept as an alias at the Carbon rates.  New projects cannot
call it.

Gemini 3.8 Flash promotion
--------------------------
The Flash rates below are the promotional paid-tier rates valid through
2026-12-31 ($0.75 input / $0.075 cache read / $3.75 output per 1M tokens).
Starting 2027-01-01 they double ($1.50 / $0.15 / $7.50); re-check the rate
card after that date.  ``gemini-3.7-flash`` auto-routes to
``gemini-3.8-flash`` and bills at the same rates.

Prompt caching
--------------
Google applies context caching: cached input tokens are billed at the
context cache read rate (5% of the input rate for the Gemini 4 models and
the promotional Flash rate; implicit caching only on Gemini 4).  There is
no peak-hour surcharge.
"""

#: Per-1M-token rates (USD) keyed by model name:
#: ``(input cache miss, input cache hit, output)``.
_MODEL_RATES: dict[str, tuple[float, float, float]] = {
    "gemini-3.8-flash": (0.75, 0.075, 3.75),
    # Legacy alias: auto-routes to gemini-3.8-flash at the same rates.
    "gemini-3.7-flash": (0.75, 0.075, 3.75),
    "gemini-4-carbon": (4.00, 0.20, 20.00),
    "gemini-4-neon": (3.00, 0.15, 15.00),
    "gemini-helium": (1.50, 0.075, 7.50),
    "gemini-4-hydrogen": (1.50, 0.075, 7.50),
    # Deprecated alias: auto-routes to gemini-4-carbon at Carbon rates.
    "gemini-4-argon": (4.00, 0.20, 20.00),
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
        cached: The number of cached input tokens.
        is_reference: Marks the request as a reference request (e.g. tokens
            from attached reference documents).  Passed through for future
            reference-token billing; currently the estimate is unchanged.

    Returns:
        The estimated cost formatted as a dollar string with six decimal
        digits (e.g. ``"4.500000$"``), or ``"N/A"`` for an unknown model.
    """
    rates = _MODEL_RATES.get(model)
    if rates is None:
        return "N/A"
    input_miss, input_hit, output_rate = rates
    cost = ((input - cached) * input_miss + cached * input_hit + output * output_rate) / 1_000_000
    return f"{cost:.6f}$"
