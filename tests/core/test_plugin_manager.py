"""Tests for the plugin framework (janito.plugin_manager).

Covers the ``--plugin`` / ``--list-plugins`` CLI flags, contract validation,
scoped ``sys.path`` handling, and registration of plugin tools, commands and
system-prompt sections.  Also exercises loading the real codesearch plugin
(``../plugins/janito-codesearch-plugin``) end-to-end.
"""

import sys
from pathlib import Path

import pytest

import janito.plugin_manager as plugin_manager
from janito.tooling.tools_registry import get_all_tool_schemas

REPO_ROOT = Path(__file__).resolve().parent.parent

# The real codesearch plugin, now maintained outside the repo as a sibling
# of the janito checkout (a sibling "plugins" collection).
CODESEARCH_PLUGIN_DIR = REPO_ROOT.parent / "plugins" / "janito-codesearch-plugin"

# Toy plugin source implementing the full contract.
TOY_PLUGIN_SRC = '''\
from janito.shell.cmds.base import CmdHandler
from janito.tooling import BaseTool
from janito.tooling.decorator import tool

name = "toyplugin"


def on_start():
    print("toy on_start ran")
    return None


SYSTEM_PROMPT = "You have access to the toy plugin."


@tool(permissions="r")
class ToyTool(BaseTool):
    """Toy plugin tool - answers with the query."""

    def run(self, query: str) -> dict:
        return {"success": True, "query": query, "plugin": "toy"}


class ToyCmd(CmdHandler):
    """Command handler for /toy."""

    @property
    def name(self):
        return "/toy"

    def handle(self, shell, user_input: str) -> bool:
        return user_input.lower().startswith("/toy")


TOOLS = [ToyTool]
CMD_HANDLERS = [ToyCmd]
'''


@pytest.fixture(autouse=True)
def _restore_global_state():
    """Isolate the module-level plugin state (prompt sections, registry,
    commands, loaded plugins) between tests."""
    import janito.system_prompt as system_prompt_mod
    from janito.shell.cmds import registry as cmds_registry
    from janito.tooling import tools_registry

    saved_sections = list(system_prompt_mod.SYSTEM_PROMPT_MANAGER._sections)
    saved_loaded = list(plugin_manager.LOADED_PLUGINS)
    saved_commands = list(cmds_registry._commands)
    saved_tools = set(tools_registry.AVAILABLE_TOOLS)

    system_prompt_mod.SYSTEM_PROMPT_MANAGER._sections = list(saved_sections)
    plugin_manager.LOADED_PLUGINS = list(saved_loaded)

    yield

    # Restore prompt sections, loaded-plugins list and command registry.
    system_prompt_mod.SYSTEM_PROMPT_MANAGER._sections = list(saved_sections)
    plugin_manager.LOADED_PLUGINS = list(saved_loaded)
    cmds_registry._commands = list(saved_commands)
    # Drop any tools a plugin registered (e.g. ToyTool / CodeSearch).
    for name in list(tools_registry.AVAILABLE_TOOLS):
        if name not in saved_tools:
            tools_registry.AVAILABLE_TOOLS.pop(name, None)


# Toy plugin with a failing on_start.
FAILING_PLUGIN_SRC = """\
name = "failing"


def on_start():
    return "index build failed"
"""

# Toy plugin missing required symbols.
INCOMPLETE_PLUGIN_SRC = """\
name = "incomplete"
"""


def _purge_module(name: str) -> None:
    """Remove a plugin package and its submodules from sys.modules."""
    for mod in list(sys.modules):
        if mod == name or mod.startswith(name + "."):
            del sys.modules[mod]


@pytest.fixture()
def toy_plugin(tmp_path):
    """Create a toy plugin package in a temp dir."""
    plugin_dir = tmp_path / "toyplugin"
    plugin_dir.mkdir()
    (plugin_dir / "__init__.py").write_text(TOY_PLUGIN_SRC, encoding="utf-8")
    _purge_module("toyplugin")
    yield plugin_dir
    _purge_module("toyplugin")


def _plugin_names(plugin_list):
    return [p.name for p in plugin_list]


# ---------------------------------------------------------------------------
# CLI flags
# ---------------------------------------------------------------------------


def test_parser_exposes_plugin_flags():
    from janito.cli.parser import create_parser

    args = create_parser().parse_args(
        [
            "--plugin",
            "../plugins/janito-codesearch-plugin",
            "--plugin",
            "plugins/other",
            "prompt",
        ]
    )
    assert args.plugin == [
        "../plugins/janito-codesearch-plugin",
        "plugins/other",
    ]

    args = create_parser().parse_args(["--list-plugins"])
    assert args.list_plugins is True


def test_parser_exposes_install_plugin_and_no_plugins_flags():
    from janito.cli.parser import create_parser

    args = create_parser().parse_args(["--install-plugin", "https://github.com/user/plugin-repo"])
    assert args.install_plugin == "https://github.com/user/plugin-repo"

    args = create_parser().parse_args(["--no-plugins", "prompt"])
    assert args.no_plugins is True

    args = create_parser().parse_args(["prompt"])
    assert args.no_plugins is False


def test_parser_exposes_uninstall_plugin_flag():
    from janito.cli.parser import create_parser

    args = create_parser().parse_args(["--uninstall-plugin", "janito-codesearch-plugin"])
    assert args.uninstall_plugin == "janito-codesearch-plugin"

    args = create_parser().parse_args(["prompt"])
    assert args.uninstall_plugin is None


# ---------------------------------------------------------------------------
# Loading and contract validation
# ---------------------------------------------------------------------------


def test_load_plugin_registers_content(toy_plugin, monkeypatch):
    """A valid plugin registers its tool, command and system-prompt text."""
    from janito.shell.cmds import get_registered_commands
    from janito.system_prompt import sync_default_sections

    monkeypatch.setattr(plugin_manager, "LOADED_PLUGINS", [])
    plugin = plugin_manager.load_plugin(toy_plugin)

    assert plugin.loaded
    assert plugin.name == "toyplugin"
    assert plugin.load_error is None

    # Tool registered in the tools registry.
    schemas = get_all_tool_schemas()
    names = {s["function"]["name"] for s in schemas}
    assert "ToyTool" in names

    # Command registered with the shell.
    command_names = [c.name for c in get_registered_commands()]
    assert "/toy" in command_names

    # System prompt text appended as a plugin section.
    assert "You have access to the toy plugin." in sync_default_sections().render()


def test_load_plugin_prints_loading_message(toy_plugin, capsys):
    """load_plugin prints \"Loading plugin <name>\" with end=\"\" then \"OK\"."""
    plugin_manager.load_plugin(toy_plugin)

    out = capsys.readouterr().out
    # end="" means no newline after the loading message: whatever is printed
    # next (here the toy plugin's own on_start output) is appended directly.
    assert out.startswith("Loading plugin toyplugin")
    assert " OK" in out
    assert out.rstrip().endswith("OK")


def test_load_plugin_prints_failed_message(tmp_path, capsys):
    """A failing plugin prints \"Loading plugin <name> FAILED: <reason>\"."""
    plugin_dir = tmp_path / "failing"
    plugin_dir.mkdir()
    (plugin_dir / "__init__.py").write_text(FAILING_PLUGIN_SRC, encoding="utf-8")
    _purge_module("failing")

    plugin_manager.load_plugin(plugin_dir)

    out = capsys.readouterr().out
    assert "error" in out.lower() or "FAILED" in out


def test_main_prints_version_banner_before_loading_plugins(toy_plugin, monkeypatch, capsys):
    """main() shows the version banner before any plugin loading message."""
    import janito.__main__ as main_mod
    from janito.__main__ import main

    monkeypatch.setattr(main_mod, "migrate_legacy_config_dir", lambda: False)
    monkeypatch.setattr(
        sys,
        "argv",
        ["janito", "--no-plugins", "--plugin", str(toy_plugin), "--list-plugins"],
    )
    rc = main()

    assert rc == 0
    out = capsys.readouterr().out
    assert "Loading plugin toyplugin" in out
    assert "Janito" in out
    assert out.index("Janito") < out.index("Loading plugin")
    _purge_module("toyplugin")


def test_load_plugin_restores_sys_path(toy_plugin):
    """sys.path is byte-identical before and after loading a plugin."""
    before = list(sys.path)
    plugin_manager.load_plugin(toy_plugin)
    assert sys.path == before


def test_load_plugin_captures_on_start_error(tmp_path):
    """A failing on_start records the error but does not raise."""
    plugin_dir = tmp_path / "failing"
    plugin_dir.mkdir()
    (plugin_dir / "__init__.py").write_text(FAILING_PLUGIN_SRC, encoding="utf-8")
    _purge_module("failing")

    plugin = plugin_manager.load_plugin(plugin_dir)

    assert not plugin.loaded
    assert plugin.load_error == "index build failed"


# Toy plugin with a failing on_start that still contributes content; none of
# it may be registered (tools / commands / system prompt).
FAILING_CONTENT_PLUGIN_SRC = TOY_PLUGIN_SRC.replace(
    '    print("toy on_start ran")\n    return None\n',
    '    return "missing required secret: gmail_username"\n',
)


def test_load_plugin_failing_on_start_registers_no_content(tmp_path, monkeypatch):
    """A failing on_start prevents tools/commands/system-prompt registration."""
    from janito.shell.cmds import get_registered_commands
    from janito.system_prompt import sync_default_sections

    plugin_dir = tmp_path / "failing_content"
    plugin_dir.mkdir()
    (plugin_dir / "__init__.py").write_text(FAILING_CONTENT_PLUGIN_SRC, encoding="utf-8")
    _purge_module("failing_content")
    monkeypatch.setattr(plugin_manager, "LOADED_PLUGINS", [])

    plugin = plugin_manager.load_plugin(plugin_dir)

    assert not plugin.loaded
    assert plugin.load_error == "missing required secret: gmail_username"

    # No tool registered from the failing plugin.
    schemas = get_all_tool_schemas()
    assert "ToyTool" not in {s["function"]["name"] for s in schemas}

    # No command registered.
    assert "/toy" not in [c.name for c in get_registered_commands()]

    # No system-prompt section contributed.
    assert "You have access to the toy plugin." not in sync_default_sections().render()

    _purge_module("failing_content")


def test_load_plugin_missing_contract(tmp_path):
    """Missing required symbols produce a load error."""
    plugin_dir = tmp_path / "incomplete"
    plugin_dir.mkdir()
    (plugin_dir / "__init__.py").write_text(INCOMPLETE_PLUGIN_SRC, encoding="utf-8")
    _purge_module("incomplete")

    plugin = plugin_manager.load_plugin(plugin_dir)

    assert not plugin.loaded
    assert plugin.load_error.strip() != ""


def test_load_plugin_missing_dir(tmp_path):
    """A nonexistent plugin dir records a clear directory-not-found error."""
    plugin = plugin_manager.load_plugin(tmp_path / "does_not_exist")
    assert not plugin.loaded
    assert plugin.load_error.strip() != ""


def test_load_plugin_dir_without_init(tmp_path):
    """A directory without __init__.py records a not-a-package error."""
    plugin_dir = tmp_path / "not_a_package"
    plugin_dir.mkdir()
    plugin = plugin_manager.load_plugin(plugin_dir)
    assert not plugin.loaded
    assert plugin.load_error.strip() != ""


# ---------------------------------------------------------------------------
# load_plugins() list API
# ---------------------------------------------------------------------------


def test_load_plugins_appends_to_loaded(toy_plugin, monkeypatch):
    monkeypatch.setattr(plugin_manager, "LOADED_PLUGINS", [])
    plugins = plugin_manager.load_plugins([str(toy_plugin)])

    assert [p.name for p in plugins] == ["toyplugin"]
    assert plugin_manager.LOADED_PLUGINS == plugins


def test_load_plugins_empty():
    assert plugin_manager.load_plugins(None) == []
    assert plugin_manager.load_plugins([]) == []


# ---------------------------------------------------------------------------
# load_installed_plugins() autoload
# ---------------------------------------------------------------------------


def test_load_installed_plugins_autoloads_from_plugins_dir(tmp_path, monkeypatch):
    """Plugins in ~/.config/janito/plugins are autoloaded."""
    plugins_dir = tmp_path / "plugins"
    plugin_dir = plugins_dir / "toyplugin"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "__init__.py").write_text(TOY_PLUGIN_SRC, encoding="utf-8")
    _purge_module("toyplugin")

    monkeypatch.setattr(plugin_manager, "LOADED_PLUGINS", [])
    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: plugins_dir)

    plugins = plugin_manager.load_installed_plugins()

    assert len(plugins) == 1
    assert plugins[0].name == "toyplugin"
    assert plugins[0].loaded
    assert plugin_manager.LOADED_PLUGINS == plugins
    _purge_module("toyplugin")


def test_load_installed_plugins_skips_non_packages(tmp_path, monkeypatch):
    """Non-package dirs (no __init__.py) are skipped."""
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir(parents=True)
    # A real plugin package.
    (plugins_dir / "good").mkdir()
    (plugins_dir / "good" / "__init__.py").write_text(
        'name = "good"\n\ndef on_start():\n    return None\n',
        encoding="utf-8",
    )
    # Not a package (no __init__.py).
    (plugins_dir / "not_a_package").mkdir()
    # Hidden dir.
    (plugins_dir / ".hidden").mkdir()

    monkeypatch.setattr(plugin_manager, "LOADED_PLUGINS", [])
    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: plugins_dir)

    plugins = plugin_manager.load_installed_plugins()

    names = [p.name for p in plugins]
    assert names == ["good"]
    _purge_module("good")


def test_load_installed_plugins_empty_dir(tmp_path, monkeypatch):
    """Nonexistent or empty plugins dir returns []."""
    monkeypatch.setattr(plugin_manager, "LOADED_PLUGINS", [])
    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: tmp_path / "nope")
    assert plugin_manager.load_installed_plugins() == []

    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: empty)
    assert plugin_manager.load_installed_plugins() == []


def test_get_default_plugins_dir_honors_config_dir(monkeypatch, tmp_path):
    """get_default_plugins_dir follows get_config_dir()."""
    monkeypatch.setattr(
        plugin_manager,
        "get_config_dir",
        lambda: tmp_path / "custom" / ".janito",
    )
    assert plugin_manager.get_default_plugins_dir() == (tmp_path / "custom" / ".janito" / "plugins")


# ---------------------------------------------------------------------------
# Plugin tools gated by --no-tools
# ---------------------------------------------------------------------------


def test_plugin_tools_not_registered_with_no_tools(toy_plugin, monkeypatch):
    """--no-tools gates plugin tool registration."""
    from janito.tooling import tools_registry

    monkeypatch.setattr(plugin_manager, "LOADED_PLUGINS", [])
    monkeypatch.setattr(tools_registry, "_tools_loading_enabled", False)
    monkeypatch.setattr(tools_registry, "AVAILABLE_TOOLS", {})
    monkeypatch.setattr(tools_registry, "_tools_initialized", False)

    plugin = plugin_manager.load_plugin(toy_plugin)

    assert plugin.loaded
    schemas = get_all_tool_schemas()
    names = {s["function"]["name"] for s in schemas}
    assert "ToyTool" not in names


# ---------------------------------------------------------------------------
# handle_install_plugin URL parsing
# ---------------------------------------------------------------------------


def test_parse_github_repo_url():
    from janito.cli.handlers.plugins import _parse_github_repo_url

    assert _parse_github_repo_url("https://github.com/user/repo") == ("user", "repo")
    assert _parse_github_repo_url("https://github.com/user/repo/") == ("user", "repo")
    assert _parse_github_repo_url("https://github.com/user/repo.git") == (
        "user",
        "repo",
    )
    assert _parse_github_repo_url("http://github.com/user/repo") == ("user", "repo")
    assert _parse_github_repo_url("github.com/user/repo") == ("user", "repo")


def test_parse_github_repo_url_rejects_invalid():
    import pytest

    from janito.cli.handlers.plugins import _parse_github_repo_url

    with pytest.raises(ValueError):
        _parse_github_repo_url("https://example.com/not-github")
    with pytest.raises(ValueError):
        _parse_github_repo_url("not a url")


# ---------------------------------------------------------------------------
# handle_uninstall_plugin
# ---------------------------------------------------------------------------


@pytest.fixture()
def installed_plugin_dir(tmp_path, monkeypatch):
    """Create a fake installed plugin and point the plugins dir at it.

    The directory is ``janito-codesearch-plugin`` but the plugin's exported
    ``name`` is ``codesearch`` (mirroring the real codesearch plugin).
    """
    plugins_dir = tmp_path / "plugins"
    plugin_dir = plugins_dir / "janito-codesearch-plugin"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "__init__.py").write_text("name = 'codesearch'\n", encoding="utf-8")

    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: plugins_dir)
    yield plugin_dir
    _purge_module("janito-codesearch-plugin")


def test_uninstall_plugin_matches_plugin_name(installed_plugin_dir, capsys):
    """--uninstall-plugin matches the plugin's exported name, not the dir."""
    from janito.cli.handlers.plugins import handle_uninstall_plugin

    rc = handle_uninstall_plugin("codesearch")

    assert rc == 0
    assert not installed_plugin_dir.exists()
    out = capsys.readouterr().out
    assert out.strip() != ""


def test_uninstall_plugin_ignores_directory_name(installed_plugin_dir, capsys):
    """The directory name does not match when it differs from the plugin name."""
    from janito.cli.handlers.plugins import handle_uninstall_plugin

    rc = handle_uninstall_plugin("janito-codesearch-plugin")

    assert rc == 1
    assert installed_plugin_dir.exists()
    out = capsys.readouterr().out
    assert "error" in out.lower()


def test_uninstall_plugin_not_found(tmp_path, monkeypatch, capsys):
    from janito.cli.handlers.plugins import handle_uninstall_plugin

    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: plugins_dir)

    rc = handle_uninstall_plugin("codesearch")

    assert rc == 1
    out = capsys.readouterr().out
    assert "error" in out.lower()


def test_uninstall_plugin_missing_dir_without_plugins_dir(tmp_path, monkeypatch, capsys):
    """A nonexistent plugins dir reports the plugin as not found."""
    from janito.cli.handlers.plugins import handle_uninstall_plugin

    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: tmp_path / "nope")

    rc = handle_uninstall_plugin("whatever")

    assert rc == 1
    assert "error" in capsys.readouterr().out.lower()


def test_uninstall_plugin_broken_plugin_falls_back_to_dir_name(tmp_path, monkeypatch, capsys):
    """A plugin that cannot be imported is matched by its directory name."""
    from janito.cli.handlers.plugins import handle_uninstall_plugin

    plugins_dir = tmp_path / "plugins"
    plugin_dir = plugins_dir / "broken-plugin"
    plugin_dir.mkdir(parents=True)
    # __init__.py raises at import time, so the plugin name is unreadable.
    (plugin_dir / "__init__.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    monkeypatch.setattr(plugin_manager, "get_default_plugins_dir", lambda: plugins_dir)

    rc = handle_uninstall_plugin("broken-plugin")

    assert rc == 0
    assert not plugin_dir.exists()
    _purge_module("broken-plugin")


# ---------------------------------------------------------------------------
# Real codesearch plugin end-to-end
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not CODESEARCH_PLUGIN_DIR.is_dir(),
    reason="codesearch plugin not checked out at ../plugins/janito-codesearch-plugin",
)
def test_codesearch_plugin_loads_and_creates_index(tmp_path, monkeypatch):
    """Loading the codesearch plugin auto-creates .janito/codesearch.db."""
    from janito.shell.cmds import get_registered_commands

    (tmp_path / "hello.py").write_text("def hello_world():\n    print('hello world')\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    _purge_module("janito-codesearch-plugin")

    plugin = plugin_manager.load_plugin(CODESEARCH_PLUGIN_DIR)

    assert plugin.loaded, plugin.load_error
    assert plugin.name == "codesearch"

    # Index auto-created by on_start().
    assert (tmp_path / ".janito" / "codesearch.db").is_file()

    # Tool registered.
    schemas = get_all_tool_schemas()
    assert "CodeSearch" in {s["function"]["name"] for s in schemas}

    # /codesearch command registered.
    assert "/codesearch" in [c.name for c in get_registered_commands()]

    # System prompt section instructs to prefer CodeSearch for text search.
    from janito.system_prompt import sync_default_sections

    manager = sync_default_sections()
    prompt = manager.render()
    assert "## Plugin:" not in prompt
    assert "When searching text on files use the CodeSearch tool before the " "other search tools" in prompt

    # The plugin prompt is registered as its own ``plugins:codesearch``
    # section; render() provides the newline separation between sections.
    plugin_sections = [section for section in manager.get_all_sections() if section.name == "plugins:codesearch"]
    assert len(plugin_sections) == 1
    assert (
        "When searching text on files use the CodeSearch tool before the "
        "other search tools" in plugin_sections[0].text
    )

    _purge_module("janito-codesearch-plugin")
