"""Web agent API-type support tests.

The web agentic loop (``janito.web.backend.agent.loop.stream_prompt``) used
to be hardcoded to the Chat Completions API.  It now resolves the API type
for the *effective provider* (``--api-type`` > the provider's configured
``api-type`` written by the Settings drawer > the provider's built-in
default) and dispatches to a per-type runner module:

* ``Completions`` -> ``janito.web.backend.agent.completions``
* ``Responses``   -> ``janito.web.backend.agent.responses``
* ``Anthropic``   -> ``janito.web.backend.agent.anthropic``
* ``DashScope``   -> ``janito.web.backend.agent.dashscope``
* ``Gemini``      -> ``janito.web.backend.agent.gemini``

Each runner exposes the same interface (``create_client`` / call-kwargs
builder / stream driver), with the accumulator class coming straight from the
shared ``janito.llm_adapters`` adapters, and keeps the session history in the
portable OpenAI chat format -- each API type converts it to its own wire
format when calling.

These tests pin down:

1. ``runners._runner_for`` dispatches each API type to its runner module;
2. ``WebServerConfig`` carries ``--api-type`` (and reports it in CLI args);
3. the per-type call-kwargs builders (Responses input items + tool
   conversion, Anthropic system/tool conversion, DashScope passthrough);
4. the per-type accumulators fold streamed items into content / reasoning /
   tool calls (OpenAI wire format) / usage;
5. an end-to-end ``stream_prompt`` against a fake Responses client: the
   history stays OpenAI-format, tool-call rounds re-send the converted
   history, and a final ``DoneEvent`` is produced.
"""

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

# Add the repo root to sys.path to allow importing the package directly.
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest

import janito.config_dir as config_dir_mod

try:
    import dashscope  # noqa: F401

    _HAS_DASHSCOPE = True
except ModuleNotFoundError:
    _HAS_DASHSCOPE = False

requires_dashscope = pytest.mark.skipif(not _HAS_DASHSCOPE, reason="dashscope package is not installed")


@pytest.fixture(scope="module", autouse=True)
def clean_config(request):
    """Isolate the config dir in a temp dir so tests never touch the real one."""
    prev_dir = config_dir_mod.get_config_dir()
    tmp = tempfile.mkdtemp(prefix="janito_web_api_types_tests_")
    config_dir_mod.set_config_dir(tmp)

    def restore():
        config_dir_mod.set_config_dir(str(prev_dir))

    request.addfinalizer(restore)


# ---------------------------------------------------------------------------
# Runner dispatch + config plumbing
# ---------------------------------------------------------------------------


def test_loop_dispatches_each_api_type_to_its_runner():
    from janito.llm_adapters.anthropic import accumulator as anthropic_accumulator
    from janito.llm_adapters.anthropic import (
        build_call_kwargs as anthropic_build_call_kwargs,
    )
    from janito.llm_adapters.completions import accumulator as completions_accumulator
    from janito.llm_adapters.dashscope import accumulator as dashscope_accumulator
    from janito.llm_adapters.dashscope import (
        build_call_kwargs as dashscope_build_call_kwargs,
    )
    from janito.llm_adapters.gemini import accumulator as gemini_accumulator
    from janito.llm_adapters.gemini import build_call_kwargs as gemini_build_call_kwargs
    from janito.llm_adapters.responses import accumulator as responses_accumulator
    from janito.llm_adapters.responses import (
        build_call_kwargs as responses_build_call_kwargs,
    )
    from janito.web.backend.agent import runners

    completions = runners._runner_for("Completions")
    assert completions.build_call_kwargs is runners.completions_runner.build_call_kwargs
    assert completions.accumulator is completions_accumulator
    assert completions.create_client is runners.completions_runner.create_client
    assert completions.stream_turn_events is runners.completions_runner.stream_turn_events

    responses = runners._runner_for("Responses")
    assert responses.build_call_kwargs is responses_build_call_kwargs
    assert responses.accumulator is responses_accumulator
    assert responses.create_client is runners.responses_runner.create_client
    assert responses.stream_turn_events is runners.responses_runner.stream_turn_events

    anthropic = runners._runner_for("Anthropic")
    assert anthropic.build_call_kwargs is anthropic_build_call_kwargs
    assert anthropic.accumulator is anthropic_accumulator
    assert anthropic.create_client is runners.anthropic_runner.create_client
    assert anthropic.stream_turn_events is runners.anthropic_runner.stream_turn_events

    dashscope = runners._runner_for("DashScope")
    assert dashscope.build_call_kwargs is dashscope_build_call_kwargs
    assert dashscope.accumulator is dashscope_accumulator
    assert dashscope.create_client is runners.dashscope_runner.create_client
    assert dashscope.stream_turn_events is runners.dashscope_runner.stream_turn_events

    gemini = runners._runner_for("Gemini")
    assert gemini.build_call_kwargs is gemini_build_call_kwargs
    assert gemini.accumulator is gemini_accumulator
    assert gemini.create_client is runners.gemini_runner.create_client
    assert gemini.stream_turn_events is runners.gemini_runner.stream_turn_events

    # Every API type (Completions included) resolves to its own runner module
    # -- the loop never falls back to an inline path.
    with pytest.raises(ValueError):
        runners._runner_for("Bogus")


def test_web_server_config_carries_api_type():
    from janito.cli.parser import create_parser
    from janito.web.backend.config import WebServerConfig

    args = create_parser().parse_args(["--web", "--api-type", "Anthropic"])
    config = WebServerConfig.from_args(args)
    assert config.api_type == "Anthropic"
    assert config.cli_args["api_type"] == "Anthropic"

    args = create_parser().parse_args(["--web"])
    config = WebServerConfig.from_args(args)
    assert config.api_type is None  # follow the provider's configured default


def test_web_server_config_effective_tools_for_resolves_per_api_type():
    """The effective built-in tools are resolved per API type: alibaba's
    qwen3.8-max enables code_interpreter / web_search / web_extractor on the
    Responses API only (the Completions deployment rejects code_interpreter
    with a 400)."""
    from janito.cli.parser import create_parser
    from janito.web.backend.config import WebServerConfig

    args = create_parser().parse_args(["--web", "--provider", "alibaba", "--model", "qwen3.8-max"])
    config = WebServerConfig.from_args(args)

    assert config.effective_tools_for("Responses") == [
        {"type": "code_interpreter"},
        {"type": "web_search"},
        {"type": "web_extractor"},
    ]
    assert config.effective_tools_for("Completions") is None
    assert config.effective_tools_for("DashScope") is None


# ---------------------------------------------------------------------------
# Shared usage helper
# ---------------------------------------------------------------------------


def test_usage_event_from_usage_handles_both_usage_shapes():
    from janito.web.backend.events import UsageEvent, usage_event_from_usage

    # Chat Completions shape
    completions_usage = SimpleNamespace(
        total_tokens=10,
        prompt_tokens=6,
        completion_tokens=4,
        prompt_tokens_details=SimpleNamespace(cached_tokens=2),
    )
    ev = usage_event_from_usage(completions_usage, max_tokens=128)
    assert isinstance(ev, UsageEvent)
    assert (ev.total, ev.last_input, ev.last_output, ev.last_cached, ev.max_tokens) == (
        10,
        6,
        4,
        2,
        128,
    )

    # Responses / DashScope / Anthropic shape
    responses_usage = SimpleNamespace(
        total_tokens=10,
        input_tokens=6,
        output_tokens=4,
        input_tokens_details=SimpleNamespace(cached_tokens=3),
    )
    ev = usage_event_from_usage(responses_usage, max_tokens=64)
    assert (ev.total, ev.last_input, ev.last_output, ev.last_cached, ev.max_tokens) == (
        10,
        6,
        4,
        3,
        64,
    )

    assert usage_event_from_usage(None) is None
