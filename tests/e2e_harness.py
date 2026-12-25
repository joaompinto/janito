"""End-to-end test harness: the real ``janito`` binary against a fake LLM.

True E2E means exercising the shipped entry point the way a user does:
``python -m janito`` as a subprocess, in a throwaway workspace and config
dir, talking HTTP to a scripted OpenAI-compatible server owned by this
conftest. No janito internals are imported by the tests (only the
subprocess), no network leaves the loopback interface, and no real API
key is needed.

This module deliberately does NOT live in ``tests/e2e/conftest.py``:
pytest imports every ``conftest.py`` as the top-level module ``conftest``,
and existing tests do ``from conftest import make_config`` against
``tests/conftest.py`` -- a second conftest in a subdirectory shadows the
root one and breaks them. The harness classes live here instead; the
``fake_llm``/``e2e`` fixtures are registered in ``tests/conftest.py``.

FakeLLMServer script
--------------------
Tests queue *rounds* in the order the model should produce them; each
chat-completions POST the client makes consumes exactly one round:

- ``server.script_text("...")`` -- streamed assistant text, finish ``stop``
- ``server.script_tool_call("CreateFile", {...})`` -- streamed tool call,
  finish ``tool_calls``
- ``server.script_http_error(401, "...")`` -- a JSON error body with that
  status

When the script is exhausted the server answers 500, so an unexpected
extra model call fails loudly instead of silently succeeding. Every
request body is recorded in ``server.requests`` for behavior assertions
(tool results fed back to the model, history contents, ...).

JanitoE2E
---------
- ``configure_fake_provider()`` -- points a fresh config dir at the fake
  server using only public CLI flags (``--set`` / ``--set-api-key``).
- ``run_cli(args, input_text=...)`` -- one subprocess invocation. (The
  prompt goes via stdin: piped stdin is janito's documented headless
  prompt mode, and ``read_stdin_prompt`` rejects empty non-tty stdin.)
- ``start_web(...)`` / ``start_acp()`` -- long-running modes as
  subprocesses with readiness polling and guaranteed teardown.
"""

from __future__ import annotations

import http.client
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def _chunk(delta: dict, *, finish: str | None = None, usage: dict | None = None) -> dict:
    chunk = {
        "id": "chatcmpl-fake",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "fake-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    if usage is not None:
        chunk["usage"] = usage
    return chunk


_USAGE = {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28}


class _FakeHandler(BaseHTTPRequestHandler):
    """Serves the scripted rounds of the owning FakeLLMServer."""

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        pass

    def do_GET(self):
        if self.path.rstrip("/") == "/healthz":
            self._send(200, b"ok", "text/plain")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        server: FakeLLMServer = self.server.fake_llm  # type: ignore[attr-defined]
        with server.lock:
            server.requests.append({"path": self.path, "body": body})
            scripted = server.rounds.popleft() if server.rounds else None

        if scripted is None:
            self._send_json(500, {"error": {"message": "fake-llm: script exhausted", "type": "server_error"}})
            return
        if scripted["kind"] == "http_error":
            err_type = "authentication_error" if scripted["status"] == 401 else "server_error"
            self._send_json(
                scripted["status"],
                {"error": {"message": scripted["message"], "type": err_type, "code": scripted["status"]}},
            )
            return
        if not body.get("stream", True):
            self._send_json(200, self._completion_json(scripted))
            return
        frames = self._stream_frames(scripted)
        payload = "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames) + "data: [DONE]\n\n"
        self._send(200, payload.encode(), "text/event-stream")

    @staticmethod
    def _stream_frames(scripted: dict) -> list[dict]:
        if scripted["kind"] == "tool_calls":
            frames = []
            for index, call in enumerate(scripted["calls"]):
                args = json.dumps(call["arguments"])
                frames.append(
                    _chunk(
                        {
                            "role": "assistant" if index == 0 else None,
                            "content": None,
                            "tool_calls": [
                                {
                                    "index": index,
                                    "id": call["id"],
                                    "type": "function",
                                    "function": {"name": call["name"], "arguments": ""},
                                }
                            ],
                        }
                    )
                )
                # Split the arguments JSON across chunks: accumulation is
                # part of what the real client must do.
                mid = max(1, len(args) // 2)
                frames.append(_chunk({"tool_calls": [{"index": index, "function": {"arguments": args[:mid]}}]}))
                frames.append(_chunk({"tool_calls": [{"index": index, "function": {"arguments": args[mid:]}}]}))
            frames.append(_chunk({}, finish="tool_calls", usage=_USAGE))
            return frames
        content = scripted["content"]
        mid = max(1, len(content) // 2)
        return [
            _chunk({"role": "assistant", "content": content[:mid]}),
            _chunk({"content": content[mid:]}),
            _chunk({}, finish="stop", usage=_USAGE),
        ]

    @staticmethod
    def _completion_json(scripted: dict) -> dict:
        if scripted["kind"] == "tool_calls":
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
                    }
                    for call in scripted["calls"]
                ],
            }
            finish = "tool_calls"
        else:
            message = {"role": "assistant", "content": scripted["content"]}
            finish = "stop"
        return {
            "id": "chatcmpl-fake",
            "object": "chat.completion",
            "created": 0,
            "model": "fake-model",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": _USAGE,
        }

    def _send(self, status: int, data: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: dict):
        self._send(status, json.dumps(payload).encode(), "application/json")


class FakeLLMServer:
    """A scripted OpenAI-compatible chat-completions server on loopback."""

    def __init__(self):
        self.rounds: deque[dict] = deque()
        self.requests: list[dict] = []
        self.lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHandler)
        self._httpd.fake_llm = self  # type: ignore[attr-defined]
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def script(self, *rounds: dict) -> None:
        with self.lock:
            self.rounds.extend(rounds)

    def script_text(self, content: str) -> None:
        self.script({"kind": "text", "content": content})

    def script_tool_call(self, name: str, arguments: dict, *, call_id: str = "call_1") -> None:
        self.script(
            {"kind": "tool_calls", "calls": [{"id": call_id, "name": name, "arguments": arguments}]}
        )

    def script_http_error(self, status: int, message: str) -> None:
        self.script({"kind": "http_error", "status": status, "message": message})

    def assert_exhausted(self):
        assert not self.rounds, f"unconsumed scripted rounds: {list(self.rounds)}"

    def start(self) -> FakeLLMServer:
        self._thread.start()
        return self

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()


def assert_steered_history(fake_llm: FakeLLMServer, saved: list[dict]) -> None:
    """Both interfaces must apply steering after the tool and before either follow-up."""
    fake_llm.assert_exhausted()
    assert len(fake_llm.requests) == 4

    def conversation(messages):
        return [m for m in messages if m["role"] != "system"]

    history = conversation(saved)
    assert [m["role"] for m in history] == [
        "user", "assistant", "tool", "user", "assistant", "user", "assistant", "user", "assistant",
    ]
    assert history[0]["content"] == "original"
    call, = history[1]["tool_calls"]
    assert history[2]["tool_call_id"] == call["id"]
    assert json.loads(history[2]["content"])["success"] is True
    assert [m["content"] for m in history[3:]] == [
        "adjust", "adjusted", "first followup", "first answer", "second followup", "second answer",
    ]
    # Check the actual inputs at each model step, including the previous
    # answer. A correct-looking final transcript alone could mask early sends.
    for request, length in zip(fake_llm.requests, (1, 4, 6, 8), strict=True):
        messages = conversation(request["body"]["messages"])
        assert messages == history[:length]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def http_request(port: int, method: str, path: str, *, body: bytes | None = None,
                 headers: dict | None = None, timeout: float = 10.0):
    """One raw HTTP round-trip; returns (status, headers-dict, body-bytes)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
    finally:
        conn.close()


class WebServerHandle:
    def __init__(self, proc: subprocess.Popen, port: int, log_path: Path):
        self.proc = proc
        self.port = port
        self.log_path = log_path

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def wait_ready(self, timeout: float = 30.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(
                    f"web server exited early (rc={self.proc.returncode}):\n{self.stdout_text()}"
                )
            try:
                status, _, _ = http_request(self.port, "GET", "/health", timeout=2.0)
                if status == 200:
                    return self
            except OSError:
                pass
            time.sleep(0.2)
        raise AssertionError(f"web server not ready within {timeout}s:\n{self.stdout_text()}")

    def request(self, method: str, path: str, *, body: bytes | None = None,
                headers: dict | None = None, timeout: float = 10.0):
        return http_request(self.port, method, path, body=body, headers=headers, timeout=timeout)

    def stdout_text(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)

    def __enter__(self):
        return self.wait_ready()

    def __exit__(self, *exc):
        self.stop()


class AcpHandle:
    """Drives `janito --acp` over stdio with a reader thread + queue."""

    def __init__(self, proc: subprocess.Popen, err_path: Path):
        self.proc = proc
        self.err_path = err_path
        self._queue: queue.Queue[str] = queue.Queue()
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()
        self.notifications: list[dict] = []

    def _pump(self):
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._queue.put(line)

    def send(self, payload: dict):
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def request(self, req_id: int, method: str, params: dict, *, timeout: float = 60.0) -> dict:
        self.send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(
                    f"ACP request {method}#{req_id} timed out; notifications so far: {self.notifications}"
                )
            try:
                line = self._queue.get(timeout=remaining)
            except queue.Empty:
                continue
            message = json.loads(line)
            if message.get("id") == req_id:
                return message
            self.notifications.append(message)

    def stop(self):
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()


class JanitoE2E:
    """Runs the real janito entry point in an isolated workspace/config."""

    RUN_TIMEOUT = 90.0

    def __init__(self, tmp_path: Path, fake: FakeLLMServer):
        self.tmp_path = tmp_path
        self.workspace = tmp_path / "ws"
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.config_dir = tmp_path / "cfg"
        self.fake = fake

    # -- environment / config ------------------------------------------------

    def _env(self, extra: dict | None = None) -> dict:
        env = dict(os.environ)
        env.pop("JANITO_WEB_TOKEN", None)
        env.pop("PYTHONPATH", None)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        if extra:
            env.update({k: str(v) for k, v in extra.items()})
        return env

    def configure_fake_provider(self):
        """Point config at the fake LLM using only public CLI flags."""
        result = self.run_cli(
            [
                "--set", "provider=custom",
                "--set", f"endpoint={self.fake.base_url}",
                "--set", "model=fake-model",
                "--set", "api-type=completions",
            ]
        )
        assert result.returncode == 0, result.stdout + result.stderr
        result = self.run_cli(["--set-api-key", "test-key", "--provider", "custom"])
        assert result.returncode == 0, result.stdout + result.stderr

    # -- subprocess drivers ---------------------------------------------------

    def run_cli(self, args: list[str], *, input_text: str | None = None,
                timeout: float = RUN_TIMEOUT, extra_env: dict | None = None):
        cmd = [sys.executable, "-m", "janito", "-c", str(self.config_dir), *args]
        try:
            return subprocess.run(
                cmd,
                cwd=str(self.workspace),
                env=self._env(extra_env),
                input=input_text,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AssertionError(
                f"janito {' '.join(args)} timed out after {timeout}s\n"
                f"stdout:\n{exc.stdout}\nstderr:\n{exc.stderr}"
            ) from exc

    def run_prompt(self, text: str, *flags: str, timeout: float = RUN_TIMEOUT):
        """Single-prompt run with the prompt piped on stdin."""
        return self.run_cli(list(flags), input_text=text, timeout=timeout)

    def start_web(self, *flags: str, host: str = "127.0.0.1", extra_env: dict | None = None) -> WebServerHandle:
        port = free_port()
        log_path = self.tmp_path / "web.stdout.log"
        env = self._env(
            {
                "JANITO_SESSIONS_DIR": str(self.tmp_path / "sessions"),
                **(extra_env or {}),
            }
        )
        # JANITO_WEB_TOKEN must be absent by default even if extra_env is
        # empty: _env already popped it; re-apply caller value if given.
        if extra_env and "JANITO_WEB_TOKEN" in extra_env:
            env["JANITO_WEB_TOKEN"] = str(extra_env["JANITO_WEB_TOKEN"])
        log_file = open(log_path, "ab")  # noqa: SIM115 - kept open for the child's lifetime
        proc = subprocess.Popen(
            [
                sys.executable, "-u", "-m", "janito",
                "-c", str(self.config_dir),
                *flags,
                "--web", "--web-host", host, "--web-port", str(port), "--no-web-open",
            ],
            cwd=str(self.workspace),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        return WebServerHandle(proc, port, log_path)

    def start_acp(self) -> AcpHandle:
        err_path = self.tmp_path / "acp.stderr.log"
        err_file = open(err_path, "ab")  # noqa: SIM115 - kept open for the child's lifetime
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "janito", "-c", str(self.config_dir), "--acp"],
            cwd=str(self.workspace),
            env=self._env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err_file,
            text=True,
            bufsize=1,
        )
        return AcpHandle(proc, err_path)
