"""Exercise WebSocket recovery through the real OpenAI SDK's HTTP/SSE layer."""

import json

import httpx
import pytest
from openai import AsyncOpenAI

from janito.auth_config import set_api_key
from janito.config_cli import set_config_from_cli
from janito.config_dir import set_config_dir, set_local_config_mode
from janito.web.backend.agent import completions
from janito.web.backend.config import WebServerConfig

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from janito.web.backend.app import create_app  # noqa: E402

MODEL = "deepseek-v4-flash-0731"
ENDPOINT = "https://litellm.example/v1"


def completion(text):
    chunk = {
        "id": "chatcmpl-test",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": MODEL,
        "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": "stop"}],
    }
    return httpx.Response(
        200, headers={"Content-Type": "text/event-stream"}, text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
    )


@pytest.mark.parametrize("compact", [False, True], ids=["litellm-400", "compaction"])
def test_websocket_context_recovery(tmp_path, monkeypatch, compact):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JANITO_SESSIONS_DIR", str(tmp_path / "sessions"))
    set_config_dir(str(tmp_path / "config"))
    set_local_config_mode(False)
    set_config_from_cli(f"endpoint={ENDPOINT}", "custom")
    set_config_from_cli(f"model={MODEL}", "custom")
    set_config_from_cli("max-output-tokens=100000", "custom")
    if compact:
        set_config_from_cli("max-input-tokens=12000", "custom")
    set_api_key("custom", "synthetic-test-key")
    previous = {"role": "user", "content": "Previous synthetic requirements. " * (1_200 if compact else 1)}

    requests = []

    def provider(request):
        assert str(request.url) == f"{ENDPOINT}/chat/completions"
        body = json.loads(request.content)
        requests.append(body)
        if compact and previous["content"] in body["messages"][-1]["content"]:
            return completion("Earlier requirements summarized.")
        # A provider-side count, independent of Janito's local estimate.
        window = 12_000 if compact else 262_144
        input_tokens = (10_500 if previous in body["messages"] else 100) if compact else 162_145
        if input_tokens + body["max_tokens"] > window:
            return httpx.Response(
                400,
                json={
                    "error": {
                        "type": "context_window_exceeded",
                        "code": "context_window_exceeded",
                        "message": (
                            "litellm.ContextWindowExceededError: "
                            f"This model's maximum context length is {window} tokens. However, you requested "
                            f"{body['max_tokens']} output tokens and your prompt contains at least {input_tokens} "
                            f"input tokens, for a total of at least {input_tokens + body['max_tokens']} tokens."
                        ),
                    }
                },
            )
        return completion("Continued successfully.")

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False)
    sdk = AsyncOpenAI(api_key="synthetic-test-key", base_url=ENDPOINT, http_client=async_http, max_retries=0)
    monkeypatch.setattr(completions, "create_client", lambda *_: sdk)
    app = create_app(WebServerConfig(provider="custom", api_type="Completions", no_system_prompt=True, no_tools=True))
    with TestClient(app) as web:
        try:
            response = web.post("/api/chat/sessions")
            assert response.status_code == 200
            session_id = response.json()["session_id"]
            session = app.state.sessions.get(session_id)
            session.messages.append(previous)
            with web.websocket_connect(f"/api/chat/ws/{session_id}") as ws:
                assert ws.receive_json()["type"] == "session_start"
                ws.send_json({"type": "prompt", "content": "Continue the work."})
                frames = []
                for _ in range(10):
                    frame = ws.receive_json()
                    frames.append(frame)
                    if frame["type"] in ("done", "error"):
                        break
                assert frames[-1]["type"] == "done", frames
        finally:
            web.portal.call(sdk.close)

    assert len(requests) == 2
    assert [frame["content"] for frame in frames if frame["type"] == "token"] == ["Continued successfully."]
    if compact:
        assert previous["content"] in requests[0]["messages"][-1]["content"]
        assert requests[0]["max_tokens"] <= 4_096
        assert "tools" not in requests[0]
        assert "Earlier requirements summarized." in requests[1]["messages"][0]["content"]
        assert previous not in requests[1]["messages"]
    else:
        assert [body["max_tokens"] for body in requests] == [100_000, 97_951]
        assert requests[1]["messages"] == requests[0]["messages"]
    saved = json.loads((tmp_path / "sessions" / session_id / "metadata.json").read_text())
    assert saved["messages"] == [
        previous,
        {"role": "user", "content": "Continue the work."},
        {"role": "assistant", "content": "Continued successfully."},
    ]
