"""Drive actual terminal escape sequences through the busy prompt."""

import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.input.ansi_escape_sequences import ANSI_SEQUENCES
from prompt_toolkit.output import DummyOutput

from janito.shell import InteractiveShell
from janito.shell.live_input import QUEUE_SEQUENCES, BusyComposer
from janito.llm_clients.turn_input import get_turn_input
from janito.tooling.prompting import get_prompt_handler


@pytest.fixture(autouse=True)
def _terminal(monkeypatch):
    # Exercise the full prompt_toolkit application even on headless CI.
    monkeypatch.setenv("TERM", "xterm-256color")


def test_dumb_terminal_runs_turn_without_starting_busy_reader(monkeypatch):
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.setattr("janito.shell.interactive.sys.stdin.isatty", lambda: True)
    monkeypatch.setattr(BusyComposer, "__enter__", Mock(side_effect=AssertionError))
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        execute = Mock(return_value=True)
        monkeypatch.setattr(shell, "_execute_turn", execute)
        shell._run_turn("prompt", tools=[])
        execute.assert_called_once_with("prompt", [])
        assert get_turn_input() is None


@pytest.mark.parametrize("key,mode", [
    ("\r", "steer"), ("\x1b[13;5u", "queue"),
    ("\x1b[27;5;13~", "queue"), ("\x1b\r", "queue"), ("\n", "queue"),
])
def test_busy_keys_route_to_correct_inbox_and_restore_input(key, mode):
    before = {key: ANSI_SEQUENCES.get(key) for key in QUEUE_SEQUENCES}
    previous_handler = get_prompt_handler()
    accepted = threading.Event()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        composer = BusyComposer(shell)
        submit = composer.control.submit

        def record(content, mode):
            result = submit(content, mode)
            accepted.set()
            return result

        composer.control.submit = record
        with composer as control:
            pipe.send_text("follow up" + key)
            assert accepted.wait(3)
            assert control.counts() == ((1, 0) if mode == "steer" else (0, 1))
        assert not composer._thread.is_alive()
    assert {key: ANSI_SEQUENCES.get(key) for key in QUEUE_SEQUENCES} == before
    assert get_prompt_handler() is previous_handler


def test_disabled_steering_composer_queues_enter_and_reports_queue_only_toolbar(monkeypatch, tmp_path):
    import janito.config_dir as config_dir_mod

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.json").write_text('{"steering": false}')
    monkeypatch.setattr(config_dir_mod, "_config_dir", config_dir)
    monkeypatch.chdir(tmp_path)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        composer = BusyComposer(shell)
        assert composer.control.steering_enabled is False
        accepted = threading.Event()
        submit = composer.control.submit

        def record(content, mode):
            result = submit(content, mode)
            accepted.set()
            return result

        composer.control.submit = record
        with composer as control:
            pipe.send_text("follow up\r")
            assert accepted.wait(3)
            assert control.counts() == (0, 1)
            toolbar_text = "".join(part for _, part in composer._toolbar())
            assert "steer" not in toolbar_text.lower()
            assert control.take_queued() == ["follow up"]
        assert not composer._thread.is_alive()


def test_empty_input_does_not_submit():
    composer = BusyComposer.__new__(BusyComposer)
    from janito.llm_clients.turn_input import TurnInput

    composer.control = TurnInput()
    composer._submit(SimpleNamespace(current_buffer=SimpleNamespace(text="  ")), "steer")
    assert composer.control.counts() == (0, 0)


def test_working_prompt_animates_dots_at_constant_width(monkeypatch):
    composer = BusyComposer.__new__(BusyComposer)
    clock = [1000.0]
    monkeypatch.setattr("janito.shell.live_input.time.monotonic", lambda: clock[0])
    composer._started = clock[0]
    labels = []
    for step in range(6):
        # Sample mid-bucket to avoid float boundaries at exact 0.4 multiples.
        clock[0] = 1000.0 + step * 0.4 + 0.2
        labels.append(composer._prompt_text())
    assert all(label.startswith("Working") for label in labels)
    # The ">" prompt indicator sits at a fixed column; constant rendered
    # width keeps the input cursor from jumping.
    assert all(label.endswith("> ") for label in labels)
    assert len({len(label) for label in labels}) == 1
    dots = [label.count(".") for label in labels]
    assert dots == [1, 2, 3, 1, 2, 3]


def test_ctrl_c_clears_pending_and_does_not_leave_an_input_thread():
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        composer = BusyComposer(shell)
        with composer as control:
            control.submit("pending")
            pipe.send_text("\x03")
            assert control.cancel_event.wait(3)
            assert control.counts() == (0, 0)
        assert not composer._thread.is_alive()


def test_tool_question_uses_busy_composer_instead_of_a_second_stdin_reader():
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        composer = BusyComposer(shell)
        with composer as control:
            answers = []
            question_ready = threading.Event()
            answered = threading.Event()
            original_ask = control.ask

            def ask():
                answers.append(original_ask("Which option?", on_question=lambda _: question_ready.set()))
                answered.set()

            thread = threading.Thread(target=ask)
            thread.start()
            try:
                assert question_ready.wait(3)
                pipe.send_text("option A\r")
                assert answered.wait(3)
            finally:
                control.cancel()
                thread.join(timeout=3)
            assert answers == ["option A"]
            assert control.counts() == (0, 0)


def test_shell_runs_fifo_followups_as_prompts_not_shell_commands(monkeypatch):
    submitted = threading.Event()
    original_submit = BusyComposer._submit

    def submit(composer, event, mode):
        original_submit(composer, event, mode)
        if composer.control.counts() == (1, 2):
            submitted.set()

    monkeypatch.setattr(BusyComposer, "_submit", submit)
    monkeypatch.setattr("janito.shell.interactive.sys.stdin.isatty", lambda: True)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        initial = iter(["original", None])
        monkeypatch.setattr(shell, "_get_user_input", lambda: next(initial))
        shell._run_shell_command = Mock()
        sent = []

        def turn(prompt, previous_messages, **_kwargs):
            sent.append(prompt)
            control = get_turn_input()
            previous_messages.append({"role": "user", "content": prompt})
            if prompt == "original":
                pipe.send_text("steering\r!not a shell command\x1b[13;5uqueued second\x1b[13;5u")
                assert submitted.wait(3)
                previous_messages.append({"role": "assistant", "content": "first response"})
                for content in control.take_steering():
                    previous_messages.append({"role": "user", "content": content})
            previous_messages.append({"role": "assistant", "content": "done"})
            assert control.take_steering(final=True) == []
            return "done"

        shell.run(turn, no_tools=True)
        assert sent == ["original", "!not a shell command", "queued second"]
        assert len(shell.history_turns) == 3
        assert [m["content"] for m in shell.messages_history].count("steering") == 1
        shell._run_shell_command.assert_not_called()


def test_unsubmitted_working_draft_is_preserved():
    draft_ready = threading.Event()
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        composer = BusyComposer(shell)
        def on_change(buffer):
            if buffer.text == "unfinished draft":
                draft_ready.set()

        composer.session.default_buffer.on_text_changed += on_change
        with composer:
            pipe.send_text("unfinished draft")
            assert draft_ready.wait(3)
        assert shell._input_draft == "unfinished draft"


def test_failed_turn_clears_existing_and_new_followups(monkeypatch):
    monkeypatch.setattr("janito.shell.interactive.sys.stdin.isatty", lambda: True)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        shell = InteractiveShell(model="test", no_history=True, commands=[])
        shell._queued_prompts.append("already queued")

        def fail(*_args):
            get_turn_input().submit("new followup", "queue")
            raise RuntimeError("provider failure")

        monkeypatch.setattr(shell, "_execute_turn", fail)
        with pytest.raises(RuntimeError):
            shell._run_turn("original")
        assert not shell._queued_prompts
        assert get_turn_input() is None
