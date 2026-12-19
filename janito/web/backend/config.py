"""Web server runtime configuration built from CLI args."""

import os
from dataclasses import dataclass


def _resolve_model_from_config(provider: str | None) -> str | None:
    """Resolve the model from the config file for the given/active provider.

    Mirrors the runtime resolution used by the CLI: the model is ``--model``
    or, failing that, the provider's configured model (``<provider>.model``) in
    ``~/.config/janito/config.json``. No ``OPENAI_*`` environment variables are used.
    """
    try:
        from janito.config_loaders import load_model_from_config

        return load_model_from_config(provider)
    except (OSError, ValueError):
        return None


@dataclass
class WebServerConfig:
    """Runtime configuration for the web server, built from CLI args.

    Mirrors the logic in ``cli/chat.py::run_interactive_chat()`` for choosing
    system prompts and enabling toolsets.
    """

    # --- Server binding ---
    web_host: str = "127.0.0.1"
    web_port: int = 8080
    no_web_open: bool = False

    # --- AI / provider (resolved from auth store + config file) ---
    provider: str | None = None  # args.provider
    model: str | None = None  # args.model (or from provider config)
    # args.api_type -- overrides the provider's configured api-type for the
    # whole server run (like the CLI chat modes).  ``None`` = follow the
    # provider's configured api-type (the web Settings drawer's per-provider
    # combo, written to config.json) or its built-in default.
    api_type: str | None = None

    # Session-only provider override set from the chat-page topbar combo.
    # Unlike ``provider`` (which mirrors the persisted default), this is
    # never written to ``~/.config/janito/config.json``: it only affects this
    # running server and is lost on restart.  ``None`` means "no override"
    # (fall back to the persisted/default provider).
    session_provider: str | None = None

    # --- Session defaults (from CLI flags) ---
    thinking: bool = False  # -t / --thinking
    verbose: bool = False  # -v / --verbose
    no_history: bool = False  # --no-history

    # --- Session TTL (issue #93) ---
    # Seconds a session may stay idle before it is evicted from memory
    # (lazy reaping: dropped on access, transparently reloaded from disk).
    # ``0`` disables TTL expiry (the default). Ignored with --no-history.
    session_ttl: int = 0  # --web-session-ttl

    # Runtime thinking override set from the status-bar toggle (POST
    # /api/config/thinking). In-memory only — never written to
    # ~/.config/janito/config.json and lost on restart (like session_provider).
    # ``None`` = no override (follow the CLI flag, else the provider default).
    thinking_override: bool | None = None

    @property
    def effective_provider(self) -> str | None:
        """The provider in effect for the next prompt.

        Resolution order mirrors :attr:`effective_thinking`: the session-only
        combo override, then the CLI ``--provider``, then the persisted
        default provider.
        """
        from janito.general_config import get_active_provider

        return self.session_provider or self.provider or get_active_provider()

    @property
    def is_oauth(self) -> bool:
        """Whether the effective provider uses a ChatGPT OAuth session.

        Resolved here (web -> root is allowed) so the shared
        ``llm_adapters`` layer never reads the config/auth stores itself
        (issue #31); the adapters consume this flag as passed-in metadata.
        """
        try:
            from janito.runtime_config import oauth_session_active

            provider = self.effective_provider
            return bool(provider and oauth_session_active(provider))
        except Exception:  # noqa: BLE001 - display/helper must never raise
            return False

    @property
    def effective_thinking(self):
        """The thinking mode in effect for the next prompt.

        Resolution order: the runtime ``thinking_override`` (status-bar
        toggle) first, then the explicit ``--thinking`` CLI flag, then the
        effective provider's built-in ``thinking`` resolved for the
        **effective model** (``self.model``: the CLI ``--model``, else the
        provider's configured model, else its built-in default model).  The
        value may be a plain ``True`` flag (DeepSeek / Alibaba-Qwen, which
        reason by default) or a pass-through dict for providers with a
        structured thinking parameter (MiniMax-M3: ``{'type':
        'adaptive'}``); falsy means thinking is off.  The effective provider
        is the session-only combo override, else the CLI ``--provider``,
        else the persisted default.
        """
        if self.thinking_override is not None:
            return self.thinking_override
        if self.thinking:
            return True
        from janito.providers.registry import get_provider

        found = get_provider(self.effective_provider)
        return found.model_config(self.model).get("thinking", False) if found is not None else False

    def effective_tools_for(self, api_type: str):
        """The effective model's built-in (native) tools for an API type.

        Resolution order mirrors :attr:`effective_thinking`: the effective
        provider (session-only combo override, else the CLI ``--provider``,
        else the persisted default) resolved for the **effective model**
        (``self.model``: the CLI ``--model``, else the provider's configured
        model, else its built-in default model).  Returns the model's
        built-in ``tools`` entry for ``api_type`` from the provider config
        (e.g. alibaba's ``qwen3.8-max`` enables ``code_interpreter`` /
        ``web_search`` / ``web_extractor`` on the Responses API only), or
        ``None`` when the model declares no built-in tools for that API
        type.  These are not function tools: each ``type`` is enabled
        through request-body flags on the API call.
        """
        from janito.tooling.tools_registry import tools_loading_enabled

        if not tools_loading_enabled():
            return None
        from janito.providers.registry import get_provider

        found = get_provider(self.effective_provider)
        return found.tools(self.model, api_type=api_type) if found is not None else None

    # --- System prompt ---
    role: str | None = None  # -R / --role
    system_prompt: str | None = None  # -S "custom prompt"
    no_system_prompt: bool = False  # -Z
    no_tools: bool = False  # implied by -Z
    no_tasks: bool = False  # --no-tasks (tasks toolset disabled)
    no_plugins: bool = False  # --no-plugins (do not autoload ~/.config/janito/plugins)

    # --- Security ---
    auth_token: str | None = None  # from JANITO_WEB_TOKEN env

    # --- The original CLI args (for /api/config/cli display) ---
    cli_args: dict | None = None

    @classmethod
    def from_args(cls, args) -> "WebServerConfig":
        """Build config from parsed argparse.Namespace."""
        config = cls(
            web_host=getattr(args, "web_host", "127.0.0.1"),
            web_port=getattr(args, "web_port", 8080),
            no_web_open=getattr(args, "no_web_open", False),
            provider=getattr(args, "provider", None),
            model=getattr(args, "model", None) or _resolve_model_from_config(getattr(args, "provider", None)),
            api_type=getattr(args, "api_type", None),
            role=getattr(args, "role", None),
            thinking=getattr(args, "thinking", False),
            verbose=getattr(args, "verbose", False),
            no_history=getattr(args, "no_history", False),
            session_ttl=getattr(args, "web_session_ttl", 0),
            no_tasks=getattr(args, "no_tasks", False),
            no_plugins=getattr(args, "no_plugins", False),
            auth_token=os.getenv("JANITO_WEB_TOKEN"),
        )

        # Capture a subset of CLI args for the /api/config/cli endpoint
        config.cli_args = {
            k: getattr(args, k, None)
            for k in (
                "provider",
                "model",
                "api_type",
                "thinking",
                "verbose",
                "no_history",
                "read",
                "write",
                "exec",
                "role",
                "system_prompt",
                "no_system_prompt",
                "no_tools",
                "no_tasks",
                "no_plugins",
                "log",
                "web_host",
                "web_port",
                "no_web_open",
                "web_session_ttl",
                "web",
            )
        }

        # --no-tools: stop loading non-skill tools (skill tools stay enabled).
        # The registry is module-global, so applying it here keeps direct
        # WebServerConfig.from_args(...) constructions consistent with the
        # CLI path (__main__._setup_runtime already applied it before the
        # server starts).
        if getattr(args, "no_tools", False):
            from janito.tooling.tools_registry import (
                disable_skills,
                disable_tools_loading,
            )

            disable_tools_loading()
            disable_skills()

        # --no-tasks: stop loading the tasks toolset (StartTask/StopTask/
        # WaitForTask/ListTasks).  Everything else -- and the skill tools --
        # stays enabled.  Applied like --no-tools so direct constructions are
        # consistent with the CLI path.
        if getattr(args, "no_tasks", False):
            from janito.tooling.tools_registry import disable_toolset

            disable_toolset("tasks")

        # System prompt resolution (mirrors cli/chat.py logic)
        if getattr(args, "system_prompt", None):
            config.system_prompt = args.system_prompt
        elif getattr(args, "no_system_prompt", False):
            config.no_system_prompt = True
            config.no_tools = True
        # else: default prompt resolved at session creation time

        return config

    def get_effective_system_prompt(self) -> str | None:
        """Resolve the system prompt for new sessions.

        Shared with ``cli/chat.py`` via :class:`janito.session_setup.SessionSetup`.
        """
        from janito.session_setup import SessionSetup

        return SessionSetup(
            system_prompt=self.system_prompt,
            no_system_prompt=self.no_system_prompt,
            role=self.role,
        ).effective_system_prompt()

    def apply_toolsets(self) -> None:
        """Enable toolsets based on CLI flags.

        Shared with ``cli/chat.py`` via :class:`janito.session_setup.SessionSetup`.
        Called once at server startup.
        """
        from janito.session_setup import SessionSetup

        # The janitoweb toolset (CreateSVG, ...) is web-only and always
        # loaded when the server runs in --web mode.  See issue #11.
        SessionSetup().enable_toolsets(extra=["janitoweb"])
