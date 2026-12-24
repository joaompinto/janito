import asyncio

import pytest

from janito.web.backend.agent import loop
from janito.web.backend.agent.context import DEFAULT_OUTPUT_TOKENS, RequestContext, request_context_for
from janito.web.backend.config import WebServerConfig
from janito.web.backend.events import DoneEvent, ErrorEvent, TokenEvent, ToolResultEvent, WaitingEvent


class ContextError(RuntimeError):
    status_code = 400


@pytest.fixture
def run_chat(monkeypatch):
    monkeypatch.setattr(loop, "resolve_runtime_config", lambda **_: ("https://example.com", "key", "proxy-model"))
    monkeypatch.setattr(loop, "_create_agent_client", lambda *_: object())
    monkeypatch.setattr(loop, "_record_web_turn", lambda *_: None)

    def run(messages, stream, *, window=None, output=100_000, tools=()):
        def request_context(provider, model, max_output, turn_start):
            return RequestContext(window, max_output, turn_start)

        monkeypatch.setattr(loop, "request_context_for", request_context)
        monkeypatch.setattr(loop, "_resolve_turn_config", lambda *_: (output, None, None))
        monkeypatch.setattr(loop, "_stream_turn", stream)

        async def collect():
            config = WebServerConfig(provider="custom", api_type="Completions")
            return [
                event
                async for event in loop.stream_prompt("Continue", messages, config, tools=list(tools), use_mcp=False)
            ]

        return asyncio.run(collect())

    return run


def test_litellm_rejection_shrinks_output_without_compacting(run_chat):
    calls = []
    messages = [{"role": "user", "content": "An earlier request"}]

    async def stream(client, runner, kwargs, acc):
        calls.append((kwargs["max_tokens"], list(kwargs["messages"])))
        if len(calls) == 1:
            raise ContextError(
                "litellm.ContextWindowExceededError: This model's maximum context length is 262144 tokens. "
                "However, you requested 100000 output tokens and your prompt contains at least 162145 input tokens."
            )
        yield TokenEvent(content="OK")

    events = run_chat(messages, stream)

    assert [cap for cap, _ in calls] == [100_000, 97_951]
    assert calls[0][1] == calls[1][1]
    assert sum(isinstance(event, WaitingEvent) for event in events) == 1
    assert isinstance(events[-1], DoneEvent)


def test_compaction_preserves_transcript_and_active_prompt(run_chat):
    calls = []
    system = {"role": "system", "content": "Session instructions"}
    previous = {"role": "user", "content": "earlier decisions " * 2_000}
    messages = [system, previous]
    tools = [
        {
            "type": "function",
            "function": {"name": "lookup", "description": "x" * 3_000, "parameters": {"type": "object"}},
        }
    ]

    async def stream(client, runner, kwargs, acc):
        calls.append(kwargs)
        if len(calls) == 1:
            assert "tools" not in kwargs
            assert previous["content"] in kwargs["messages"][-1]["content"]
            acc.full_content = lambda: "Prior decisions"
            yield TokenEvent(content="Prior decisions")
        else:
            yield TokenEvent(content="Continuing")

    events = run_chat(messages, stream, window=12_000, tools=tools)

    assert len(calls) == 2
    assert calls[0]["max_tokens"] <= 4_096
    request = calls[1]["messages"]
    assert request[0] == system
    assert "Prior decisions" in request[1]["content"]
    assert request[2] == {"role": "user", "content": "Continue"}
    assert calls[1]["tools"] == tools
    assert messages[:3] == [system, previous, request[2]]
    assert [event.content for event in events if isinstance(event, TokenEvent)] == ["Continuing"]
    assert isinstance(events[-1], DoneEvent)


@pytest.mark.parametrize("partial_response", [False, True])
def test_recovery_is_bounded_and_does_not_retry_partial_output(run_chat, partial_response):
    calls = []

    async def stream(client, runner, kwargs, acc):
        calls.append(kwargs["max_tokens"])
        if partial_response:
            yield TokenEvent(content="Already streaming")
        raise ContextError("context_length_exceeded")

    events = run_chat([], stream)

    assert len(calls) == (1 if partial_response else 2)
    assert isinstance(events[-1], ErrorEvent)


def test_tool_round_uses_a_fresh_budget_without_replaying_tools(run_chat, monkeypatch):
    calls = []
    executed = []
    messages = []

    async def run_tools(tool_calls, content, history, *args, **kwargs):
        executed.extend(tool_calls)
        history.extend(
            [
                {"role": "assistant", "content": content, "tool_calls": tool_calls},
                {"role": "tool", "tool_call_id": "call-1", "content": "x" * 20_000},
            ]
        )
        yield ToolResultEvent(tool_name="lookup", result="result", tool_call_id="call-1")

    async def stream(client, runner, kwargs, acc):
        calls.append(kwargs["max_tokens"])
        if len(calls) == 1:
            acc.tool_calls_list = lambda: [
                {"id": "call-1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}
            ]
        elif len(calls) == 2:
            raise ContextError("maximum context length is 20000 tokens; prompt contains at least 10000 input tokens")
        else:
            yield TokenEvent(content="Done")

    monkeypatch.setattr(loop, "run_tool_turn", run_tools)
    events = run_chat(messages, stream, window=20_000)

    assert len(executed) == 1
    assert len(calls) == 3
    assert calls[0] > calls[1] > calls[2]
    assert isinstance(events[-1], DoneEvent)


def test_unknown_alias_uses_web_fallback_and_no_assumed_window():
    model = "unknown-proxy-alias"
    assert request_context_for("deepseek", model, DEFAULT_OUTPUT_TOKENS, 0).window is None
    assert loop._resolve_turn_config("deepseek", model)[0] == DEFAULT_OUTPUT_TOKENS


@pytest.mark.parametrize(
    ("model", "expected_output"),
    [("gemini-3.8-flash", 65_536), ("gemini-4-carbon", 46_528)],
)
def test_gemini_budgets_follow_model_limits(model, expected_output):
    context = request_context_for("google", model, 65_536, 0)
    assert context.output_for([], [], reported_input=1_000_000) == expected_output
    assert context.output_for([], [], reported_input=1_100_000) <= 0
