"""Run the installed CLI on a real pseudo-terminal, with bounded waits."""

import json
import os
import select
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Requires a POSIX pseudo-terminal")


class Terminal:
    def __init__(self, master):
        self.master = master
        self.buffer = b""

    def send(self, data):
        os.write(self.master, data)

    def expect(self, marker, timeout=30):
        """Synchronize keystrokes with the CLI and retain any later output."""
        deadline = time.monotonic() + timeout
        while marker not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.master], [], [], remaining)[0]:
                pytest.fail(f"Timed out waiting for {marker!r}: {self.buffer[-1500:]!r}")
            chunk = os.read(self.master, 8192)
            assert chunk, self.buffer[-1500:]
            self.buffer += chunk
        self.buffer = self.buffer.partition(marker)[2]


@contextmanager
def interactive(e2e, term, *flags):
    master, slave = os.openpty()
    env = e2e._env({"HOME": e2e.workspace, "TERM": term, "PROMPT_TOOLKIT_NO_CPR": "1"})
    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "janito", *flags],
            cwd=e2e.workspace, env=env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
        )
        try:
            terminal = Terminal(master)
            terminal.expect(b"fake-model #")
            yield terminal
            terminal.send(b"/exit\r")
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                # A failed assertion must also stop any child tool still waiting.
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
    finally:
        os.close(slave)
        os.close(master)


def test_dumb_terminal_resumes_home_session_after_migration(e2e, fake_llm):
    e2e.configure_fake_provider()
    fake_llm.script_text("original-answer")
    fake_llm.script_text("continued-answer")
    with interactive(e2e, "dumb", "-c", str(e2e.config_dir)) as shell:
        shell.send(b"original\r")
        shell.expect(b"original-answer")
        shell.expect(b"fake-model #")

    # Recreate the old layout with a real snapshot and a relative link to
    # configuration outside the directory being migrated.
    legacy = e2e.workspace / ".janito"
    settings = e2e.workspace / "shared.json"
    (e2e.config_dir / "config.json").rename(settings)
    (legacy / "config.json").symlink_to("../shared.json")
    (e2e.config_dir / "auth.json").rename(legacy / "auth.json")
    with interactive(e2e, "dumb", "-C") as shell:
        shell.send(b"continue\r")
        shell.expect(b"continued-answer")
        shell.expect(b"fake-model #")

    migrated = e2e.workspace / ".config" / "janito"
    assert (migrated / "config.json").is_symlink()
    assert (migrated / "config.json").samefile(settings)
    assert not (migrated / "session.json").exists()
    assert len(fake_llm.requests) == 2
    messages = fake_llm.requests[1]["body"]["messages"]
    assert [m["content"] for m in messages if m["role"] != "system"] == [
        "original", "original-answer", "continue",
    ]
    state = json.loads((legacy / "session.json").read_text(encoding="utf-8"))
    assert state["messages_history"][-1]["content"] == "continued-answer"
    fake_llm.assert_exhausted()


def test_ctrl_c_skips_next_tool_in_batch(e2e, fake_llm):
    e2e.configure_fake_provider()
    # Hold a real tool at a known point until the composer handles Ctrl+C.
    # The next tool would leave a file if cancellation were ignored.
    with socket.create_server(("127.0.0.1", 0)) as gate:
        gate.settimeout(30)
        code = (
            "import socket\n"
            f"with socket.create_connection({gate.getsockname()!r}, timeout=20) as s:\n"
            "    s.recv(1)\n"
        )
        fake_llm.script({"kind": "tool_calls", "calls": [
            {"id": "call_1", "name": "RunPythonCode", "arguments": {"code": code}},
            {"id": "call_2", "name": "CreateFile", "arguments": {"filepath": "unexpected.txt", "content": "oops"}},
        ]})
        fake_llm.script_text("retry-answer")
        with interactive(e2e, "xterm-256color", "-c", str(e2e.config_dir), "-w", "-x") as shell:
            shell.send(b"cancel this\r")
            shell.expect(b"Working >")
            conn, _ = gate.accept()
            with conn:
                # The echo of the following keystrokes proves the input
                # loop processed Ctrl+C before we release the first tool.
                shell.send(b"\x03retry")
                shell.expect(b"retry", timeout=10)
                conn.sendall(b"x")
            shell.expect(b"fake-model #")
            shell.send(b"\r")  # submit the draft preserved across cancellation
            shell.expect(b"retry-answer")
            shell.expect(b"fake-model #")

    assert not (e2e.workspace / "unexpected.txt").exists()
    assert len(fake_llm.requests) == 2
    tools = {tool["function"]["name"] for tool in fake_llm.requests[0]["body"]["tools"]}
    assert {"RunPythonCode", "CreateFile"} <= tools
    messages = fake_llm.requests[-1]["body"]["messages"]
    assert [m["content"] for m in messages if m["role"] != "system"] == ["retry"]
    fake_llm.assert_exhausted()
