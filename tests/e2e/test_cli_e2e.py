"""CLI end-to-end tests: real subprocess, fake LLM, real tools on disk.

Behavior assertions follow dev-docs/testing.md: assert state (files on
disk, exit codes, requests the model client actually sent), not rendered
prose. Output is only checked for the model's own answer text, which is
the observable contract of a single-prompt run.
"""

import json
import sys

import pytest

CREATE_HELLO_ARGS = {"filepath": "hello.txt", "content": "hello e2e\n"}


def _script_create_hello(fake_llm, final_text: str):
    fake_llm.script_tool_call("CreateFile", CREATE_HELLO_ARGS)
    fake_llm.script_text(final_text)


def _tool_result_contents(request_body: dict) -> list[str]:
    return [
        str(message.get("content", ""))
        for message in request_body.get("messages", [])
        if message.get("role") == "tool"
    ]


def _first_tool_result(request_body: dict) -> dict:
    results = _tool_result_contents(request_body)
    assert results, request_body
    parsed = json.loads(results[0])
    assert isinstance(parsed, dict), results[0]
    return parsed


def _offered_tool_names(request_body: dict) -> list[str]:
    return [tool["function"]["name"] for tool in request_body.get("tools", [])]


def test_piped_prompt_text_answer(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_text("The capital of France is Paris.")

    result = e2e.run_prompt("What is the capital of France?")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "The capital of France is Paris." in result.stdout
    assert len(fake_llm.requests) == 1
    messages = fake_llm.requests[0]["body"]["messages"]
    assert messages[0]["role"] == "system"
    assert messages[-1] == {"role": "user", "content": "What is the capital of France?"}
    fake_llm.assert_exhausted()
    # Usage accounting for the turn was persisted in the config dir.
    accounting_db = e2e.config_dir / "accounting.db"
    assert accounting_db.exists() and accounting_db.stat().st_size > 0


def test_tool_call_creates_file_with_write_flag(e2e, fake_llm):
    e2e.configure_fake_provider()
    _script_create_hello(fake_llm, "Done: file created.")

    result = e2e.run_prompt("Create hello.txt with the text 'hello e2e'", "-w")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Done: file created." in result.stdout
    # State, not stdout: the tool really wrote the workspace file.
    assert (e2e.workspace / "hello.txt").read_text(encoding="utf-8") == "hello e2e\n"
    # The tool result was fed back to the model for the second round.
    assert len(fake_llm.requests) == 2
    tool_result = _first_tool_result(fake_llm.requests[1]["body"])
    assert tool_result["success"] is True
    assert tool_result["filepath"].endswith("hello.txt")
    fake_llm.assert_exhausted()


def test_default_privileges_are_full_with_warning(e2e, fake_llm):
    # No -r/-w/-x flags and no `privileges` config key: implicit full
    # privileges (see _setup_privileges), announced by a banner warning.
    e2e.configure_fake_provider()
    _script_create_hello(fake_llm, "Done: file created.")

    result = e2e.run_prompt("Create hello.txt with the text 'hello e2e'")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "full privileges (rwx)" in result.stdout
    assert "CreateFile" in _offered_tool_names(fake_llm.requests[0]["body"])
    assert (e2e.workspace / "hello.txt").read_text(encoding="utf-8") == "hello e2e\n"
    fake_llm.assert_exhausted()


def test_tool_call_blocked_under_explicit_read_only_flag(e2e, fake_llm):
    e2e.configure_fake_provider()
    _script_create_hello(fake_llm, "I could not create the file.")

    result = e2e.run_prompt("Create hello.txt with the text 'hello e2e'", "-r")

    assert result.returncode == 0, result.stdout + result.stderr
    # The gate is two-layered: CreateFile is not even offered to the
    # model, and a hallucinated call is refused at execution time.
    assert "CreateFile" not in _offered_tool_names(fake_llm.requests[0]["body"])
    assert not (e2e.workspace / "hello.txt").exists()
    tool_result = _first_tool_result(fake_llm.requests[1]["body"])
    assert tool_result["success"] is False
    assert "not offered in this turn" in str(tool_result.get("error", ""))
    fake_llm.assert_exhausted()


def test_http_401_from_provider_fails_cleanly(e2e, fake_llm):
    e2e.configure_fake_provider()
    for _ in range(3):  # the SDK may retry: script one error per attempt
        fake_llm.script_http_error(401, "Incorrect API key provided")

    result = e2e.run_prompt("Say hello")

    assert result.returncode != 0
    combined = (result.stdout + result.stderr).lower()
    assert "401" in combined or "auth" in combined, combined
    assert fake_llm.requests, "the provider was never called"


def test_missing_runtime_config_fails_before_any_model_call(e2e, fake_llm):
    # Deliberately no configure_fake_provider(): validation must fail fast
    # and the (unconfigured) fake server must see zero requests.
    fake_llm.script_text("must never be produced")

    result = e2e.run_prompt("Say hello")

    assert result.returncode != 0
    assert fake_llm.requests == []
    assert fake_llm.rounds, "the scripted round must remain unconsumed"


def test_continue_flag_rejected_with_piped_prompt(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_text("must never be produced")

    result = e2e.run_cli(["-C"], input_text="resume please")

    assert result.returncode == 1
    assert "-C/--continue applies to interactive chat" in result.stderr
    assert fake_llm.requests == []


def test_config_commands_round_trip(e2e):
    set_result = e2e.run_cli(["--set", "provider=custom", "--set", "model=some-model"])
    assert set_result.returncode == 0, set_result.stdout + set_result.stderr

    get_result = e2e.run_cli(["--get", "model"])
    assert get_result.returncode == 0, get_result.stdout + get_result.stderr
    assert "some-model" in get_result.stdout

    show_result = e2e.run_cli(["--show-config"])
    assert show_result.returncode == 0, show_result.stdout + show_result.stderr
    assert "custom" in show_result.stdout

    key_result = e2e.run_cli(["--set-api-key", "test-key", "--provider", "custom"])
    assert key_result.returncode == 0, key_result.stdout + key_result.stderr
    auth_file = e2e.config_dir / "auth.json"
    stored = json.loads(auth_file.read_text(encoding="utf-8"))
    assert stored["custom"] == "test-key"
    if sys.platform != "win32":
        assert auth_file.stat().st_mode & 0o077 == 0, "auth.json must be owner-only (0600)"


@pytest.mark.parametrize("flag", ["--version", "-V"])
def test_version_flags_agree(e2e, flag):
    result = e2e.run_cli([flag])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "." in result.stdout
