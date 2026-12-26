"""Web wiring tests for live reasoning summaries (no network)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock


from janito.reasoning_summary import ReasoningSummaryConfig, SummaryUpdate
from janito.web.backend.agent import loop
from janito.web.backend.config import WebServerConfig
from janito.web.backend.events import (
    DoneEvent,
    ReasoningEvent,
    SummaryEvent,
    TokenEvent,
)


def _patch_turn_loop(monkeypatch, stream_events, reasoning_text):
    monkeypatch.setattr(loop, "resolve_runtime_config", lambda **kwargs: (None, "test-key", "test-model"))
    monkeypatch.setattr(loop, "_create_agent_client", lambda *args: object())
    monkeypatch.setattr(loop, "_resolve_turn_config", lambda *args: (1000, False, None))
    monkeypatch.setattr(loop, "resolve_tools", AsyncMock(return_value=[]))
    monkeypatch.setattr(loop, "reset_used_files", lambda: None)
    monkeypatch.setattr(loop, "_record_web_turn", lambda *args: None)

    acc = SimpleNamespace(
        full_content=lambda: "answer",
        reasoning_content=lambda: reasoning_text,
        usage_object=lambda: None,
        tool_calls_list=lambda: [],
    )
    monkeypatch.setattr(loop, "_turn_call_kwargs_and_acc", lambda *args: ({}, acc))

    async def stream_round(*args, **kwargs):
        for event in stream_events:
            yield event

    monkeypatch.setattr(loop, "_stream_turn", stream_round)


def test_stream_prompt_summary_is_emitted_in_addition_to_reasoning(monkeypatch):
    reasoning_text = "abcdef"
    _patch_turn_loop(
        monkeypatch,
        [ReasoningEvent(content="abc"), ReasoningEvent(content="def"), TokenEvent(content="answer")],
        reasoning_text,
    )

    class _FakeSummarizer:
        def __init__(self, config, complete, on_update=None):
            self.on_update = on_update
            self.offset = 0
            self.index = 0

        def feed(self, content):
            start = self.offset
            self.offset += len(content)
            self.index += 1
            self.on_update(
                SummaryUpdate(
                    text=f"summary {self.index}",
                    offset=start,
                    end_offset=self.offset,
                    index=self.index,
                )
            )

        def finish_turn(self):
            pass

    monkeypatch.setattr(
        loop,
        "load_reasoning_summary_config",
        lambda: ReasoningSummaryConfig(enabled=True, model="small"),
    )
    monkeypatch.setattr(
        loop,
        "make_web_reasoning_summary_completion",
        lambda config, fallback_provider=None: (lambda req: "x"),
    )
    monkeypatch.setattr(loop, "ReasoningSummarizer", _FakeSummarizer)

    messages: list[dict] = []

    async def run():
        config = WebServerConfig(provider="openai", api_type="Completions", no_tools=True)
        return [ev async for ev in loop.stream_prompt("hi", messages, config, tools=[], use_mcp=False)]

    events = asyncio.run(run())

    reasoning_events = [e for e in events if isinstance(e, ReasoningEvent)]
    summary_events = [e for e in events if isinstance(e, SummaryEvent)]
    assert [e.content for e in reasoning_events] == ["abc", "def"]
    assert [e.text for e in summary_events] == ["summary 1", "summary 2"]
    assert [(e.offset, e.end_offset, e.index) for e in summary_events] == [(0, 3, 1), (3, 6, 2)]
    assert [e.to_dict()["type"] for e in summary_events] == ["reasoning_summary", "reasoning_summary"]
    assert any(isinstance(e, DoneEvent) for e in events)

    assistant = messages[-1]
    assert assistant["reasoning_content"] == reasoning_text
    assert assistant["reasoning_summary"] == [
        {"text": "summary 1", "offset": 0, "end_offset": 3, "index": 1},
        {"text": "summary 2", "offset": 3, "end_offset": 6, "index": 2},
    ]


def test_stream_prompt_disabled_emits_no_summary_or_persisted_field(monkeypatch):
    _patch_turn_loop(
        monkeypatch,
        [ReasoningEvent(content="abcdef"), TokenEvent(content="answer")],
        "abcdef",
    )
    monkeypatch.setattr(
        loop,
        "load_reasoning_summary_config",
        lambda: ReasoningSummaryConfig(enabled=False, model="small"),
    )

    def fail(*args, **kwargs):
        raise AssertionError("summary completion must not be built when disabled")

    monkeypatch.setattr(loop, "make_web_reasoning_summary_completion", fail)

    messages: list[dict] = []

    async def run():
        config = WebServerConfig(provider="openai", api_type="Completions", no_tools=True)
        return [ev async for ev in loop.stream_prompt("hi", messages, config, tools=[], use_mcp=False)]

    events = asyncio.run(run())
    assert not any(isinstance(e, SummaryEvent) for e in events)
    assert messages[-1] == {
        "role": "assistant",
        "content": "answer",
        "reasoning_content": "abcdef",
    }


def test_build_assistant_message_keeps_summary_separate_from_reasoning():
    acc = SimpleNamespace(reasoning_content=lambda: "original thoughts")
    message = loop._build_assistant_message(
        acc,
        "final",
        reasoning_summary=[{"text": "short summary", "offset": 0, "end_offset": 17, "index": 1}],
    )
    assert message["reasoning_content"] == "original thoughts"
    assert message["reasoning_summary"] == [
        {"text": "short summary", "offset": 0, "end_offset": 17, "index": 1}
    ]
    assert "reasoning_summary" not in loop._build_assistant_message(acc, "final")


def test_summary_event_wire_dict():
    data = SummaryEvent(text="s", offset=2, end_offset=7, index=3).to_dict()
    assert data == {
        "type": "reasoning_summary",
        "text": "s",
        "offset": 2,
        "end_offset": 7,
        "index": 3,
    }
