# Testing guidelines: behavior over strings

453 exact-string pins were found in `tests/` (audit Sept 2026, 112 files).
String assertions duplicate the implementation: any reword breaks the suite
with zero logic bug. Prefer state and behavior assertions.

## Rules

1. **Assert state, not rendering.** `shell.provider`, `messages_history`,
   `get_config_value()`, `accounting.get_records()`, `TurnInfo` fields,
   mock calls, `table.row_count`, return values.
2. **One smoke assert per renderer.** A command that prints may assert
   `handle() is True` + `out.strip() != ""` (+ at most one stable header
   such as `"Current provider:"`). Do not pin every word, row, or sentence.
3. **Drive expectations from the source of truth.** If `/help` must list
   every command, loop over `get_registered_commands()` instead of
   hardcoding `"/tools"`, `"List all loaded tools"`, ... New commands then
   pass without editing the test.
4. **Error paths: assert kind + no side effects.** `handle() is True`,
   config/state unchanged, and at most `"error" in out.lower()`. Never pin
   the full `"Unknown provider 'x'"` sentence in every test — pin it once,
   if at all.
5. **Command matching/registration: use shared helpers.** `tests/conftest.py`
   provides `assert_command_registered(name)` and
   `assert_command_matching(handler_or_cls, name)`. Do not copy the
   `name == /x`, `/X`, whitespace, `/other is False` block into every file.
6. **Numbers over words for usage/accounting.** Assert
   `row["input_tokens"] == 180`, `u.turn_input == 60`, not `"In: 60/65.5k"`.

## Examples

Bad (duplicates copy):

```python
assert "Provider switched to 'deepseek'" in out
assert "Conversation history cleared (provider changed)." in out
```

Good (behavior):

```python
assert shell.provider == "deepseek"
assert shell.messages_history == [{"role": "system", "content": "sys"}]
assert get_config_value("provider") is None
```

Bad (pins every description):

```python
assert "List all loaded tools" in out
assert "Exit the chat session" in out
```

Good (registry-driven smoke):

```python
for cmd in get_registered_commands():
    assert cmd.name in out
```

## Parallel execution (pytest-xdist, default)

The suite runs multiprocess-parallel by default (`tox` uses
`pytest tests/ -n auto`; ~2x faster: 26s serial vs ~11-15s parallel
for 1502 tests). `pytest-xdist` is in the dev dependencies.

```bash
pytest tests/ -n auto -q        # default scheduling (test-level)
pytest tests/ -n auto --dist loadfile -q  # file-level (keeps each file on one worker)
pytest tests/ -q -n 0           # force serial (e.g. when debugging ordering)
```

- Multiprocess (`pytest-xdist`) isolates `tmp_path`,
  `monkeypatch.chdir`, FastAPI `TestClient` (port 0) per worker, and
  `tests/conftest.py::_isolate_process_global_state` snapshots/restores
  the remaining process globals (`running_privileges`, the tools
  registry, the config-dir override) around every test — workers run
  many files sequentially in one process, so without this a leaked
  global in one file breaks another depending on scheduling. Fixed
  Sept 2026: `test_patch_api_type_empty_clears_override` seeded a
  flat `"openai.api-type"` key nothing reads (real key is model-scoped
  `openai.models.gpt-6-luna.api-type`) and only passed on leftover
  state; `test_tools_endpoint_shape` saw a privilege-filtered registry
  leaked from another file.
- Multithreading (`pytest-run-parallel` / `pytest-parallel`) is NOT
  safe: `os.chdir` / `Path.cwd()`-dependent local mode (`./.janito`),
  the `janito.config_dir` module globals, and raw
  `tempfile.mkdtemp + set_config_dir` fixtures would race between
  threads. Do not enable thread-based parallelism.
- Keep tests isolated: use `tmp_path` + `monkeypatch.chdir` (not raw
  `os.chdir`), prefer `monkeypatch.setenv` over `os.environ[...]`,
  never write to fixed shared paths or ports, and reset module
  globals (config dir, registries) in fixtures so files stay
  order-independent. When adding a new process-global, extend the
  conftest snapshot.

## End-to-end tests (`tests/e2e/`)

`tests/e2e/` runs the shipped entry point (`python -m janito`) as a real
subprocess in a throwaway workspace/config dir, against a scripted fake
OpenAI-compatible server (`tests/e2e_harness.py::FakeLLMServer`, loopback
only, ephemeral port; the `fake_llm`/`e2e` fixtures are registered in
`tests/conftest.py` — the harness must not move into a subdirectory
`conftest.py`, which would shadow the root conftest module that tests
import helpers from). No janito internals are imported by these tests, no
network leaves the machine, and no real API key is needed.

Covered surfaces:

- **CLI (stdin single-prompt mode):** text answer, tool-call round-trips
  that write real files, privilege gating (explicit `-r` withholds the
  tool schema *and* refuses the call at execution; the no-flag default is
  full privileges with a warning), provider 401 handling, missing-config
  fail-fast, `-C` misuse, and the `--set`/`--get`/`--set-api-key`/
  `--show-config`/`--version` commands.
- **Interactive CLI (POSIX pseudo-terminal):** send Ctrl+C while a real
  `RunPythonCode` tool is waiting on a loopback socket. Check that the next
  tool in the batch never writes its file and the next prompt starts clean.
  Run a `TERM=dumb` session, migrate a temporary home's linked configuration,
  then restart with `-C` and check the earlier exchange reaches the model.
- **Web (`--web` subprocess):** `/health`, page serving, vendored assets,
  a full WebSocket chat round-trip that executes a tool on disk, and the
  `JANITO_WEB_TOKEN` login flow.
- **Browser (headless Chrome/Chromium):** sign in, check rendered Markdown,
  queue a follow-up and steer while `AskUser` holds a turn open, then close
  the WebSocket. Check that reconnect preserves the draft, discards pending
  submissions and permits a retry. Verify the model request and saved session.
- **Steer and Queue in both interfaces:** while a tool is running, queue two
  follow-ups and then steer. The terminal sends Ctrl+Enter and Enter; Chromium
  exercises the Queue and Steer buttons and Ctrl+Enter. After the tool returns,
  compare all four model requests with the saved transcript. The steering
  instruction must follow the tool result in the original turn, and each
  follow-up must start a separate turn in submission order. Check the terminal
  snapshot's turn offsets and the browser's WebSocket events for those boundaries.
- **ACP (`--acp` subprocess):** `initialize` → `session/new` →
  `session/prompt` over stdio JSON-RPC, including a tool call and the
  unknown-session error.

Adding a scenario: script the model with
`fake_llm.script_text(...)` / `script_tool_call(name, arguments)` /
`script_http_error(status, message)` (one round per model request;
when the script runs out the fake answers 500 so unexpected extra calls
fail loudly), point janito at it with `e2e.configure_fake_provider()`,
then drive it with `e2e.run_prompt(...)`. Assert on disk state, exit
codes and the requests recorded in `fake_llm.requests` — not on rendered
prose (same rules as above). Every subprocess has a timeout and is
terminated by the fixture, so a hung turn fails one test instead of the
suite. Not covered on `main`: the interactive TTY shell (needs a PTY;
prompt_toolkit), which remains covered by the in-process shell tests.

### Running the end-to-end tests locally

CI runs the whole suite once in the dedicated `E2E` job on Python 3.12
(see below). To run the same scenarios from any checkout, use Node.js 20+
and a local Chrome or Chromium executable:

```bash
uv sync --frozen --extra web --group dev
npm ci --prefix tests/e2e/browser --ignore-scripts
JANITO_E2E_BROWSER=/path/to/chromium uv run --no-sync pytest tests/e2e/ -q
```

The browser scenarios skip when `JANITO_E2E_BROWSER` is unset. Setting it
requires a working browser and the locked Playwright dependency. The tests
use temporary profiles, workspaces and provider credentials.

### How CI runs E2E, Web JS, and PR checks

- **`E2E` job (once, Python 3.12):** `tests/e2e/` is excluded from the
  5-version unit matrix (`--ignore=tests/e2e`). Each test spawns several
  real `python -m janito` subprocesses (~5s import each; the 16 tests took
  282s serially), and subprocess coverage is invisible to the parent
  `--cov` gate — running them per Python version only multiplied cost.
  The job uploads its JUnit report (`junit-e2e.xml`) as an artifact on
  every run. Terminal/browser scenarios must be added to this job (or a
  sibling) rather than the matrix when they land.
- **`Web JS` job:** `node --check` over `janito/web/frontend/js/*.js` plus
  `node --test tests/web/composer.test.cjs` (no dependencies, <1s). These
  previously ran in no CI job at all, so frontend syntax/behavior could
  regress behind a green Python suite.
- **`PR checks (title/changelog)` job** (`.github/workflows/pr-checks.yml`,
  logic in `scripts/pr_checks.py`): fails PRs whose title is not a
  Conventional Commit or that change `janito/`/`tests/` without updating
  `CHANGELOG.md`; posts one sticky summary comment and applies path-based
  labels (`web`, `shell`, `llm`, `tools`, `mcp`, `e2e`, `tests`, `ci`,
  `docs`) on **every** PR, same-repo and fork alike: the workflow uses
  `pull_request_target` (base-repo context, write token) but checks out
  only the base branch and fetches PR data via the API, so no PR-head
  code is ever executed. It becomes active for a PR only once it is on
  the base branch. Run it locally with
  `python3 scripts/pr_checks.py --title "fix: x" --files <changed-files.txt>`.
- All jobs have `timeout-minutes` and PR runs cancel superseded runs
  (`concurrency`), so a hung subprocess fails one job instead of burning
  the runner.

Run the E2E suite locally with `uv run pytest tests/e2e/ -q` (expect
minutes, not seconds — that cost is the real-process fidelity).

### Web configuration tests

Use function-scoped app/client fixtures when tests mutate configuration.
Each case should set its own config directory and change to its own `tmp_path`
so workspace-local settings and sessions cannot leak across cases. The shared
autouse fixture restores the config-directory globals after each test.
For model-scoped settings, obtain the current default from the provider
registry and build keys with `model_scoped_config_key`; do not pin a model
name that can become stale when provider defaults change.
