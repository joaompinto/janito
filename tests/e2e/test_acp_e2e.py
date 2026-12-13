"""ACP E2E tests: ``janito --acp`` as a stdio JSON-RPC subprocess.

Speaks the real ACP v1 wire protocol (newline-delimited JSON-RPC) to the
spawned agent, backed by the fake LLM, and asserts on protocol results
and on the state the turn leaves in the workspace.
"""

import json

import pytest

pytest.importorskip("fastapi")


def _update_texts(notifications: list[dict]) -> list[str]:
    texts = []
    for note in notifications:
        if note.get("method") != "session/update":
            continue
        update = note.get("params", {}).get("update") or {}
        content = update.get("content") or {}
        if isinstance(content, dict) and content.get("type") == "text":
            texts.append(str(content.get("text", "")))
        elif update.get("sessionUpdate") == "agent_message_chunk":
            texts.append(str(content.get("text", "")) if isinstance(content, dict) else "")
    return texts


def test_acp_initialize_session_and_prompt(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_text("ACP says hello.")

    with e2e.start_acp() as acp:
        init = acp.request(1, "initialize", {"protocolVersion": 1})
        assert "result" in init, init

        created = acp.request(
            2, "session/new", {"cwd": str(e2e.workspace), "mcpServers": []}
        )
        assert "result" in created, created
        session_id = created["result"]["sessionId"]

        prompted = acp.request(
            3,
            "session/prompt",
            {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": "Say hello"}],
            },
        )

    assert prompted.get("result") == {"stopReason": "end_turn"}, prompted
    assert "".join(_update_texts(acp.notifications)) == "ACP says hello."
    assert len(fake_llm.requests) == 1
    fake_llm.assert_exhausted()


def test_acp_tool_call_writes_file(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_tool_call(
        "CreateFile", {"filepath": "acp-hello.txt", "content": "via acp e2e\n"}
    )
    fake_llm.script_text("ACP created the file.")

    with e2e.start_acp() as acp:
        acp.request(1, "initialize", {"protocolVersion": 1})
        created = acp.request(
            2, "session/new", {"cwd": str(e2e.workspace), "mcpServers": []}
        )
        session_id = created["result"]["sessionId"]
        prompted = acp.request(
            3,
            "session/prompt",
            {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": "Create acp-hello.txt"}],
            },
        )

    assert prompted.get("result") == {"stopReason": "end_turn"}, prompted
    assert (e2e.workspace / "acp-hello.txt").read_text(encoding="utf-8") == "via acp e2e\n"
    assert len(fake_llm.requests) == 2
    fake_llm.assert_exhausted()


def test_acp_unknown_session_is_an_error(e2e, fake_llm):
    e2e.configure_fake_provider()

    with e2e.start_acp() as acp:
        acp.request(1, "initialize", {"protocolVersion": 1})
        prompted = acp.request(
            2,
            "session/prompt",
            {"sessionId": "ghost", "prompt": [{"type": "text", "text": "hi"}]},
        )

    assert "error" in prompted, prompted
    assert fake_llm.requests == []
    # The raw frames are JSON-RPC; keep one honest parse assertion.
    assert json.loads(json.dumps(prompted))["id"] == 2
