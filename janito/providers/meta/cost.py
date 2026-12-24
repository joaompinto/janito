"""Cost estimation for the Meta provider (Meta Model API).

Rates source
------------
The per-1M-token rates below are based on the official Meta Model API
pricing page (https://dev.meta.ai/docs/pricing-rate-limits, last verified
2026-12-22) and apply as of the verification date.  Meta bills
pay-as-you-go per million tokens, with a discounted cached-input read
rate.

Contributor mode removed
------------------------
Contributor mode is no longer available on Model API: the contributor
variants (``muse-spark-1.3-contributor``, ``muse-spark-1.2-contributor``)
were removed on 2026-12-16 and requests to them fail.  Only Standard-mode
rates are declared here:

=================  ============  ==========  ==========
model              input (1M)    cached(1M)  output(1M)
=================  ============  ==========  ==========
muse-spark-1.3     $1.25         $0.15       $4.25
muse-wonder-1.0    $4.00         $0.20       $20.00
muse-ember-1.1     $0.07         $0.002      $0.35
=================  ============  ==========  ==========

Muse Wonder, Muse Spark and Muse Ember 1.1 have no long-context premium:
the same rate applies at any context length.
"""

#: Per-1M-token rates (USD) keyed by model name:
#: ``(input cache miss, input cache hit, output)``.
_MODEL_RATES: dict[str, tuple[float, float, float]] = {
    "muse-spark-1.3": (1.25, 0.15, 4.25),
    "muse-wonder-1.0": (4.00, 0.20, 20.00),
    "muse-ember-1.1": (0.07, 0.002, 0.35),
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
            from attached reference documents). Passed through for future
            reference-token billing; currently the estimate is unchanged.

    Returns:
        The estimated cost formatted as a dollar string with six decimal
        digits (e.g. ``"1.500000$"``, or ``"N/A"`` for an unknown model.
    """
    rates = _MODEL_RATES.get(model)
    if rates is None:
        return "N/A"
    input_miss, input_hit, output_rate = rates
    cost = ((input - cached) * input_miss + cached * input_hit + output * output_rate) / 1_000_000
    return f"{cost:.6f}$"
