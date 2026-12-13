"""
MCP transport using stdio (local subprocess communication).
"""

import collections
import logging
import queue
import shlex
import subprocess
import threading
import time
from typing import Any

from .base import MCPTransport
from .protocols import (
    RequestTimeoutError,
    build_notification,
    build_request,
    extract_result,
    get_initialize_params,
    parse_message,
    serialize_message,
    validate_initialize_response,
)

logger = logging.getLogger(__name__)

# How many recent stderr lines to keep in the bounded debug buffer.
STDERR_LOG_LINES = 200


class StdioTransport(MCPTransport):
    """
    MCP transport using stdio (local subprocess).

    Communicates with an MCP server by spawning a subprocess
    and exchanging JSON-RPC messages via stdin/stdout.
    """

    def __init__(self, command: str | list[str], env: dict[str, str] = None):
        """
        Initialize stdio transport.

        Args:
            command: The command to execute, either a single string (e.g.
                "python -m mcp.server") or a pre-split argv list. Strings are
                split with :func:`shlex.split` so multi-word commands are
                passed to the subprocess correctly without ``shell=True``.
            env: Optional environment variables to pass to the subprocess
        """
        if isinstance(command, str):
            # Commands are stored/configured as a single string (e.g. by the
            # /mcp add command); split it into argv so Popen receives the
            # program and its arguments separately.
            command = shlex.split(command)
        self.command = command
        self.env = env or {}
        self.process: subprocess.Popen | None = None
        self._request_id = 0
        self._lock = threading.Lock()
        self._response_queues: dict[int, queue.Queue] = {}
        self._notification_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        # Bounded buffer of the server's most recent stderr lines, drained by
        # a background thread so an over-verbose server can never fill the OS
        # pipe buffer and deadlock the request/response cycle.
        self._stderr_lines: collections.deque[str] = collections.deque(maxlen=STDERR_LOG_LINES)
        self._running = False

    @property
    def is_connected(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def connect(self) -> bool:
        """Start the subprocess and initialize the MCP connection."""
        if self.is_connected:
            return True

        try:
            # Start the subprocess
            env = {**subprocess.os.environ.copy(), **self.env}
            self.process = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                text=True,
                bufsize=1,
            )

            # Start notification handler thread
            self._running = True
            self._notification_thread = threading.Thread(target=self._read_loop)
            self._notification_thread.daemon = True
            self._notification_thread.start()

            # Drain stderr in the background too: a server that writes more
            # to stderr than the OS pipe buffer holds would otherwise block
            # on the write and never answer requests (see _stderr_loop).
            self._stderr_thread = threading.Thread(target=self._stderr_loop)
            self._stderr_thread.daemon = True
            self._stderr_thread.start()

            # Brief pause for thread startup
            time.sleep(0.1)

            # Send initialize request
            result = self._send_request_sync("initialize", get_initialize_params())
            validate_initialize_response(result)

            logger.info(f"Connected to MCP server: {self.command}")

            # Send initialized notification
            self._send_notification("initialized", {})

            return True

        except Exception as e:  # noqa: BLE001 - intentional boundary, log/convert and continue
            logger.error(f"Failed to connect to MCP server: {e}")
            self.disconnect()
            return False

    def disconnect(self) -> None:
        """Terminate the subprocess and clean up."""
        self._running = False

        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
            except Exception as e:  # noqa: BLE001 - intentional boundary, log/convert and continue
                logger.debug(f"Error during disconnect: {e}")
            # Give the stderr drain thread a moment to hit EOF and exit;
            # safe to skip if it is stuck on a non-terminating server.
            if self._stderr_thread:
                self._stderr_thread.join(timeout=1)
                self._stderr_thread = None
            self.process = None

        self._response_queues.clear()
        logger.info(f"Disconnected from MCP server: {self.command}")

    def _read_loop(self) -> None:
        """Background thread to read messages from stdout."""
        while self._running and self.is_connected:
            try:
                line = self.process.stdout.readline()
                if not line:
                    break

                message = parse_message(line)
                if message is None:
                    continue

                self._dispatch_message(message)

            except Exception as e:  # noqa: BLE001 - intentional boundary, log/convert and continue
                logger.debug(f"Error reading from MCP server: {e}")

    def _stderr_loop(self) -> None:
        """Background thread to drain the server's stderr into a bounded buffer.

        stderr is a pipe that nobody reads: if the server writes more than the
        OS pipe buffer can hold (~64 KiB on Linux) it blocks on the write and
        stops serving requests, deadlocking the transport. Draining in a
        background thread keeps the server unblocked while preserving its
        diagnostics - each line is appended to the bounded
        ``_stderr_lines`` buffer and logged at DEBUG level.
        """
        while self._running and self.is_connected:
            try:
                line = self.process.stderr.readline()
                if not line:
                    break
                line = line.rstrip("\n")
                if line:
                    self._stderr_lines.append(line)
                    logger.debug("MCP server stderr: %s", line)
            except Exception as e:  # noqa: BLE001 - intentional boundary, log/convert and continue
                logger.debug(f"Error reading stderr from MCP server: {e}")
                break

    def _dispatch_message(self, message: dict) -> None:
        """
        Route a message to appropriate handler.

        Args:
            message: Parsed JSON-RPC message
        """
        if "id" not in message:
            # Notification - no response needed
            self._handle_notification(message.get("method", ""), message.get("params", {}))
        elif message["id"] in self._response_queues:
            # Response to a request we sent
            self._response_queues[message["id"]].put(message)

    def _handle_notification(self, method: str, params: dict) -> None:
        """Handle incoming notification from the server."""
        logger.debug(f"Received notification: {method}")

    def _send_request_sync(self, method: str, params: dict = None) -> dict:
        """
        Send a request and wait for response (blocking).

        Args:
            method: RPC method name
            params: Optional parameters

        Returns:
            The result from the server

        Raises:
            RequestTimeoutError: If response not received in time
            MCPError: If server returns an error
        """
        response_id = self._send_request_async(method, params)

        try:
            result_queue = self._response_queues.get(response_id)
            if result_queue:
                response_message = result_queue.get(timeout=30)
                del self._response_queues[response_id]
                return extract_result(response_message)
        except queue.Empty:
            raise RequestTimeoutError(f"Request {method} timed out") from None

        return {}

    def _send_request_async(self, method: str, params: dict = None) -> int:
        """
        Send a request asynchronously.

        Args:
            method: RPC method name
            params: Optional parameters

        Returns:
            The request ID

        Raises:
            ConnectionError: If not connected
        """
        if not self.is_connected:
            raise ConnectionError("Not connected to MCP server")

        with self._lock:
            self._request_id += 1
            request_id = self._request_id

        request = build_request(request_id, method, params)
        self._response_queues[request_id] = queue.Queue()

        self.process.stdin.write(serialize_message(request))
        self.process.stdin.flush()

        logger.debug(f"Sent request: {method}")
        return request_id

    def _send_notification(self, method: str, params: dict = None) -> None:
        """Send a notification (no response expected)."""
        if not self.is_connected:
            return

        notification = build_notification(method, params)
        self.process.stdin.write(serialize_message(notification))
        self.process.stdin.flush()
        logger.debug(f"Sent notification: {method}")

    def send_request(self, method: str, params: dict = None) -> Any:
        """Send a JSON-RPC request and return the response."""
        return self._send_request_sync(method, params)

    def send_notification(self, method: str, params: dict = None) -> None:
        """Send a JSON-RPC notification."""
        self._send_notification(method, params)
