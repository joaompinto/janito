"""Safe-boundary terminal steering across the shared client pipeline."""

import copy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from janito.llm_clients import APIConfig, create_client
from janito.llm_clients.turn_input import TurnInput, get_turn_input, turn_input_scope
from janito.tooling.executor import ToolExecutor


def client_for(monkeypatch, api_type, *, stateless=False):
    config = APIConfig(
        provider="openai", api_type=api_type, model="test-model", base_url=None,
        api_key="test-only", use_mcp=False, force_stateless=stateless,
    )
    client = create_client(config)
    monkeypatch.setattr(client, "_create_sdk_client", lambda *_: object())
    monkeypatch.setattr(client, "_create_tool_executor", lambda *_: SimpleNamespace())
    monkeypatch.setattr(client, "_resolve_tools", lambda *_: [])
    client.observer = Mock()
    return client


@pytest.mark.parametrize("api_type,stateless", [
    ("Completions", False), ("Anthropic", False), ("Gemini", False),
    ("DashScope", False), ("Responses", False), ("Responses", True),
])
def test_steering_during_final_response_continues_same_turn(monkeypatch, api_type, stateless):
    client = client_for(monkeypatch, api_type, stateless=stateless)
    control = TurnInput()
    requests = []
    states = []

    def stream(_client, call_kwargs, _tools, state, **_kwargs):
        requests.append(copy.deepcopy(call_kwargs))
        states.append(state)
        if api_type == "Responses" and not stateless:
            state["response_id"] = f"r{len(requests)}"
        if len(requests) == 1:
            control.submit("change direction")
            control.submit("later one", "queue")
            control.submit("later two", "queue")
        return f"answer {len(requests)}", None, [], None, None

    monkeypatch.setattr(client, "_run_stream_round", stream)
    with turn_input_scope(control):
        result = client.run_turn("original", previous_messages=[])
    assert len(requests) == 2
    state = states[-1]
    if api_type == "Responses":
        history = result.input_items if stateless else result.turn_items
        assert [item["role"] for item in history] == ["user", "assistant", "user", "assistant"]
        assert history[2]["content"][0]["text"] == "change direction"
        if not stateless:
            assert requests[1]["previous_response_id"] == "r1"
            assert len(requests[1]["input"]) == 1
    else:
        history = state["messages"] if isinstance(state, dict) else state
        assert [item["role"] for item in history] == ["user", "assistant", "user", "assistant"]
        assert history[2]["content"] == "change direction"
    assert control.take_queued() == ["later one", "later two"]
    client.observer.on_turn_complete.assert_called_once()


def test_steering_never_separates_tool_calls_from_results(monkeypatch):
    client = client_for(monkeypatch, "Completions")
    control = TurnInput()
    rounds = []

    def execute(calls, messages, content):
        messages.append({"role": "assistant", "content": content, "tool_calls": calls})
        control.submit("during tools")
        assert all(row.get("content") != "during tools" for row in messages)
        messages.append({"role": "tool", "content": "result", "tool_call_id": "call1"})

    monkeypatch.setattr(
        client, "_create_tool_executor", lambda *_: SimpleNamespace(handle_tool_calls=execute)
    )

    def stream(_client, kwargs, _tools, state, **_kwargs):
        rounds.append(copy.deepcopy(kwargs["messages"]))
        if len(rounds) == 1:
            control.submit("during model")
            return "using tool", None, [{"id": "call1"}], None, None
        return "done", None, [], None, None

    monkeypatch.setattr(client, "_run_stream_round", stream)
    history = []
    with turn_input_scope(control):
        client.run_turn("original", previous_messages=history)
    assert [row["role"] for row in rounds[1]] == ["user", "assistant", "tool", "user", "user"]
    assert [row["content"] for row in rounds[1][-2:]] == ["during model", "during tools"]


def test_cancelling_during_first_tool_stops_remaining_calls(monkeypatch):
    client = client_for(monkeypatch, "Completions")
    control = TurnInput()
    executor = ToolExecutor(mcp_manager=Mock())
    monkeypatch.setattr(client, "_create_tool_executor", lambda *_: executor)
    calls = {i: {"id": str(i), "name": name, "arguments": "{}"} for i, name in enumerate(["first", "second"])}
    stream = Mock(return_value=("", None, calls, None, None))
    monkeypatch.setattr(client, "_run_stream_round", stream)
    started = []

    def run(name, *args, **kwargs):
        started.append(name)
        control.cancel()
        return {}, None, 0

    monkeypatch.setattr("janito.tooling.executor.run_tool", run)
    with turn_input_scope(control), pytest.raises(KeyboardInterrupt):
        client.run_turn("original", previous_messages=[])
    assert started == ["first"]
    stream.assert_called_once()


def test_final_boundary_routes_late_steering_to_queue_and_scope_restores():
    control = TurnInput()
    assert get_turn_input() is None
    with turn_input_scope(control):
        assert get_turn_input() is control
        assert control.take_steering(final=True) == []
        assert control.submit("late steer") == "queue"
    assert get_turn_input() is None
    assert control.take_queued() == ["late steer"]


def test_disabled_steering_keeps_the_turn_single_prompt(monkeypatch):
    client = client_for(monkeypatch, "Completions")
    control = TurnInput(steering_enabled=False)
    requests = []

    def stream(_client, call_kwargs, _tools, state, **_kwargs):
        requests.append(copy.deepcopy(call_kwargs))
        control.submit("change direction")
        return f"answer {len(requests)}", None, [], None, None

    monkeypatch.setattr(client, "_run_stream_round", stream)
    with turn_input_scope(control):
        client.run_turn("original", previous_messages=[])
    # No mid-turn injection: one model request, input queued as a follow-up.
    assert len(requests) == 1
    assert control.take_queued() == ["change direction"]


def test_disabled_steering_routes_busy_input_to_fifo_queue():
    control = TurnInput(steering_enabled=False)
    assert control.submit("busy steer") == "queue"
    assert control.submit("explicit steer", "steer") == "queue"
    assert control.submit("explicit queue", "queue") == "queue"
    assert control.counts() == (0, 3)
    assert control.take_steering(final=True) == []
    assert control.take_queued() == ["busy steer", "explicit steer", "explicit queue"]


def test_disabled_steering_still_answers_tool_questions():
    control = TurnInput(steering_enabled=False)
    import threading

    answers = []
    ready = threading.Event()

    def ask():
        answers.append(control.ask("Which option?", on_question=lambda _: ready.set()))

    thread = threading.Thread(target=ask)
    thread.start()
    assert ready.wait(3)
    try:
        assert control.submit("option A") == "answer"
    finally:
        thread.join(timeout=3)
    assert answers == ["option A"]
    assert control.counts() == (0, 0)


def test_cancel_clears_both_inboxes_and_rejects_new_input():
    control = TurnInput()
    control.submit("steer")
    control.submit("queue", "queue")
    control.cancel()
    assert control.counts() == (0, 0)
    assert control.submit("too late") is None
    with pytest.raises(KeyboardInterrupt):
        control.take_steering()
    with pytest.raises(KeyboardInterrupt):
        control.ask("already cancelled")


def test_busy_stream_runner_does_not_consume_enter(monkeypatch):
    from janito.ui.stream_runner import _run_with_progress_bar

    monkeypatch.setattr("janito.ui.stream_runner._is_enter_pressed", Mock(side_effect=AssertionError))
    control = TurnInput()
    with turn_input_scope(control):
        assert _run_with_progress_bar(lambda cancel_event: cancel_event) is control.cancel_event
        control.cancel()
        with pytest.raises(KeyboardInterrupt):
            _run_with_progress_bar(lambda **_: None)
