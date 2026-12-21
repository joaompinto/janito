"""Thread-safe live input for a terminal turn, independent of its renderer."""

from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event, Lock


class TurnInput:
    """Accept steering until the final boundary, then route input to FIFO.

    With ``steering_enabled=False`` busy submissions never enter the
    steering inbox: they are routed to the FIFO follow-up queue instead,
    restoring the pre-steering single-prompt behavior.
    """

    def __init__(self, *, steering_enabled=True):
        self.cancel_event = Event()
        self.steering_enabled = steering_enabled
        self._lock = Lock()
        self._steering = deque()
        self._queued = deque()
        self._working = True
        self._question = None
        self._answer = None
        self._answered = Event()

    @property
    def question(self):
        with self._lock:
            return self._question

    def submit(self, content, mode="steer"):
        content = content.strip()
        if not content:
            return None
        with self._lock:
            if self.cancel_event.is_set():
                return None
            if self._question is not None:
                self._answer = content
                self._question = None
                self._answered.set()
                return "answer"
            if mode == "steer" and self._working and self.steering_enabled:
                self._steering.append(content)
                return "steer"
            self._queued.append(content)
            return "queue"

    def take_steering(self, *, final=False):
        """Seal the turn atomically when there is no final steering left."""
        with self._lock:
            self.raise_if_cancelled()
            prompts = list(self._steering)
            self._steering.clear()
            if final and not prompts:
                self._working = False
            return prompts

    def take_queued(self):
        with self._lock:
            prompts = list(self._queued)
            self._queued.clear()
            return prompts

    def counts(self):
        with self._lock:
            return len(self._steering), len(self._queued)

    def cancel(self):
        with self._lock:
            self.cancel_event.set()
            self._steering.clear()
            self._queued.clear()
            self._answered.set()

    def raise_if_cancelled(self):
        if self.cancel_event.is_set():
            raise KeyboardInterrupt

    def ask(self, question, *, on_question=None):
        """Let the existing busy composer answer a tool, not a second reader."""
        with self._lock:
            self.raise_if_cancelled()
            self._answered.clear()
            self._question = question
            self._answer = None
        if on_question is not None:
            on_question(question)
        self._answered.wait()
        self.raise_if_cancelled()
        return self._answer


_active_input = ContextVar("terminal_turn_input", default=None)


def get_turn_input():
    return _active_input.get()


@contextmanager
def turn_input_scope(control):
    token = _active_input.set(control)
    try:
        yield
    finally:
        _active_input.reset(token)
