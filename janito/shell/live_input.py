"""A terminal composer that stays available for the duration of a turn."""

import threading
import time
from contextlib import ExitStack
from contextvars import copy_context

from prompt_toolkit import PromptSession
from prompt_toolkit.input.ansi_escape_sequences import ANSI_SEQUENCES
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.patch_stdout import patch_stdout

from ..config_loaders import load_steering_enabled
from ..llm_clients.turn_input import TurnInput, turn_input_scope
from ..tooling.prompting import get_prompt_handler, set_prompt_handler

# prompt_toolkit otherwise decodes modifyOtherKeys Ctrl+Enter as plain Enter.
# Alt+Enter is also a deliberate fallback for terminals without modified keys.
QUEUE_SEQUENCES = ("\x1b[13;5u", "\x1b[27;5;13~")


class BusyComposer:
    """Keep rendering/input off the model/tool thread; join before idle input."""

    def __init__(self, shell):
        self.shell = shell
        self.control = TurnInput(steering_enabled=load_steering_enabled())
        self._ready = threading.Event()
        self._error = None
        self._stack = ExitStack()
        self._started = time.monotonic()
        kb = KeyBindings()

        @kb.add("enter")
        def steer(event):
            self._submit(event, "steer")

        @kb.add("escape", "enter")
        @kb.add("c-j")
        def queue(event):
            self._submit(event, "queue")

        @kb.add("c-c")
        @kb.add("c-d")
        def cancel(event):
            self.control.cancel()

        self.session = PromptSession(
            history=shell.session.history,
            style=shell.session.style,
            key_bindings=kb,
            bottom_toolbar=self._toolbar,
            refresh_interval=0.1,
        )

    def _submit(self, event, mode):
        buffer = event.current_buffer
        content = buffer.text.strip()
        accepted = self.control.submit(content, mode)
        if accepted is not None:
            buffer.append_to_history()
            buffer.reset()
            label = {"steer": "Steer · next model step", "queue": "Queued · after this turn", "answer": "Answer"}
            print(f"\n{label[accepted]}: {content}")

    def _toolbar(self):
        steer, queued = self.control.counts()
        if self.control.cancel_event.is_set():
            text = " Stopping · waiting for current work to stop safely "
        elif self.control.question is not None:
            text = " Enter: answer the tool's question · Ctrl+C: stop "
        elif self.control.steering_enabled:
            text = f" Enter: Steer · Ctrl+Enter / Alt+Enter: Queue · Ctrl+C: stop | {steer} steering, {queued} queued "
        else:
            text = f" Enter: Queue after this turn · Ctrl+C: stop | {queued} queued "
        return [("class:bottom-toolbar", text)]

    def _ask(self, question):
        return self.control.ask(question, on_question=self._show_question)

    @staticmethod
    def _show_question(question):
        print(f"\n{question}\nType your answer and press Enter.")

    def _prompt_text(self):
        """Animated ``Working... >`` label; dots cycle while the turn runs.

        Called by prompt_toolkit on every render (``refresh_interval`` keeps
        renders coming while idle). The dots are space-padded so the ``>``
        prompt indicator stays at a fixed column and the input cursor does
        not jump as the dots cycle.
        """
        dots = int((time.monotonic() - self._started) / 0.4) % 3 + 1
        return f"Working{'.' * dots}{' ' * (3 - dots)}> "

    def _read(self):
        try:
            self.session.prompt(
                self._prompt_text,
                default=self.shell._input_draft,
                handle_sigint=False,
                pre_run=self._ready.set,
            )
        except (KeyboardInterrupt, EOFError):
            self.control.cancel()
        except Exception as exc:  # noqa: BLE001 - cross-thread exception handoff
            self._error = exc
            self.control.cancel()
        finally:
            self._ready.set()

    def __enter__(self):
        for sequence in QUEUE_SEQUENCES:
            previous = ANSI_SEQUENCES.get(sequence)
            ANSI_SEQUENCES[sequence] = (Keys.Escape, Keys.ControlM)
            self._stack.callback(self._restore_sequence, sequence, previous)
        self._stack.enter_context(patch_stdout(raw=True))
        self._stack.enter_context(turn_input_scope(self.control))
        previous_handler = get_prompt_handler()
        set_prompt_handler(self._ask)
        self._stack.callback(set_prompt_handler, previous_handler)
        context = copy_context()
        self._thread = threading.Thread(
            target=lambda: context.run(self._read), name="janito-composer", daemon=True
        )
        self._thread.start()
        self._ready.wait()
        if self._error is not None:
            self._stack.close()
            raise self._error
        return self.control

    @staticmethod
    def _restore_sequence(sequence, previous):
        if previous is None:
            ANSI_SEQUENCES.pop(sequence, None)
        else:
            ANSI_SEQUENCES[sequence] = previous

    def __exit__(self, exc_type, exc, traceback):
        def close():
            self.shell._input_draft = self.session.default_buffer.text
            if self.session.app.is_running:
                self.session.app.exit(result="")

        try:
            loop = self.session.app.loop
            if self._thread.is_alive() and loop is not None and not loop.is_closed():
                loop.call_soon_threadsafe(close)
            self._thread.join()
        finally:
            self._stack.close()
        if exc_type is None and self._error is not None:
            raise self._error
