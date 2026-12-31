# Configuration

Learn how to configure janito for your needs.

## Topics

- [Providers](providers.md) - Configure OpenAI, local servers, or custom providers
- [Provider Variants](variants.md) - Multiple configurations for the same provider (`<provider>-<word>`)
- [Secrets](secrets.md) - Manage API keys and sensitive credentials

## Configuration File

janito stores your configuration in `~/.config/janito/`. The main configuration file is `~/.config/janito/config.json`.

> **Automatic migration:** if an older `~/.janito/` directory exists, janito
> moves configuration to `~/.config/janito/` on startup unless you specify
> `-c`/`--config-dir`. Existing destination files are never overwritten.
> Conflicting files and home-directory workspace data (`session.json`,
> `sessions/`, `history.log`, `changes.jsonl` and `codesearch.db`) stay in
> `~/.janito/`. This keeps `janito -C` working from your home directory.
> Relative symlinks are adjusted to keep pointing to their targets.

> **Custom config directory:** Use `-c`/`--config-dir <dir>` to store *all* config
> (config, auth, secrets, MCP services and skills) in a different directory
> instead of `~/.config/janito`. For example: `janito -c ~/myconf --set provider=openai`.

> **Project-local config:** `./.janito` (the current working directory) is always
> resolved first, falling back to the global `~/.config/janito` directory. Use
> `-l`/`--local` to *store* config, API keys and secrets in `./.janito`
> instead of `~/.config/janito`; `--list-keys` / `--list-secrets` show both. For
> example: `janito -l --set model=gpt-6-luna`. The shell commands
> `/provider <name>` and `/model <name>` also persist their selection to the
> project-local `./.janito/config.json` (never the global one), so the next
> session in the same project resumes with the chosen provider/model.

### View Configuration

```bash
janito --show-config
```

### Configuration Options

These keys are stored in `~/.config/janito/config.json` (set them with `--set`).
Keys are *scoped* — `model`/`endpoint` live per provider and the model-level
keys per provider **and** model (see the note below and
[CLI Options — Configuration Keys](../reference/cli-options.md#configuration-keys)):

| Option | Scope | Description | Default |
|--------|-------|-------------|---------|
| `provider` | flat | Provider name (`openai`, `google`, `custom`, `alibaba`, `deepseek`, `minimax`, `meta`, `xiaomi`, `moonshot`, `zai`, `xai`, `mistral`, `anthropic`, `apertus`, `atria`, `opencode-go`, `openrouter`, `aiapi-network`) | `openai` |
| `model` | per provider | Model name | provider's built-in default model |
| `endpoint` | per provider | API endpoint URL (required for `custom` providers) | provider's built-in default |
| `max-input-tokens` | per provider/model | Maximum input tokens (context window) | model built-in |
| `max-output-tokens` | per provider/model | Maximum output tokens | model built-in |
| `effort` | per provider/model | Reasoning depth (`none`…`max`) | model built-in |
| `api-type` | per provider/model | API type (`Responses`, `Completions`, `Anthropic`, `DashScope`, `Gemini`) | model built-in default |
| `stateless-mode` | per provider/model | Whether the Responses API keeps conversation state server-side | model built-in default |
| `disabled-tools` | per provider/model | External tools hidden from the model (e.g. `WebSearch` when native server-side search exists; comma-separated or JSON list) | derived default (`WebSearch` for native-search models) |
| `used-files` | flat | Whether the end-of-turn `Used files` report is printed by the CLI/shell | `false` |
| `steering` | flat | Whether busy submissions steer the active turn (`false` queues them as follow-ups instead) | `true` |
| `reasoning-summary` | flat | Enable optional non-destructive live reasoning summaries (bool) | `false` |
| `reasoning-summary-provider` | flat | Provider for the summary model (falls back to the active provider) | unset |
| `reasoning-summary-model` | flat | Small model used to summarize reasoning; required when enabled | unset |
| `reasoning-summary-endpoint` | flat | Optional API base URL override for the summary model (`reasoning-summary-base-url` also accepted) | provider default |
| `reasoning-summary-api-key` | flat | Optional API key for the summary model (falls back to `JANITO_REASONING_SUMMARY_API_KEY`, then the provider's auth entry) | unset |
| `reasoning-summary-interval` | flat | Minimum seconds between scheduled summary refreshes | `5` |
| `reasoning-summary-window` | flat | Maximum characters of new reasoning tail sent per summary call | `4000` |
| `reasoning-summary-max-tokens` | flat | Maximum output tokens for the summary model | `120` |
| `reasoning-summary-timeout` | flat | Timeout in seconds for one summary call | `8` |
| `role` | flat | Role in the built-in system prompt; overridden by `-R/--role` | `software developer` |
| `system-prompt` | flat | Literal text used as the system prompt's `start` section | built-in base prompt |
| `system-prompt-file` | flat | Path to a file whose content becomes the `start` section (`~` is expanded, relative paths resolve against the working directory); wins over `system-prompt` when both are set | unset |

### Role (`role`)

**Choose a role that matches your task.** The role gives the model a useful
perspective and helps guide its terminology, priorities and level of detail.
For example, use `systems engineer` for infrastructure design or `technical
writer` for documentation. The default, `software developer`, suits coding
work; a task-appropriate role can make other responses more relevant.

```bash
janito -R "systems engineer" "Review this deployment design"
janito --role "technical writer" "Improve this user guide"
janito --set role="systems engineer"  # persist for future sessions
janito --get role                      # inspect the stored setting
janito --unset role                    # remove the configured override
janito -R "systems engineer" --show-system-prompt
```

Resolution order is **`-R/--role` > configured `role` > `software developer`**.
At startup, the line immediately below the version banner displays
`Janito role is <role>`, with the resolved role in bold green.
The CLI flag affects only the current run and does not change configuration.
The setting is global, not provider- or model-scoped, and follows normal
project-local configuration precedence. Removing a local override may expose
a global value; with no configured role, the built-in default applies.
Uppercase `-R` sets the role; lowercase `-r` still grants READ privilege.

The built-in prompt includes the resolved role before model requests:

```text
Your role is systems engineer.
```

This applies to single-prompt runs, interactive chat, and new web sessions
(e.g. `janito --web -R "systems engineer"`). It does not rewrite existing
conversations. Custom prompts supplied with `-S`, `system-prompt` or
`system-prompt-file` are used unchanged: their placeholders are not
interpolated and no role line is added. `-Z` disables the system prompt entirely.

A role is guidance, **not a permission setting or a guarantee of expertise**.
It does not grant tools or read/write/execute privileges. Continue to provide
clear task instructions and verify important results.

### System prompt (`system-prompt` / `system-prompt-file`)

```bash
janito --set system-prompt="You are a terse assistant"
janito --set system-prompt-file=~/agents/base-prompt.md
```

When set, the configured text becomes the system prompt's `start` section;
the `tools`, `skills`, `agents.md` and plugin sections stay unchanged.
`-S`/`--system-prompt`
overrides the config value for that run (without changing it), and
`-Z`/`--no-system-prompt` disables the prompt entirely. `--show-system-prompt`
and the shell `/prompt` command show the configured `start` section as part
of the default section table.

The `start` row of that table is labelled with its source so you can tell
where the prompt came from: `built-in` for the packaged base prompt, `-S`
for a `--system-prompt` override, `(config) <file>` when
`system-prompt-file` is set, and `(config) <config-file>:system-prompt`
when the literal `system-prompt` key is used. Sections without a label
(`tools`, `tools:<Toolname>`, `skills`, `agents.md`, `plugins:<name>`) keep
showing their name.

The `tools` section collects the usage hints that tools declare through their
`system_prompt_hint` class attribute (see the tool guide, `docs/TOOL.md`),
limited to the tools the session may actually use. It carries only the
`## Tool Usage Notes` heading; each hint lives in its own `tools:<Toolname>`
section right after it. All of them are omitted when no available tool
declares a hint.

By default (neither key set) the `start` section is the built-in base prompt,
shipped with janito as `janito/system-prompt.txt` — installed as package data
and read from the resource location each time the default prompt is built, so
editing the installed file (or the source-tree copy) is picked up without a
code change.

The file is read at session start (each new session re-reads it), so editing
the file is picked up by the next session. The path is validated when the
value is set (`janito --set system-prompt-file=...` rejects a missing file
with exit code 1) and again at startup, so a session never starts with a
broken path; the error names the key and path. An empty file falls back to the
built-in base prompt (like an empty `AGENTS.md`).

> **Note:** `system-prompt-file` is resolved from the merged config, so a
> checked-in `./.janito/config.json` can point the
> start section at a repository file. This mirrors the existing trust model
> that auto-loads a cwd `AGENTS.md` — only use local configs you trust.

At call time, when no model-scoped value is configured, janito falls back to
the provider/model's built-in limit (e.g. OpenAI's `gpt-6-luna`:
1,050,000 in / 128,000 out); the generic fallback used when even the model
has none is `128000` input / `100000` output.

> Provider base URLs are built in for known providers, so you normally only need `endpoint` for the `custom` provider. At runtime the endpoint is used directly as the API base URL. The model-level keys (`max-input-tokens`, `max-output-tokens`, `effort`, `api-type`, `stateless-mode`, `disabled-tools`) are stored per provider **and** model, under `providers.<provider>.models.<model>.<key>` in `config.json`.

### Disabled tools (`disabled-tools`)

```bash
janito --provider alibaba --set disabled-tools=WebSearch
janito --provider alibaba --set disabled-tools='["WebSearch"]'
janito --provider alibaba --unset disabled-tools
```

Models with native server-side search (Alibaba/Qwen, Meta Muse Spark) hide
the external `WebSearch` (Brave API) function tool by default so the model
uses its built-in search. Set `disabled-tools` to override per model (an
empty value re-enables every tool); the session tool list and the web
tool router both honor it.

### Used files report (`used-files`)

```bash
janito --set used-files=True
```

By default janito does **not** print the end-of-turn `Used files` report (the
list of files the tools read/wrote during the prompt). Set the flat
`used-files` key to `True` to enable it:

```bash
janito --set used-files=True   # or 1/yes/on
janito --unset used-files      # back to the default (off)
```

When enabled, the report is printed right before the token-usage summary at
the end of every turn (interactive shell, one-shot prompts, `/ask`). The
`/compact` compression call is the exception: it runs with the silent turn
observer, so it records the accounting row without rendering the used-files
report or the usage summary. The tracking itself always runs — the flag only
controls whether the report is displayed.

### Steering (`steering`)

```bash
janito --set steering=False   # restore the single-prompt behavior
janito --unset steering       # back to the default (on)
```

By default, text submitted while the agent is working **steers** the active
turn: it is added as model input at the next safe model/tool boundary (see
[Interactive mode](../usage/interactive-mode.md#steering-and-queued-follow-ups)
and [Web UI](../usage/web-ui.md)). Setting the flat `steering` key to `False`
disables steering everywhere and restores the previous single-prompt
behavior: busy submissions (Enter in the terminal, Enter/Queue in the web
chat, `mode=steer` WebSocket frames) are queued as separate follow-up turns
that run in submission order after the current turn completes. The composer
labels and shortcuts adapt: the terminal toolbar and the web button show
**Queue** instead of **Steer**. Tool questions and cancellation are unaffected.

### Reasoning summary (`reasoning-summary`)

```bash
janito --set reasoning-summary=True
janito --set reasoning-summary-provider=deepseek
janito --set reasoning-summary-model=deepseek-chat
# Optional overrides:
janito --set reasoning-summary-endpoint=https://api.deepseek.com
janito --set reasoning-summary-api-key=sk-...   # or JANITO_REASONING_SUMMARY_API_KEY
janito --set reasoning-summary-interval=5
janito --set reasoning-summary-window=4000
janito --set reasoning-summary-max-tokens=120
janito --set reasoning-summary-timeout=8
```

Off by default. When enabled, janito buffers the model's original reasoning,
periodically (and at turn end) asks the configured small model — with a clean
context, no tools and a short timeout — to refresh a summary in at most two
sentences, and emits summary updates that carry the character offset range in
the original reasoning. The original reasoning content is never modified or
replaced: the CLI prints the summary alongside the existing reasoning panel,
and the web UI shows a distinct summary card that opens/expands the original
reasoning and displays its offset reference. Summary updates are persisted in
a separate `reasoning_summary` assistant-message field (old sessions without
it continue to load normally). Only one summary call runs at a time; missing
configuration, provider errors and timeouts are silent and never block the
main turn. The flat keys above can alternatively be nested under a
`reasoning_summary` object in `config.json`.

## Configuration Priority

Configuration is resolved from local files — janito does **not** read any
`OPENAI_*` environment variables. Values are resolved in this order (later
overrides earlier):

1. Provider's built-in default (endpoint) / no default (model)
2. Configuration file (`~/.config/janito/config.json`; the project-local
   `./.janito/config.json` is always consulted first and its values
   override the global ones)
3. Command-line arguments (`--model`, `--provider`, `--set endpoint=...`)

API keys are read from the per-provider key stored in `~/.config/janito/auth.json`
(set with `--set-api-key <key> --provider <name>`). There is no environment
variable fallback, except the explicit optional
`JANITO_REASONING_SUMMARY_API_KEY` for the reasoning-summary model. Keys in
`./.janito/auth.json` always take precedence over
`~/.config/janito/auth.json`.

> **Note:** When using CLI arguments, `--set` and `--set-api-key` must be run as **separate commands**. They cannot be combined in a single invocation.

### Deleting an API key

If `janito --login` reports an existing OpenAI API key, run
`janito --delete-api-key --provider openai`, then re-run `janito --login`.

```bash
janito --delete-api-key --provider openai
janito --delete-api-key                     # Use the configured default provider
janito -l --delete-api-key --provider openai # Delete only the project-local key
```

`--delete-api-key` removes the provider's key without prompting from the selected
`auth.json`: the global config directory by default, the directory selected by
`--config-dir`, or `./.janito` with `--local`. Other providers, the configured
default provider, and OAuth credentials are unchanged. Use `--logout` to remove
OAuth credentials. Setting and deleting an API key cannot be combined.

The command exits with an error if no provider can be resolved, no key exists in
the selected file, or deletion fails. Deleting a local key may expose a global
fallback key; it does **not** remove that global key. Run without `--local` to
remove the global key separately.

> **Note:** If OAuth details are stored for OpenAI, `--set-api-key` is refused without prompting or changing credentials. Run `janito --logout --provider openai` first to switch to API-key authentication. Stored OpenAI OAuth details do not prevent setting keys for other providers.

> **Note:** If an API key is already stored for a provider, `--set-api-key` warns you and asks for confirmation before overwriting it.

> **Note:** `--set-api-key` targets the provider given with `--provider`. When `--provider` is omitted, the configured default provider is used (the `provider` value from `config.json`); if none is configured, janito exits with an error.

## Next Steps

- [Configure providers](providers.md) for different AI services
- [Manage secrets](secrets.md) securely
