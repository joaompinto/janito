"""
Tests for the -c/--config-dir feature.

The ``config_dir`` module holds a single global configuration directory used by
all config modules (general_config, auth_config, secrets_config, mcp_config and
skills). By default this is ``~/.config/janito`` but :func:`set_config_dir`
overrides it so every config/auth/secret/MCP/skills file is stored in the
requested directory instead. A legacy ``~/.janito`` directory is migrated
automatically via :func:`migrate_legacy_config_dir`.
"""

import json
import sys
from pathlib import Path

# Add the repo root to sys.path to allow importing the package directly.
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest

import janito.auth_config as ac
import janito.config_dir as config_dir_mod
import janito.config_store as gc
import janito.mcp_config as mc
import janito.secrets_config as sc


def _point_at(monkeypatch, tmp_path):
    """Point the global config dir at a temp directory and return it."""
    config_dir = tmp_path / "custom_janito"
    monkeypatch.setattr(config_dir_mod, "_config_dir", config_dir)
    return config_dir


if pytest is not None:

    def test_default_config_dir_is_xdg_config_janito():
        assert config_dir_mod.DEFAULT_CONFIG_DIR == Path.home() / ".config" / "janito"
        assert config_dir_mod.LEGACY_CONFIG_DIR == Path.home() / ".janito"

    def test_set_config_dir_updates_all_module_paths(monkeypatch, tmp_path):
        config_dir = _point_at(monkeypatch, tmp_path)
        assert gc.get_config_path() == config_dir / "config.json"
        assert ac.get_auth_file_path() == config_dir / "auth.json"
        assert sc.get_secrets_file_path() == config_dir / "secrets.json"
        assert mc.get_mcp_config_path() == config_dir / "mcp_services.json"

    def test_set_config_dir_function_expands_user(monkeypatch, tmp_path):
        config_dir_mod.set_config_dir("~/my_janito_dir")
        try:
            assert config_dir_mod.get_config_dir() == Path.home() / "my_janito_dir"
        finally:
            config_dir_mod.set_config_dir(str(config_dir_mod.DEFAULT_CONFIG_DIR))

    def test_set_config_dir_ignores_empty(monkeypatch, tmp_path):
        config_dir = _point_at(monkeypatch, tmp_path)
        # Empty / None values are a no-op and keep the current directory.
        config_dir_mod.set_config_dir(None)
        assert config_dir_mod.get_config_dir() == config_dir
        config_dir_mod.set_config_dir("")
        assert config_dir_mod.get_config_dir() == config_dir

    def test_config_write_and_read_uses_custom_dir(monkeypatch, tmp_path):
        config_dir = _point_at(monkeypatch, tmp_path)
        gc.set_config_value("provider", "openai")
        # The file must land inside the custom directory...
        assert (config_dir / "config.json").exists()
        # ...and NOT in the default ~/.config/janito location.
        assert gc.load_config()["provider"] == "openai"
        with open(config_dir / "config.json") as f:
            assert json.load(f)["provider"] == "openai"

    def test_auth_write_uses_custom_dir(monkeypatch, tmp_path):
        config_dir = _point_at(monkeypatch, tmp_path)
        assert ac.set_api_key("openai", "sk-test") is True
        assert (config_dir / "auth.json").exists()
        assert ac.get_api_key("openai") == "sk-test"

    def test_secrets_write_uses_custom_dir(monkeypatch, tmp_path):
        config_dir = _point_at(monkeypatch, tmp_path)
        assert sc.set_secret("token", "abc123") is True
        assert (config_dir / "secrets.json").exists()
        assert sc.get_secret("token") == "abc123"

    def test_mcp_write_uses_custom_dir(monkeypatch, tmp_path):
        config_dir = _point_at(monkeypatch, tmp_path)
        mc.save_mcp_config({"services": {"svc": {"command": "x"}}})
        assert (config_dir / "mcp_services.json").exists()
        assert mc.load_mcp_config()["services"]["svc"]["command"] == "x"

    def test_custom_dir_isolated_from_default(monkeypatch, tmp_path):
        # Write under a custom dir, then switch back to default and confirm the
        # value is NOT visible there (proving true isolation).
        _point_at(monkeypatch, tmp_path)
        isolated = tmp_path / "isolated_cwd"
        isolated.mkdir(exist_ok=True)
        monkeypatch.chdir(isolated)
        gc.set_config_value("provider", "openai")
        assert gc.load_config().get("provider") == "openai"

        other_dir = tmp_path / "other_janito"
        monkeypatch.setattr(config_dir_mod, "_config_dir", other_dir)
        # Nothing was ever written to other_dir, so config should be empty.
        assert gc.load_config() == {}

    def test_migrate_legacy_moves_files_and_removes_old_dir(tmp_path):
        legacy = tmp_path / ".janito"
        target = tmp_path / ".config" / "janito"
        legacy.mkdir()
        (legacy / "config.json").write_text(json.dumps({"provider": "openai"}))
        skill = legacy / "skills" / "demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("skill")

        assert config_dir_mod.migrate_legacy_config_dir(legacy, target) is True

        assert (target / "config.json").exists()
        assert (target / "skills" / "demo" / "SKILL.md").read_text() == "skill"
        assert not legacy.exists()

    def test_migrate_legacy_merges_directories(tmp_path):
        legacy = tmp_path / ".janito"
        target = tmp_path / ".config" / "janito"
        (legacy / "skills" / "legacy-skill").mkdir(parents=True)
        (target / "skills" / "new-skill").mkdir(parents=True)
        (legacy / "skills" / "legacy-skill" / "SKILL.md").write_text("legacy")
        (target / "skills" / "new-skill" / "SKILL.md").write_text("new")

        assert config_dir_mod.migrate_legacy_config_dir(legacy, target) is True

        assert (target / "skills" / "legacy-skill" / "SKILL.md").read_text() == "legacy"
        assert (target / "skills" / "new-skill" / "SKILL.md").read_text() == "new"
        assert not legacy.exists()

    def test_migrate_legacy_never_overwrites_existing_files(tmp_path):
        legacy = tmp_path / ".janito"
        target = tmp_path / ".config" / "janito"
        legacy.mkdir()
        target.mkdir(parents=True)
        (legacy / "config.json").write_text(json.dumps({"provider": "old"}))
        (legacy / "secrets.json").write_text(json.dumps({"token": "legacy"}))
        (target / "config.json").write_text(json.dumps({"provider": "new"}))

        assert config_dir_mod.migrate_legacy_config_dir(legacy, target) is True

        assert json.loads((target / "config.json").read_text()) == {"provider": "new"}
        assert (target / "secrets.json").exists()
        # The conflicting file stays in the legacy directory, which is not
        # removed while conflicts remain.
        assert (legacy / "config.json").exists()
        assert not (legacy / "secrets.json").exists()

    def test_migrate_legacy_missing_dir_is_noop(tmp_path):
        legacy = tmp_path / ".janito"
        target = tmp_path / ".config" / "janito"

        assert config_dir_mod.migrate_legacy_config_dir(legacy, target) is False
        assert not target.exists()

    def test_home_workspace_survives_migration_from_another_directory(monkeypatch, tmp_path):
        from janito.shell.persistence import load_conversation_state, save_conversation_state

        monkeypatch.chdir(tmp_path)
        state = {"messages_history": [{"role": "user", "content": "keep"}]}
        save_conversation_state(state)
        legacy = tmp_path / ".janito"
        target = tmp_path / ".config" / "janito"
        entries = ["history.log", "changes.jsonl", "sessions/demo/metadata.json", "codesearch.db"]
        for name in entries:
            path = legacy / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)
        (legacy / "config.json").write_text("{}")
        project = tmp_path / "project"
        project.mkdir()
        monkeypatch.chdir(project)
        assert config_dir_mod.migrate_legacy_config_dir(legacy, target)
        assert not config_dir_mod.migrate_legacy_config_dir(legacy, target)
        assert {p.name for p in target.iterdir()} == {"config.json"}
        monkeypatch.chdir(tmp_path)
        assert load_conversation_state() == state
        for name in entries:
            assert (legacy / name).read_text() == name

    @pytest.mark.skipif(sys.platform == "win32", reason="Creating symlinks may require elevated privileges")
    def test_migration_preserves_relative_link_destinations(tmp_path):
        legacy = tmp_path / ".janito"
        target = tmp_path / ".config" / "janito"
        skill = legacy / "skills" / "example"
        skill.mkdir(parents=True)
        external = tmp_path / "settings.json"
        external.write_text("{}")
        (legacy / "config.json").symlink_to("../settings.json")
        (legacy / "history.log").write_text("keep")
        (skill / "history").symlink_to("../../history.log")
        (skill / "alias").symlink_to("session.json")
        (skill / "session.json").write_text("skill resource")
        (skill / "later").symlink_to("../../../missing")

        assert config_dir_mod.migrate_legacy_config_dir(legacy, target)
        moved = target / "skills" / "example"
        assert (target / "config.json").samefile(external)
        assert (moved / "history").samefile(legacy / "history.log")
        assert (moved / "alias").samefile(moved / "session.json")
        assert (moved / "later").resolve() == tmp_path / "missing"
        assert (target / "config.json").is_symlink()
        assert not (target / "config.json").readlink().is_absolute()

    def test_main_runs_legacy_migration_without_config_override(monkeypatch, tmp_path):
        from janito import __main__ as main_mod

        legacy = tmp_path / ".janito"
        legacy.mkdir()
        (legacy / "config.json").write_text(json.dumps({"privileges": "r"}))
        target = tmp_path / ".config" / "janito"
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(main_mod, "DEFAULT_CONFIG_DIR", target)
        monkeypatch.setattr(config_dir_mod, "DEFAULT_CONFIG_DIR", target)
        monkeypatch.setattr(config_dir_mod, "LEGACY_CONFIG_DIR", legacy)
        monkeypatch.setattr(config_dir_mod, "_config_dir", target)
        monkeypatch.setattr(main_mod._privileges_mod, "running_privileges", None)
        monkeypatch.setattr(sys, "argv", ["janito", "--get", "privileges"])

        assert main_mod.main() == 0
        assert (target / "config.json").exists()
        assert not legacy.exists()
        privileges = main_mod._privileges_mod.running_privileges
        assert privileges.READ
        assert not privileges.WRITE
        assert not privileges.EXEC

    def test_main_skips_legacy_migration_with_config_override(monkeypatch, tmp_path):
        from janito import __main__ as main_mod

        calls = []
        monkeypatch.setattr(main_mod, "migrate_legacy_config_dir", lambda: calls.append(True))
        monkeypatch.setattr(
            sys,
            "argv",
            ["janito", "-c", str(tmp_path), "--no-plugins", "--no-tools", "--list-plugins"],
        )

        assert main_mod.main() == 0
        assert calls == []

else:  # pragma: no cover - fallback runner without pytest

    def _main():
        import tempfile

        class _MP:
            def setattr(self, obj, name, value):
                setattr(obj, name, value)

        for name, fn in sorted(globals().items()):
            if name.startswith("test_") and callable(fn):
                with tempfile.TemporaryDirectory() as d:
                    fn(_MP(), Path(d))
                print(f"OK {name}")

    if __name__ == "__main__":
        _main()
