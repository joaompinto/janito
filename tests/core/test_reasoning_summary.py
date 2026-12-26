"""Unit tests for the reusable live reasoning summarizer (no network)."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace


from janito.llm_adapters.observer import NullObserver
from janito.reasoning_summary import (
    ReasoningSummarizer,
    ReasoningSummaryConfig,
    SUMMARY_PROMPT,
    SummaryRequest,
    SummaryUpdate,
    build_summary_prompt,
    load_reasoning_summary_config,
    make_summary_update_from_dict,
)


def _enabled_config(**overrides) -> ReasoningSummaryConfig:
    values = dict(enabled=True, model="small-model", interval=0.0, window=5, max_tokens=32, timeout=1.0)
    values.update(overrides)
    return ReasoningSummaryConfig(**values)


def test_disabled_config_never_calls_summarizer():
    calls = []

    def complete(request):
        calls.append(request)
        raise AssertionError("disabled summarizer must not be called")

    config = ReasoningSummaryConfig(enabled=False, model="small-model")
    summarizer = ReasoningSummarizer(config, complete)
    assert not summarizer.active

    summarizer.feed("some reasoning")
    summarizer.finish_turn()
    assert summarizer.wait_idle(0.1)
    assert calls == []
    assert summarizer.updates == []


def test_enabled_without_model_is_inactive():
    summarizer = ReasoningSummarizer(ReasoningSummaryConfig(enabled=True), lambda req: "x")
    assert not summarizer.active
    summarizer.feed("reasoning")
    summarizer.finish_turn()
    assert summarizer.wait_idle(0.1)
    assert summarizer.updates == []


def test_enabled_flow_emits_multiple_updates_with_original_offsets():
    requests: list[SummaryRequest] = []
    lock = threading.Lock()
    counter = {"n": 0}

    def complete(request):
        with lock:
            requests.append(request)
            counter["n"] += 1
            return f"summary {counter['n']}"

    updates: list[SummaryUpdate] = []
    original = "abcde" + "fghij"
    summarizer = ReasoningSummarizer(
        _enabled_config(window=5),
        complete,
        on_update=updates.append,
    )

    # The original reasoning string is never passed by reference/mutated.
    before = str(original)
    summarizer.feed("abcde")
    assert summarizer.wait_idle(1.0)
    summarizer.feed("fghij")
    assert summarizer.wait_idle(1.0)
    summarizer.finish_turn()
    assert summarizer.wait_idle(1.0)
    assert original == before == "abcdefghij"

    assert [u.text for u in updates] == ["summary 1", "summary 2"]
    assert [(u.offset, u.end_offset, u.index) for u in updates] == [(0, 5, 1), (5, 10, 2)]
    assert summarizer.updates == updates
    assert len(requests) == 2
    assert requests[0].previous_summary == ""
    assert requests[0].reasoning_tail == "abcde"
    assert requests[1].previous_summary == "summary 1"
    assert requests[1].reasoning_tail == "fghij"
    assert SUMMARY_PROMPT in requests[0].prompt
    assert "Riassunto precedente:" in requests[0].prompt
    assert "Nuova coda del ragionamento:" in requests[0].prompt
    assert requests[0].max_tokens == 32
    assert requests[0].timeout == 1.0


def test_window_truncates_tail_but_keeps_end_offset():
    seen = []
    summarizer = ReasoningSummarizer(
        _enabled_config(window=4),
        lambda request: seen.append(request) or "s",
    )
    summarizer.feed("0123456789")
    assert summarizer.wait_idle(1.0)

    assert summarizer.updates[0].offset == 6
    assert summarizer.updates[0].end_offset == 10
    assert seen[0].reasoning_tail == "6789"


def test_finish_turn_summarizes_pending_tail():
    calls = []

    def complete(request):
        calls.append(request)
        return "tail summary"

    summarizer = ReasoningSummarizer(
        _enabled_config(interval=999.0, window=1000),
        complete,
    )
    summarizer.feed("abc")
    assert calls == []
    summarizer.finish_turn()
    assert summarizer.wait_idle(1.0)
    assert len(calls) == 1
    assert calls[0].reasoning_tail == "abc"
    assert summarizer.updates[0].offset == 0
    assert summarizer.updates[0].end_offset == 3


def test_error_is_silent_and_non_propagating():
    def complete(request):
        raise RuntimeError("summary provider exploded")

    summarizer = ReasoningSummarizer(_enabled_config(), complete)
    summarizer.feed("abc")
    assert summarizer.wait_idle(1.0)
    assert summarizer.updates == []


def test_timeout_is_silent_and_does_not_block_feed():
    started = threading.Event()

    def complete(request):
        started.set()
        time.sleep(0.3)
        return "late summary"

    summarizer = ReasoningSummarizer(_enabled_config(timeout=0.03), complete)
    t0 = time.monotonic()
    summarizer.feed("abc")
    assert time.monotonic() - t0 < 0.05
    assert started.wait(0.5)
    assert summarizer.wait_idle(1.0)
    assert summarizer.updates == []


def test_only_one_summary_call_runs_at_a_time():
    active = 0
    max_active = 0
    lock = threading.Lock()

    def complete(request):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return "s"

    summarizer = ReasoningSummarizer(_enabled_config(window=2, timeout=1.0), complete)
    for chunk in ("aa", "bb", "cc"):
        summarizer.feed(chunk)
    assert summarizer.wait_idle(2.0)
    assert max_active == 1
    assert len(summarizer.updates) == 3


def test_summary_update_serialization_is_tolerant():
    update = SummaryUpdate(text="hello", offset=1, end_offset=4, index=2)
    assert update.to_dict() == {"text": "hello", "offset": 1, "end_offset": 4, "index": 2}
    assert make_summary_update_from_dict(update.to_dict()) == update
    assert make_summary_update_from_dict({"text": "only text"}) == SummaryUpdate(
        text="only text", offset=0, end_offset=0, index=0
    )


def test_build_summary_prompt_has_empty_previous_marker():
    prompt = build_summary_prompt("", "new thoughts")
    assert SUMMARY_PROMPT in prompt
    assert "(nessuno)" in prompt
    assert "new thoughts" in prompt


def test_observer_protocol_has_summary_callback():
    obs = NullObserver()
    obs.on_reasoning_summary(SummaryUpdate(text="s", offset=0, end_offset=1, index=1))


def test_default_completion_uses_isolated_pipeline_without_tools(monkeypatch):
    from janito.llm_clients import reasoning_summary as rs
    from janito.llm_clients.api_config import APIConfig

    captured = {}
    base_config = APIConfig(
        provider="openai",
        api_type="Completions",
        model="small-model",
        base_url="https://default.example/v1",
        api_key="sk-auth",
        max_output_tokens=100000,
        use_mcp=False,
    )

    class _FakeClient:
        def run_turn(self, prompt, **kwargs):
            captured["prompt"] = prompt
            captured["kwargs"] = kwargs
            return SimpleNamespace(content="clean summary")

    def fake_create_client(api_config):
        captured["api_config"] = api_config
        return _FakeClient()

    monkeypatch.setattr(rs, "resolve_api_type", lambda *a, **k: "Completions")
    monkeypatch.setattr(rs, "build_api_config", lambda **kwargs: base_config)
    monkeypatch.setattr(rs, "create_client", fake_create_client)

    config = ReasoningSummaryConfig(
        enabled=True,
        provider="openai",
        model="small-model",
        endpoint="https://summary.example/v1",
        api_key="sk-summary",
        max_tokens=77,
        timeout=2.5,
    )
    complete = rs.make_reasoning_summary_completion(config)
    request = SummaryRequest(
        previous_summary="",
        reasoning_tail="abc",
        prompt="prompt text",
        max_tokens=77,
        timeout=2.5,
    )

    assert complete(request) == "clean summary"
    api_config = captured["api_config"]
    assert api_config.model == "small-model"
    assert api_config.max_output_tokens == 77
    assert api_config.base_url == "https://summary.example/v1"
    assert api_config.api_key == "sk-summary"
    assert api_config.use_mcp is False
    assert captured["prompt"] == "prompt text"
    kwargs = captured["kwargs"]
    assert kwargs["verbose"] is False
    assert kwargs["tools"] == []
    assert kwargs["previous_messages"] == [{"role": "system", "content": rs.SUMMARY_SYSTEM_PROMPT}]
    assert kwargs["instructions"] == rs.SUMMARY_SYSTEM_PROMPT


def test_load_config_disabled_by_default_and_reads_flat_keys(monkeypatch, tmp_path):
    import janito.config_dir as config_dir_mod
    from janito.config_cli import set_config_from_cli

    monkeypatch.setattr(config_dir_mod, "_config_dir", tmp_path / "janito")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("JANITO_REASONING_SUMMARY_API_KEY", raising=False)

    default = load_reasoning_summary_config()
    assert not default.enabled
    assert not default.is_active

    set_config_from_cli("reasoning-summary=true")
    set_config_from_cli("reasoning-summary-provider=deepseek")
    set_config_from_cli("reasoning-summary-model=deepseek-chat")
    set_config_from_cli("reasoning-summary-endpoint=https://example.test/v1")
    set_config_from_cli("reasoning-summary-api-key=sk-test")
    set_config_from_cli("reasoning-summary-interval=2.5")
    set_config_from_cli("reasoning-summary-window=1200")
    set_config_from_cli("reasoning-summary-max-tokens=64")
    set_config_from_cli("reasoning-summary-timeout=3.5")

    loaded = load_reasoning_summary_config()
    assert loaded.enabled is True
    assert loaded.is_active is True
    assert loaded.provider == "deepseek"
    assert loaded.model == "deepseek-chat"
    assert loaded.endpoint == "https://example.test/v1"
    assert loaded.api_key == "sk-test"
    assert loaded.interval == 2.5
    assert loaded.window == 1200
    assert loaded.max_tokens == 64
    assert loaded.timeout == 3.5

    monkeypatch.setenv("JANITO_REASONING_SUMMARY_API_KEY", "sk-env")
    assert load_reasoning_summary_config().api_key == "sk-test"


def test_config_env_key_fallback(monkeypatch, tmp_path):
    import janito.config_dir as config_dir_mod
    from janito.config_store import set_config_value

    monkeypatch.setattr(config_dir_mod, "_config_dir", tmp_path / "janito")
    monkeypatch.chdir(tmp_path)
    set_config_value("reasoning-summary", True)
    set_config_value("reasoning-summary-model", "small")
    monkeypatch.setenv("JANITO_REASONING_SUMMARY_API_KEY", "sk-env")
    loaded = load_reasoning_summary_config()
    assert loaded.api_key == "sk-env"


def test_cli_observer_shows_summary_alongside_original_reasoning():
    from io import StringIO

    from rich.console import Console

    from janito.ui.observer import RichTurnObserver

    class _PlainBuffer:
        def __init__(self):
            self._buf = StringIO()

        def write(self, text):
            return self._buf.write(text)

        def flush(self):
            return self._buf.flush()

        def getvalue(self):
            import re

            return re.sub(r"\x1b\[[0-9;]*m", "", self._buf.getvalue())

    buf = _PlainBuffer()

    def complete(request):
        return "concise summary"

    config = _enabled_config(interval=0.0, window=1000)
    observer = RichTurnObserver(
        console=Console(file=buf, width=120, force_terminal=False),
        summary_config=config,
        summary_complete=complete,
    )
    observer.on_reasoning("original chain of thought")
    observer.summarizer.wait_idle(1.0)
    observer.on_turn_complete(None, None)
    observer.summarizer.wait_idle(1.0)
    output = buf.getvalue()
    assert "original chain of thought" in output
    assert "Summary @0-25: concise summary" in output

    # Disabled observer renders reasoning exactly as before, no summary line.
    buf2 = _PlainBuffer()
    disabled = RichTurnObserver(
        console=Console(file=buf2, width=120, force_terminal=False),
        summary_config=ReasoningSummaryConfig(enabled=False, model="small"),
        summary_complete=complete,
    )
    disabled.on_reasoning("original chain of thought")
    disabled.on_turn_complete(None, None)
    assert "original chain of thought" in buf2.getvalue()
    assert "Summary @" not in buf2.getvalue()
