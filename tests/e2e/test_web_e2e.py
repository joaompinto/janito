"""Web E2E tests: the real ``janito --web`` server as a subprocess.

Drives the shipped server over loopback HTTP/WebSocket with the fake LLM
as its provider, asserting observable state (files written by tools,
frames received, auth responses) rather than internals.
"""

import asyncio
import json
import os
import subprocess
from pathlib import Path

import pytest
from e2e_harness import assert_steered_history

pytest.importorskip("fastapi")
pytest.importorskip("websockets")

from websockets.asyncio.client import connect as ws_connect  # noqa: E402


async def _chat_round_trip(port: int, prompt: str, *, timeout: float = 60.0) -> list[dict]:
    """Create a session over HTTP, then run one prompt over WebSocket."""
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("POST", "/api/chat/sessions")
        resp = conn.getresponse()
        assert resp.status == 200, resp.read()
        session_id = json.loads(resp.read())["session_id"]
    finally:
        conn.close()

    frames: list[dict] = []
    async with ws_connect(f"ws://127.0.0.1:{port}/api/chat/ws/{session_id}") as ws:
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        assert first["type"] == "session_start", first
        frames.append(first)
        await ws.send(json.dumps({"type": "prompt", "content": prompt}))
        while True:
            frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
            frames.append(frame)
            if frame["type"] in ("done", "error"):
                return frames
            assert len(frames) < 200, frames


def test_web_health_page_and_vendored_assets(e2e):
    e2e.configure_fake_provider()

    with e2e.start_web() as web:
        status, _, body = web.request("GET", "/health")
        assert status == 200
        assert json.loads(body)["status"] == "ok"

        status, _, body = web.request("GET", "/")
        assert status == 200
        assert b'x-data="appComponent()"' in body

        for asset in ("/js/vendor/marked.min.js", "/js/vendor/purify.min.js", "/css/highlight-tokyo-night-dark.css"):
            status, _, body = web.request("GET", asset)
            assert status == 200, asset
            assert len(body) > 500, asset

    # Loopback + no token: banner notes the auth posture (no warning).
    banner = web.stdout_text()
    assert "loopback only" in banner
    assert "WARNING" not in banner


def test_web_chat_round_trip_executes_tool(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_tool_call(
        "CreateFile", {"filepath": "web-hello.txt", "content": "via web e2e\n"}
    )
    fake_llm.script_text("File created via web.")

    with e2e.start_web("-w") as web:
        frames = asyncio.run(_chat_round_trip(web.port, "Create web-hello.txt"))

    assert frames[-1]["type"] == "done", frames
    assert "".join(f.get("content", "") for f in frames if f["type"] == "token") == "File created via web."
    assert any(f["type"] == "tool_call" for f in frames), frames
    # Observable state: the tool wrote into the server's workspace...
    assert (e2e.workspace / "web-hello.txt").read_text(encoding="utf-8") == "via web e2e\n"
    # ...and the model received the successful tool result.
    assert len(fake_llm.requests) == 2
    tool_messages = [
        m for m in fake_llm.requests[1]["body"]["messages"] if m.get("role") == "tool"
    ]
    assert tool_messages
    assert json.loads(tool_messages[0]["content"])["success"] is True
    fake_llm.assert_exhausted()


requires_browser = pytest.mark.skipif(
    not os.getenv("JANITO_E2E_BROWSER"), reason="Set JANITO_E2E_BROWSER to a Chrome executable"
)


def _run_browser(e2e, scenario):
    auth = {"JANITO_WEB_TOKEN": "browser-test-token"}
    driver = Path(__file__).with_name("browser") / scenario
    with e2e.start_web("-r", extra_env=auth) as web:
        result = subprocess.run(
            ["node", str(driver), web.base_url],
            env={**os.environ, **auth}, capture_output=True, text=True, timeout=90,
        )
        assert result.returncode == 0, result.stderr + web.stdout_text()

    sessions = list((e2e.tmp_path / "sessions").glob("*/metadata.json"))
    assert len(sessions) == 1
    return json.loads(sessions[0].read_text(encoding="utf-8"))["messages"]


@requires_browser
def test_browser_steer_during_tool_then_run_queued_turns(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_tool_call("AskUser", {"question": "Which option?"})
    for answer in ("adjusted", "first answer", "second answer"):
        fake_llm.script_text(answer)
    saved = _run_browser(e2e, "steering.mjs")
    assert_steered_history(fake_llm, saved)
    result, = (m for m in saved if m["role"] == "tool")
    assert json.loads(result["content"])["answer"] == "proceed"


@requires_browser
def test_browser_recovers_after_disconnect_with_pending_messages(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_text("**saved**")
    fake_llm.script_tool_call("AskUser", {"question": "Which option?"})
    fake_llm.script_text("recovered")
    saved = _run_browser(e2e, "reconnect.mjs")
    fake_llm.assert_exhausted()
    assert len(fake_llm.requests) == 3
    messages = fake_llm.requests[-1]["body"]["messages"]
    assert [m["content"] for m in messages if m["role"] != "system"] == ["first", "**saved**", "retry"]
    assert [m["content"] for m in saved if m["role"] != "system"] == [
        "first", "**saved**", "retry", "recovered",
    ]


def test_web_auth_token_flow(e2e):
    e2e.configure_fake_provider()
    token = "s3cret-token"

    with e2e.start_web(extra_env={"JANITO_WEB_TOKEN": token}) as web:
        # Unauthenticated: page redirects to login, API is refused.
        status, headers, _ = web.request("GET", "/")
        assert status == 303 and "/login" in headers.get("location", "")
        status, _, _ = web.request("GET", "/api/tools")
        assert status == 401

        # Wrong token is refused; the right token sets the session cookie.
        status, _, _ = web.request(
            "POST", "/auth/login",
            body=json.dumps({"token": "wrong"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 401
        status, headers, _ = web.request(
            "POST", "/auth/login",
            body=json.dumps({"token": token}).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 200
        cookie = headers.get("set-cookie", "")
        assert "janito_web_session=" in cookie

        status, _, body = web.request("GET", "/api/tools", headers={"Cookie": cookie.split(";", 1)[0]})
        assert status == 200, body

    assert "JANITO_WEB_TOKEN is set" in web.stdout_text()
