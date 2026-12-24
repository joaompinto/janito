"""
Tests for the Provider / ProviderRegistry classes (janito.providers.models /
janito.providers.registry).

Covers typed accessors, case-insensitive lookup, the whitespace distinction
between ``get`` (no strip, mirrors get_provider_config) and ``canonical_name``
(strips), runtime mutation of ``janito.providers._PROVIDER_CONFIGS``, and
validation errors.
"""

import sys
from pathlib import Path

# Add the repo root to sys.path to allow importing the package directly.
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest

import janito.config_dir as config_dir_mod
import janito.providers as pvd
import janito.providers.costing as pc
import janito.providers.validation as pv
from janito.providers.costing import format_cost, get_provider_cost
from janito.providers.models import Provider
from janito.providers.registry import ProviderRegistry, get_provider

if pytest is not None:

    def test_provider_typed_accessors():
        p = Provider("alibaba")
        assert p.name == "alibaba"
        assert p.default_model() == "qwen4-max"
        # The default model (qwen4-max) declares configurable reasoning
        # levels (low/high/xhigh) with high as the built-in
        # default (see test_provider_config).
        assert p.model_config().get("default_reasoning_effort") == "high"
        assert p.model_config().get("thinking", False) is True
        assert p.model_config().get("supported_api_types") == [
            "Completions",
            "Responses",
            "DashScope",
        ]
        assert p.model_config().get("default_api_type") == "Responses"
        assert p.is_custom is False

    def test_openai_default_model():
        provider = Provider("openai")
        assert provider.default_model() == "gpt-6.2-sol"
        assert provider.model_config().data is provider.model_config("gpt-6.2-sol").data

    def test_provider_custom():
        p = Provider("custom")
        assert p.is_custom is True
        assert p.default_model() is None
        assert p.model_config().get("max_input_tokens") is None

    def test_provider_unknown_raises():
        with pytest.raises(ValueError):
            Provider("bogus")

    def test_provider_endpoint_for():
        p = Provider("anthropic")
        assert p.endpoint_for("Completions") == "https://api.anthropic.com/v1/"
        assert p.endpoint_for("Anthropic") == "https://api.anthropic.com"
        # Multi-entry map: an absent API type falls back to the built-in endpoint.
        assert p.endpoint_for("Responses") == "https://api.anthropic.com/v1/"

    def test_registry_get_case_insensitive():
        reg = ProviderRegistry()
        assert reg.get("openai").name == "openai"
        assert reg.get("OpenAI").name == "openai"
        # get() does NOT strip whitespace (mirrors get_provider_config).
        assert reg.get("  MiniMax ") is None
        assert reg.get("bogus") is None
        assert reg.get("") is None

    def test_registry_canonical_name_strips():
        reg = ProviderRegistry()
        assert reg.canonical_name("  MiniMax ") == "minimax"
        assert reg.canonical_name("  ") is None
        assert reg.canonical_name(None) is None

    def test_registry_require():
        reg = ProviderRegistry()
        assert reg.require("OpenAI").name == "openai"
        with pytest.raises(ValueError) as exc:
            reg.require("bogus")
        assert "Supported providers" in str(exc.value)
        for name in pv.list_supported_providers():
            assert name in str(exc.value)

    def test_registry_names():
        reg = ProviderRegistry()
        assert reg.names() == pv.list_supported_providers()

    def test_registry_reflects_runtime_mutations():
        """The registry holds a reference (never a copy) to _PROVIDER_CONFIGS,
        so injecting/restoring a provider is visible to every lookup."""
        reg = ProviderRegistry()
        original = dict(pvd._PROVIDER_CONFIGS)
        pvd._PROVIDER_CONFIGS["fake-provider"] = {
            "default_model": "fake-model",
            "endpoint": None,
            "models": {
                "fake-model": {
                    "supported_api_types": ["Completions"],
                    "max_input_tokens": None,
                    "max_output_tokens": None,
                }
            },
        }
        try:
            assert reg.get("fake-provider") is not None
            assert reg.get("fake-provider").default_model() == "fake-model"
            assert reg.canonical_name("Fake-Provider") == "fake-provider"
            assert "fake-provider" in reg.names()
        finally:
            pvd._PROVIDER_CONFIGS.clear()
            pvd._PROVIDER_CONFIGS.update(original)
        assert reg.get("fake-provider") is None

    def test_registry_requires_reference():
        reg = ProviderRegistry()
        assert reg.requires is pvd.REQUIRES_BY_API_TYPE

    def test_module_functions_agree_with_registry():
        """The typed accessors behave identically through get_provider and the
        registry / class API."""
        reg = ProviderRegistry()
        assert get_provider("minimax").info == reg.get("minimax").info
        assert get_provider("minimax").info["endpoint"] == reg.get("minimax").info["endpoint"]
        assert get_provider("openai").default_model() == reg.get("openai").default_model()
        assert get_provider("deepseek").model_config().get("thinking", False) == reg.get("deepseek").model_config().get(
            "thinking", False
        )
        assert get_provider("anthropic").model_config().get("default_api_type") == reg.get(
            "anthropic"
        ).model_config().get("default_api_type")
        assert pv.list_supported_providers() == reg.names()
        assert pv.validate_provider_name("OpenAI") == reg.require("OpenAI").name
        assert pv.canonical_provider_name("  MiniMax ") == reg.canonical_name("  MiniMax ")

    def test_stateless_mode_override_honored(monkeypatch, tmp_path):
        """The effective stateless mode honors a model-scoped config override.

        Provider.model_config().get("stateless_mode", False) returns the built-in default only (the
        provider layer never imports the config layer, issue #110); the
        override is applied by the effective resolution point in
        llm_clients.openai.responses_state.
        """
        import janito.config_store as gc
        from janito.llm_clients.openai.responses_state import stateless_mode

        monkeypatch.setattr(config_dir_mod, "_config_dir", tmp_path)
        gc.set_config_value("openai.models.gpt-6.2-sol.stateless-mode", True)
        assert Provider("openai").model_config().get("stateless_mode", False) is False
        assert stateless_mode("openai", None) is True
        assert get_provider("openai").model_config().get("stateless_mode", False) is False

    def test_get_provider_cost():
        """get_provider_cost() delegates to the provider's cost module and
        renders the estimate with the adaptive magnitude-aware format."""
        from datetime import datetime, timezone

        # Weekday (Monday 2026-08-17 in Beijing Time) off-peak (12:00 UTC)
        # and peak (08:00 UTC) request times: the peak/off-peak split only
        # applies on weekdays.
        off_peak = datetime(2026, 8, 17, 12, 0, tzinfo=timezone.utc)
        peak = datetime(2026, 8, 17, 8, 0, tzinfo=timezone.utc)
        # Weekend (Saturday 2026-08-22 in Beijing Time) request time inside
        # the weekday peak window: weekends charge the off-peak rate all day.
        weekend_peak = datetime(2026, 8, 22, 8, 0, tzinfo=timezone.utc)
        # DeepSeek ships a cost module: Flash at $0.15 / $0.003 (cache
        # hit) / $0.60 output per 1M tokens (off-peak); the estimate is
        # rendered with the adaptive format plus the applied rate band.
        assert (
            get_provider_cost(
                "deepseek",
                "deepseek-flash",
                1_000_000,
                1_000_000,
                0,
                now=off_peak,
            )
            == "75.0\xa2 (off-peak)"
        )
        # Cached input tokens are billed at the cache-hit rate.
        assert (
            get_provider_cost(
                "deepseek",
                "deepseek-flash",
                1_000_000,
                1_000_000,
                500_000,
                now=off_peak,
            )
            == "67.7\xa2 (off-peak)"
        )
        # Case-insensitive provider lookup (V4-Pro at $0.66 / $1.98).
        assert (
            get_provider_cost("DeepSeek", "deepseek-v4-pro", 1_000_000, 1_000_000, 0, now=off_peak) == "2.6$ (off-peak)"
        )
        # Peak-hour requests are billed at exactly double the off-peak rates.
        assert (
            get_provider_cost(
                "deepseek",
                "deepseek-flash",
                1_000_000,
                1_000_000,
                0,
                now=peak,
            )
            == "1.5$ (peak)"
        )
        # Weekend requests are billed at the off-peak rate all day, even at
        # what would be a weekday peak hour (08:00 UTC).
        assert (
            get_provider_cost(
                "deepseek",
                "deepseek-flash",
                1_000_000,
                1_000_000,
                0,
                now=weekend_peak,
            )
            == "75.0\xa2 (off-peak)"
        )
        # Alibaba ships a cost module: qwen3.8-max at $2 / $0.25 (implicit
        # cache hit) / $6 output per 1M tokens.
        assert get_provider_cost("alibaba", "qwen3.8-max", 1_000_000, 1_000_000, 0) == "8.0$"
        # Cached input tokens are billed at the implicit cache-hit rate.
        assert get_provider_cost("alibaba", "qwen3.8-max", 1_000_000, 1_000_000, 500_000) == "7.1$"
        # qwen3.8-flash at $0.15 / $0.016 (implicit cache hit) / $0.47
        # output per 1M tokens.
        assert get_provider_cost("alibaba", "qwen3.8-flash", 1_000_000, 1_000_000, 0) == "62.0\xa2"
        # Cached input tokens are billed at the implicit cache-hit rate.
        assert get_provider_cost("alibaba", "qwen3.8-flash", 1_000_000, 1_000_000, 500_000) == "55.3\xa2"
        # Moonshot ships a cost module: kimi-k3 at $3.00 / $0.30 (cache
        # hit) / $15.00 output per 1M tokens.
        assert get_provider_cost("moonshot", "kimi-k3", 1_000_000, 1_000_000, 0) == "18.0$"
        # Cached input tokens are billed at the cache-hit rate.
        assert get_provider_cost("moonshot", "kimi-k3", 1_000_000, 1_000_000, 500_000) == "16.6$"
        # Case-insensitive provider lookup.
        assert get_provider_cost("Moonshot", "kimi-k3", 1_000_000, 1_000_000, 0) == "18.0$"
        # Google ships a cost module: gemini-3.8-flash at $0.75 / $0.075
        # (context cache read, promo through 2026-12-31) / $3.75 output per
        # 1M tokens.
        assert get_provider_cost("google", "gemini-3.8-flash", 1_000_000, 1_000_000, 0) == "4.5$"
        # Cached input tokens are billed at the context cache read rate.
        assert get_provider_cost("google", "gemini-3.8-flash", 1_000_000, 1_000_000, 500_000) == "4.2$"
        # Case-insensitive provider lookup.
        assert get_provider_cost("Google", "gemini-3.8-flash", 1_000_000, 1_000_000, 0) == "4.5$"
        # Gemini 4 Carbon at $4.00 / $0.20 (cache read) / $20.00 output.
        assert get_provider_cost("google", "gemini-4-carbon", 1_000_000, 1_000_000, 0) == "24.0$"
        # The deprecated argon alias bills at Carbon rates.
        assert get_provider_cost("google", "gemini-4-argon", 1_000_000, 1_000_000, 0) == "24.0$"
        # Gemini Helium at $1.50 / $0.075 (cache read) / $7.50 output.
        assert get_provider_cost("google", "gemini-helium", 1_000_000, 1_000_000, 0) == "9.0$"
        # Z.ai ships a cost module: glm-5.3 at $1.40 / $0.26 (cache hit) /
        # $4.40 output per 1M tokens.
        assert get_provider_cost("zai", "glm-5.3", 1_000_000, 1_000_000, 0) == "5.8$"
        # Cached input tokens are billed at the cache-hit rate.
        assert get_provider_cost("zai", "glm-5.3", 1_000_000, 1_000_000, 500_000) == "5.2$"
        # Case-insensitive provider lookup.
        assert get_provider_cost("Zai", "glm-5.3", 1_000_000, 1_000_000, 0) == "5.8$"
        # GLM-5.3-Flash (default) at the current list price: $0.15 /
        # $0.03 (cache hit) / $0.50 output per 1M tokens.
        assert get_provider_cost("zai", "glm-5.3-flash", 1_000_000, 1_000_000, 0) == "65.0\xa2"
        # Cached input tokens are billed at the cache-hit rate.
        assert get_provider_cost("zai", "glm-5.3-flash", 1_000_000, 1_000_000, 500_000) == "59.0\xa2"
        # GLM-5.4 shares the GLM-5.3 flagship rates.
        assert get_provider_cost("zai", "glm-5.4", 1_000_000, 1_000_000, 0) == "5.8$"
        # Xiaomi ships a cost module.  Flash keeps the V2.5 rates: $0.14 /
        # $0.0028 (cache hit) / $0.28 output per 1M tokens; Pro and the
        # UltraSpeed variant bill at higher flagship rates.
        assert get_provider_cost("xiaomi", "mimo-v2.6-flash", 1_000_000, 1_000_000, 0) == "42.0\xa2"
        # Cached input tokens are billed at the cache-hit rate.
        assert get_provider_cost("xiaomi", "mimo-v2.6-flash", 1_000_000, 1_000_000, 500_000) == "35.1\xa2"
        # Case-insensitive provider lookup.
        assert get_provider_cost("Xiaomi", "mimo-v2.6-flash", 1_000_000, 1_000_000, 0) == "42.0\xa2"
        # Pro: 1M * $0.435 + 1M * $0.87 = 1.305 -> 1.3$; with half the
        # input cached: 500k * $0.435 + 500k * $0.0036 + 1M * $0.87 = 1.0893
        # -> 1.1$.
        assert get_provider_cost("xiaomi", "mimo-v2.6-pro", 1_000_000, 1_000_000, 0) == "1.3$"
        assert get_provider_cost("xiaomi", "mimo-v2.6-pro", 1_000_000, 1_000_000, 500_000) == "1.1$"
        # UltraSpeed: 1M * $4.35 + 1M * $8.7 = 13.05 -> 13.1$; with half the
        # input cached: 500k * $4.35 + 500k * $0.036 + 1M * $8.7 = 10.893
        # -> 10.9$.
        assert get_provider_cost("xiaomi", "mimo-v2.6-pro-ultraspeed", 1_000_000, 1_000_000, 0) == "13.1$"
        assert get_provider_cost("xiaomi", "mimo-v2.6-pro-ultraspeed", 1_000_000, 1_000_000, 500_000) == "10.9$"
        # OpenAI ships a cost module: gpt-6-luna at $0.10 / $0.01 (cache
        # read) / $0.50 output per 1M tokens.  Standard request
        # (input <= 272K): 100k * $0.10 + 1M * $0.50 = 0.51 -> 51.0¢.
        assert get_provider_cost("openai", "gpt-6-luna", 100_000, 1_000_000, 0) == "51.0\xa2"
        # Cached input tokens are billed at the cache-read rate:
        # 60k * $0.10 + 40k * $0.01 + 1M * $0.50 = 0.5064 -> 50.6¢.
        assert get_provider_cost("openai", "gpt-6-luna", 100_000, 1_000_000, 40_000) == "50.6\xa2"
        # High-context prompts (> 272K input tokens) bill the whole request
        # at 2x input ($0.20) and 1.5x output ($0.75):
        # 300k * $0.20 + 1M * $0.75 = 0.81 -> 81.0¢.
        assert get_provider_cost("openai", "gpt-6-luna", 300_000, 1_000_000, 0) == "81.0\xa2"
        # The GPT-6 family also covers Sol:
        # sol: 100k * $2.00 + 1M * $10.00 = 10.20 -> 10.2$.
        assert get_provider_cost("openai", "gpt-6-sol", 100_000, 1_000_000, 0) == "10.2$"
        # xAI ships a cost module: grok-4.6 at $2.00 / $0.50 (cache hit) /
        # $6.00 output per 1M tokens.  Standard request (input <= 200K):
        # 100k * $2.00 + 1M * $6.00 = 6.20 -> 6.2$.
        assert get_provider_cost("xai", "grok-4.6", 100_000, 1_000_000, 0) == "6.2$"
        # Cached input tokens are billed at the cache-hit rate.
        assert get_provider_cost("xai", "grok-4.6", 100_000, 1_000_000, 40_000) == "6.1$"
        # Long-context prompts (> 200K input tokens) bill the whole request
        # at 2x input ($4.00) and 2x output ($12.00):
        # 300k * $4.00 + 1M * $12.00 = 13.20 -> 13.2$.
        assert get_provider_cost("xai", "grok-4.6", 300_000, 1_000_000, 0) == "13.2$"
        # Case-insensitive provider lookup.
        assert get_provider_cost("Xai", "grok-4.6", 100_000, 1_000_000, 0) == "6.2$"
        # Meta ships a cost module: muse-spark-1.3 at $1.25 / $0.15 (cache
        # hit) / $4.25 output per 1M tokens.  Standard request:
        # 100k * $1.25 + 1M * $4.25 = 4.375 -> 4.4$.
        assert get_provider_cost("meta", "muse-spark-1.3", 100_000, 1_000_000, 0) == "4.4$"
        # Cached input tokens are billed at the cache-hit rate:
        # 60k * $1.25 + 40k * $0.15 + 1M * $4.25 = 4.335 -> 4.3$.
        assert get_provider_cost("meta", "muse-spark-1.3", 100_000, 1_000_000, 40_000) == "4.3$"
        # Case-insensitive provider lookup.
        assert get_provider_cost("Meta", "muse-spark-1.3", 100_000, 1_000_000, 0) == "4.4$"
        # Meta's cheap tier (Muse Ember 1.1) bills at $0.07 / $0.002 (cache
        # hit) / $0.35 per 1M tokens: 100k * $0.07 + 1M * $0.35 = 0.357 ->
        # 35.7¢ (the adaptive format re-renders it).  Contributor mode was
        # removed from Model API on 2026-12-16.
        assert get_provider_cost("meta", "muse-ember-1.1", 100_000, 1_000_000, 0) == "35.7¢"
        # Anthropic ships a cost module: claude-sonnet-5-6 at $2 / $0.10 (cache
        # hit, 0.05x) / $10 output per 1M tokens.
        assert get_provider_cost("anthropic", "claude-sonnet-5-6", 1_000_000, 1_000_000, 0) == "12.0$"
        # Cached input tokens are billed at the cache-hit rate.
        assert get_provider_cost("anthropic", "claude-sonnet-5-6", 1_000_000, 1_000_000, 500_000) == "11.1$"
        # Case-insensitive provider lookup.
        assert get_provider_cost("Anthropic", "claude-sonnet-5-6", 1_000_000, 1_000_000, 0) == "12.0$"
        # claude-sonnet-5-5 shares the Sonnet 5.6 pricing.
        assert get_provider_cost("anthropic", "claude-sonnet-5-5", 1_000_000, 1_000_000, 0) == "12.0$"
        # claude-opus-5-6 at $4 / $0.20 (cache hit, 0.05x) / $20 output per 1M tokens.
        assert get_provider_cost("anthropic", "claude-opus-5-6", 1_000_000, 1_000_000, 0) == "24.0$"
        # claude-opus-5-5 shares the Opus 5.6 pricing.
        assert get_provider_cost("anthropic", "claude-opus-5-5", 1_000_000, 1_000_000, 0) == "24.0$"
        # claude-fable-5-2 at $8 / $0.20 (cache hit, 0.025x) / $40 output per 1M tokens.
        assert get_provider_cost("anthropic", "claude-fable-5-2", 1_000_000, 1_000_000, 0) == "48.0$"
        # claude-mythos-5-2 shares Fable 5.2 pricing.
        assert get_provider_cost("anthropic", "claude-mythos-5-2", 1_000_000, 1_000_000, 0) == "48.0$"
        # Unknown models within the provider fall back to "N/A".
        assert get_provider_cost("deepseek", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("alibaba", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("google", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("moonshot", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("openai", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("xiaomi", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("zai", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("xai", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("meta", "bogus-model", 1000, 500, 100) == "N/A"
        assert get_provider_cost("anthropic", "bogus-model", 1000, 500, 100) == "N/A"
        # Unknown providers fall back to "N/A".
        assert get_provider_cost("bogus", "model", 1000, 500, 100) == "N/A"

    def test_format_cost_adaptive():
        """_format_cost renders each magnitude band with the adaptive format."""
        assert format_cost(0.0001234) == "0.012\xa2"  # < 1 cent: 0.abc\xa2
        assert format_cost(0.005) == "0.500\xa2"
        assert format_cost(0.01) == "1.0\xa2"  # >= 1 cent: X.a\xa2
        assert format_cost(0.88) == "88.0\xa2"
        assert format_cost(0.999) == "99.9\xa2"
        assert format_cost(1.0) == "1.0$"  # >= 1$: X.a$
        assert format_cost(12.345) == "12.3$"
        assert format_cost(99.9) == "99.9$"
        assert format_cost(100.0) == "100$"  # >= 100$: X$
        assert format_cost(123.456) == "123$"

    def test_format_cost_rounding_boundary_promotion():
        """Values that round across a unit boundary promote to the next unit."""
        # 0.9999 cents rounds to a full cent -> 1.0\xa2 (never 1.000\xa2).
        assert format_cost(0.009999) == "1.0\xa2"
        # 99.96$ rounds to 100 -> 100$ (never 100.0$).
        assert format_cost(99.96) == "100$"
        assert format_cost(99.99) == "100$"

    def test_adapt_cost_string_preserves_annotation_and_na():
        """_adapt_cost_string re-renders the numeric part and keeps the band."""
        assert pc._adapt_cost_string("0.880000$ (off-peak)") == "88.0\xa2 (off-peak)"
        assert pc._adapt_cost_string("1.760000$ (peak)") == "1.8$ (peak)"
        assert pc._adapt_cost_string("6.250000$") == "6.2$"
        assert pc._adapt_cost_string("N/A") == "N/A"

    def test_provider_get_cost_accepts_is_reference():
        """Every provider's get_cost() accepts the is_reference parameter."""
        from datetime import datetime, timezone

        from janito.providers.alibaba.cost import get_cost as alibaba_get_cost
        from janito.providers.anthropic.cost import get_cost as anthropic_get_cost
        from janito.providers.deepseek.cost import get_cost as deepseek_get_cost
        from janito.providers.google.cost import get_cost as google_get_cost
        from janito.providers.minimax.cost import get_cost as minimax_get_cost
        from janito.providers.moonshot.cost import get_cost as moonshot_get_cost
        from janito.providers.openai.cost import get_cost as openai_get_cost
        from janito.providers.xiaomi.cost import get_cost as xiaomi_get_cost
        from janito.providers.zai.cost import get_cost as zai_get_cost

        off_peak = datetime(2026, 8, 16, 12, 0, tzinfo=timezone.utc)
        # Anthropic also ignores is_reference (estimate unchanged).
        # 1M * $2 + 1M * $10 = 12.00.
        assert anthropic_get_cost("claude-sonnet-5-6", 1_000_000, 1_000_000, 0, is_reference=True) == "12.000000$"
        # Alibaba, Google, and MiniMax ignore is_reference (estimate unchanged).
        assert alibaba_get_cost("qwen3.8-max", 1_000_000, 1_000_000, 0, is_reference=True) == "8.000000$"
        assert alibaba_get_cost("qwen3.8-flash", 1_000_000, 1_000_000, 0, is_reference=True) == "0.620000$"
        assert google_get_cost("gemini-3.8-flash", 1_000_000, 1_000_000, 0, is_reference=True) == "4.500000$"
        assert minimax_get_cost("MiniMax-M3", 100_000, 100_000, 0, is_reference=True) == "0.150000$"
        # Moonshot also ignores is_reference (estimate unchanged).
        assert moonshot_get_cost("kimi-k3", 1_000_000, 1_000_000, 0, is_reference=True) == "18.000000$"
        # OpenAI also ignores is_reference (estimate unchanged).
        # 1M input exceeds the 272K high-context threshold, so the whole
        # request is billed at 2x input ($0.20) / 1.5x output ($0.75):
        # 1M * $0.20 + 1M * $0.75 = 0.95.
        assert openai_get_cost("gpt-6-luna", 1_000_000, 1_000_000, 0, is_reference=True) == "0.950000$"
        # Xiaomi also ignores is_reference (estimate unchanged).
        # 1M * $0.14 + 1M * $0.28 = 0.42.
        assert xiaomi_get_cost("mimo-v2.6-flash", 1_000_000, 1_000_000, 0, is_reference=True) == "0.420000$"
        # Z.ai also ignores is_reference (estimate unchanged).
        # 1M * $1.40 + 1M * $4.40 = 5.80.
        assert zai_get_cost("glm-5.3", 1_000_000, 1_000_000, 0, is_reference=True) == "5.800000$"
        # GLM-5.3-Flash: 1M * $0.15 + 1M * $0.50 = 0.65.
        assert zai_get_cost("glm-5.3-flash", 1_000_000, 1_000_000, 0, is_reference=True) == "0.650000$"
        # DeepSeek bills reference requests at the peak rates (double the
        # off-peak: (0.15 + 0.60) * 2 = 1.50) and omits the rate-band suffix.
        assert (
            deepseek_get_cost(
                "deepseek-flash",
                1_000_000,
                1_000_000,
                0,
                now=off_peak,
                is_reference=True,
            )
            == "1.500000$"
        )

    def test_openai_high_context_boundary():
        """Requests at 272K input tokens use standard rates; above use 2x/1.5x."""
        from janito.providers.openai.cost import get_cost as openai_get_cost

        # Exactly 272K input tokens: standard rates (0.10 input, 0.50 output).
        assert openai_get_cost("gpt-6-luna", 272_000, 1_000, 0) == "0.027700$"
        # One token more: the whole request is billed at high-context rates
        # (272001 * 0.20 + 1000 * 0.75) / 1M = 0.055150.
        assert openai_get_cost("gpt-6-luna", 272_001, 1_000, 0) == "0.055150$"

    def test_minimax_cost_standard_and_high_context():
        """MiniMax-M3 uses standard rates <= 512K and 2x rates > 512K."""
        from janito.providers.minimax.cost import get_cost as minimax_get_cost

        # Standard rates (<= 512K tokens): $0.30/1M input, $0.06/1M cached, $1.20/1M output
        # Exactly 512K input tokens: (512,000 * 0.30 + 1,000 * 1.20) / 1M = 0.154800$
        assert minimax_get_cost("MiniMax-M3", 512_000, 1_000, 0) == "0.154800$"
        # With cached input tokens
        # (400,000 * 0.30 + 100,000 * 0.06 + 10,000 * 1.20) / 1M = 0.138000$
        assert minimax_get_cost("MiniMax-M3", 500_000, 10_000, 100_000) == "0.138000$"
        # High-context (> 512K tokens): 2x input ($0.60), 2x cache ($0.12), 2x output ($2.40)
        # (512,001 * 0.60 + 1,000 * 2.40) / 1M = 0.309601$
        assert minimax_get_cost("MiniMax-M3", 512_001, 1_000, 0) == "0.309601$"
        # Unknown model returns "N/A"
        assert minimax_get_cost("unknown-model", 1000, 1000, 0) == "N/A"

    def test_deepseek_reference_uses_peak_rates_without_suffix():
        """DeepSeek reference requests bill at peak rates and drop the band."""
        from datetime import datetime, timezone

        from janito.providers.deepseek.cost import get_cost as deepseek_get_cost

        # 2026-08-16 is a Sunday in Beijing Time: weekends normally bill the
        # off-peak rate all day, but reference requests override that and
        # still bill at the peak (double) rates without a rate-band suffix.
        off_peak = datetime(2026, 8, 16, 12, 0, tzinfo=timezone.utc)
        peak = datetime(2026, 8, 16, 8, 0, tzinfo=timezone.utc)
        # Off-peak reference request: billed as peak (double), no suffix.
        assert (
            deepseek_get_cost(
                "deepseek-flash",
                1_000_000,
                1_000_000,
                0,
                now=off_peak,
                is_reference=True,
            )
            == "1.500000$"
        )
        # Peak reference request: same cost, still no suffix.
        assert (
            deepseek_get_cost(
                "deepseek-flash",
                1_000_000,
                1_000_000,
                0,
                now=peak,
                is_reference=True,
            )
            == "1.500000$"
        )
        # Cached input tokens still bill at the cache-hit rate (peak double):
        # (0.5M * 0.15 + 0.5M * 0.003 + 1M * 0.60) / 1M * 2 = 1.353.
        assert (
            deepseek_get_cost(
                "deepseek-flash",
                1_000_000,
                1_000_000,
                500_000,
                now=off_peak,
                is_reference=True,
            )
            == "1.353000$"
        )

    def test_deepseek_weekend_off_peak_all_day():
        """DeepSeek bills the off-peak rate all day on weekends (Beijing Time)."""
        from datetime import datetime, timezone

        from janito.providers.deepseek.cost import get_cost as deepseek_get_cost

        # Weekday (Monday 2026-08-17 in Beijing Time): the peak/off-peak
        # split remains in effect.
        mon_off_peak = datetime(2026, 8, 17, 12, 0, tzinfo=timezone.utc)
        mon_peak = datetime(2026, 8, 17, 8, 0, tzinfo=timezone.utc)
        # Weekend (Saturday 2026-08-22 / Sunday 2026-08-16 in Beijing Time):
        # 08:00 UTC is inside the weekday peak window; 12:00 UTC is off-peak.
        sat_peak = datetime(2026, 8, 22, 8, 0, tzinfo=timezone.utc)
        sat_off_peak = datetime(2026, 8, 22, 12, 0, tzinfo=timezone.utc)
        sun_peak = datetime(2026, 8, 16, 8, 0, tzinfo=timezone.utc)
        # Weekday: off-peak hour stays off-peak, peak hour stays peak (2x).
        assert deepseek_get_cost("deepseek-flash", 1_000_000, 1_000_000, 0, now=mon_off_peak) == "0.750000$ (off-peak)"
        assert deepseek_get_cost("deepseek-flash", 1_000_000, 1_000_000, 0, now=mon_peak) == "1.500000$ (peak)"
        # Weekend: uniform off-peak rate for the whole day, including what
        # would be a weekday peak hour (08:00 UTC).
        assert deepseek_get_cost("deepseek-flash", 1_000_000, 1_000_000, 0, now=sat_peak) == "0.750000$ (off-peak)"
        assert deepseek_get_cost("deepseek-flash", 1_000_000, 1_000_000, 0, now=sat_off_peak) == "0.750000$ (off-peak)"
        assert deepseek_get_cost("deepseek-flash", 1_000_000, 1_000_000, 0, now=sun_peak) == "0.750000$ (off-peak)"
        # Reference requests still bill at the peak rates on weekends and
        # drop the rate-band suffix.
        assert (
            deepseek_get_cost(
                "deepseek-flash",
                1_000_000,
                1_000_000,
                0,
                now=sat_peak,
                is_reference=True,
            )
            == "1.500000$"
        )

    def test_get_provider_cost_forwards_is_reference(monkeypatch):
        """get_provider_cost() forwards is_reference to the provider's get_cost."""
        captured = {}

        def fake_get_cost(model, input, output, cached, now=None, is_reference=False):
            captured["is_reference"] = is_reference
            return "0.000000$"

        monkeypatch.setattr("janito.providers.deepseek.cost.get_cost", fake_get_cost)
        get_provider_cost("deepseek", "deepseek-flash", 1000, 500, 100, is_reference=True)
        assert captured["is_reference"] is True
        # The parameter defaults to False.
        get_provider_cost("deepseek", "deepseek-flash", 1000, 500, 100)
        assert captured["is_reference"] is False

else:  # pragma: no cover - fallback runner without pytest

    def _main():
        for name, fn in sorted(globals().items()):
            if name.startswith("test_") and callable(fn):
                fn()
                print(f"OK {name}")

    if __name__ == "__main__":
        _main()
