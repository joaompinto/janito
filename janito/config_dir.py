"""
Centralized configuration directory management for Janito CLI.

All Janito configuration (config.json, auth.json, secrets.json,
mcp_services.json and the skills directory) lives under a single base
directory. By default this is ``~/.config/janito`` but it can be overridden
at runtime with the ``-c`` / ``--config-dir`` CLI flag (see
:func:`set_config_dir`).

Older versions stored their configuration in ``~/.janito``. When that legacy
directory is found on startup, :func:`migrate_legacy_config_dir` moves its
configuration to the new default location automatically.

A project-local directory ``./.janito`` (the current working directory) is
always resolved first, falling back to the base directory (global
``~/.config/janito`` or the ``-c`` override) for anything not stored locally.
The ``-l`` / ``--local`` CLI flag (see :func:`set_local_config_mode`)
only selects the write target: configuration is then written to
``./.janito`` instead of the base directory. Reads merge local over base
in any case.

This module intentionally has no dependencies on other janito modules so that
it can be imported from any configuration module without risking circular
imports.
"""

import errno
import logging
import os
import shutil
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# Default base configuration directory. This is the value used when -c/--config-dir
# is not provided on the command line.
DEFAULT_CONFIG_DIR = Path.home() / ".config" / "janito"

# The old config directory is also the home directory's workspace. These
# top-level entries are still read from there, even when launched elsewhere.
LEGACY_CONFIG_DIR = Path.home() / ".janito"
_WORKSPACE_ENTRIES = {"session.json", "sessions", "history.log", "changes.jsonl", "codesearch.db"}

# The effective configuration directory. Updated by :func:`set_config_dir` when
# the user passes -c/--config-dir. Defaults to :data:`DEFAULT_CONFIG_DIR`.
_config_dir: Path = DEFAULT_CONFIG_DIR

# Whether -l/--local was passed: configuration is written to ./.janito (the
# current working directory). Reads always merge ./.janito over the base
# directory; the flag only selects the write target.
_local_mode: bool = False


def get_local_config_dir() -> Path:
    """Get the project-local configuration directory (``./.janito``).

    The directory is resolved from the current working directory each time it
    is queried so that it always points at the project the user invoked
    janito from.

    Returns:
        Path: ``<cwd>/.janito``
    """
    return Path.cwd() / ".janito"


def set_config_dir(path: str | None) -> None:
    """Set the base configuration directory.

    Called early in ``main()`` when the ``-c`` / ``--config-dir`` flag is used.
    All configuration, auth and secret files are then stored/read from this
    directory instead of ``~/.config/janito``.

    Args:
        path: The directory to use as the base configuration directory. If
            ``None`` or empty, this is a no-op and the current directory is kept.
    """
    global _config_dir
    if not path:
        return
    _config_dir = Path(path).expanduser()


def set_local_config_mode(enabled: bool) -> None:
    """Enable or disable ``-l`` / ``--local`` mode.

    Called early in ``main()`` when the ``-l`` / ``--local`` flag is used. In
    local mode the project-local directory (``./.janito``) becomes the write
    target for all configuration. Reads always merge the project-local
    directory over the base directory (see :func:`get_config_dirs`),
    with or without the flag.

    Args:
        enabled: Whether local mode should be active.
    """
    global _local_mode
    _local_mode = bool(enabled)


def get_config_dir() -> Path:
    """Get the effective base configuration directory (the write target).

    In local mode this returns the project-local ``./.janito`` directory;
    otherwise it returns ``~/.config/janito`` (or the value set via
    :func:`set_config_dir`).

    Returns:
        Path: The directory that new/updated configuration is written to.
    """
    if _local_mode:
        return get_local_config_dir()
    return _config_dir


def get_config_dirs() -> list[Path]:
    """Get the configuration directories used for resolution, in priority order.

    The project-local directory (``./.janito``) always comes first and the
    base directory (global ``~/.config/janito`` or the ``-c`` /
    ``--config-dir`` override) is the fallback. The ``-l`` / ``--local`` flag
    only selects the write target (see :func:`get_config_dir`); reads merge
    local over base in any case.

    Returns:
        List of directories to consult, highest priority first.
    """
    dirs = [get_local_config_dir()]
    if _config_dir != dirs[0]:
        dirs.append(_config_dir)
    return dirs


def get_config_file_paths(name: str) -> list[Path]:
    """Get all paths for a configuration file, in resolution priority order.

    The first entry is always the project-local path (``./.janito/<name>``)
    followed by the base path (``~/.config/janito/<name>`` or the ``-c``
    override), deduplicated when both resolve to the same directory.

    Args:
        name: The file name (e.g. ``"auth.json"``).

    Returns:
        List of paths, highest priority first.
    """
    return [d / name for d in get_config_dirs()]


def get_base_config_dir() -> Path:
    """Get the base configuration directory (the ``-c``/``--config-dir`` value).

    Unlike :func:`get_config_dir`, this always returns the *base* directory
    (``~/.config/janito`` or the ``-c`` override) and is not affected by
    ``-l``/``--local`` mode.  Used by the task manager to reproduce the
    parent's configuration in child processes (issue #94).

    Returns:
        The base configuration directory.
    """
    return _config_dir


def is_local_config_mode() -> bool:
    """Whether ``-l``/``--local`` mode is active (issue #94).

    Returns:
        ``True`` when ``set_local_config_mode(True)`` was called (i.e. the
        user passed ``-l`` / ``--local``).
    """
    return _local_mode


def config_cli_args() -> list[str]:
    """Return the CLI flags that reproduce this process's config resolution.

    The task manager appends these to the child ``janito`` command line so
    sub-processes resolve the same configuration directory and local mode as
    the parent (issue #94).

    Returns:
        A list of flags (e.g. ``["-l", "-c", "/path/to/dir"]``), or ``[]``
        when neither ``-c`` nor ``-l`` was given.
    """
    args: list[str] = []
    if _local_mode:
        args.append("-l")
    if _config_dir != DEFAULT_CONFIG_DIR:
        args.append("-c")
        # Resolve relative -c values against the parent's cwd so they stay
        # correct even when the child runs in a different working directory.
        args.append(str(_config_dir.absolute()))
    return args


def _migrated_link(source: Path, target: Path, legacy_root: Path, new_root: Path) -> Path:
    """Rebase a link without following it or requiring its referent to exist."""
    link = source.readlink()
    original = Path(os.path.abspath(source.parent / link))
    destination = original
    if original.is_relative_to(legacy_root):
        relative = original.relative_to(legacy_root)
        if not relative.parts or relative.parts[0] not in _WORKSPACE_ENTRIES:
            candidate = new_root / relative
            # A conflicting source file stays behind; keep pointing at it.
            if not (original.is_file() and os.path.lexists(candidate)):
                destination = candidate
    if link.is_absolute():
        return destination
    return Path(os.path.relpath(destination, target.parent))


def _move_legacy_file(source: Path, target: Path, legacy_root: Path, new_root: Path) -> None:
    """Publish a complete file or symlink without replacing an existing entry."""
    if source.is_symlink():
        link = _migrated_link(source, target, legacy_root, new_root)
        target.symlink_to(link, target_is_directory=source.is_dir() or (target.parent / link).is_dir())
    else:
        try:
            target.hardlink_to(source)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            # Stage on the destination filesystem before publishing the copy.
            with tempfile.TemporaryDirectory(dir=target.parent) as staging:
                staged = Path(staging) / source.name
                shutil.copy2(source, staged)
                target.hardlink_to(staged)
    source.unlink(missing_ok=True)


def _move_legacy_contents(legacy_root: Path, new_root: Path, relative: Path = Path()) -> bool:
    """Move configuration into ``new_root`` without overwriting data.

    Directories are merged recursively. Conflicting legacy entries are left
    in place and a warning is logged.
    """
    moved = False
    source = legacy_root / relative
    target = new_root / relative
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    for entry in list(source.iterdir()):
        if not relative.parts and entry.name in _WORKSPACE_ENTRIES:
            continue
        destination = target / entry.name
        try:
            if not entry.is_symlink() and entry.is_dir():
                destination.mkdir(mode=0o700, exist_ok=True)
                if destination.is_symlink():
                    raise FileExistsError(destination)
                moved = _move_legacy_contents(legacy_root, new_root, relative / entry.name) or moved
                _remove_empty_legacy_dir(entry)
            else:
                _move_legacy_file(entry, destination, legacy_root, new_root)
                moved = True
        except FileNotFoundError:
            if entry.exists() or entry.is_symlink():
                logger.warning("Could not move legacy config entry %s to %s", entry, destination)
        except FileExistsError:
            if entry.exists() or entry.is_symlink():
                logger.warning(
                    "Leaving legacy config entry %s in place because %s already exists",
                    entry,
                    destination,
                )
        except OSError as exc:
            logger.warning("Could not move legacy config entry %s: %s", entry, exc)
    return moved


def _remove_empty_legacy_dir(path: Path) -> None:
    try:
        path.rmdir()
    except OSError as exc:
        if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
            logger.warning("Could not remove legacy Janito directory %s: %s", path, exc)


def migrate_legacy_config_dir(
    legacy_dir: Path | None = None,
    target_dir: Path | None = None,
) -> bool:
    """Move a legacy ``~/.janito`` config directory to ``~/.config/janito``.

    Called automatically at CLI startup when no ``-c`` / ``--config-dir``
    override is given. Workspace history stays in place. The legacy directory
    is removed if empty. Existing destination files are never overwritten (the
    conflicting source entries are left in the legacy directory and a warning
    is logged).

    Args:
        legacy_dir: Optional source directory override (defaults to
            :data:`LEGACY_CONFIG_DIR`).
        target_dir: Optional destination directory override (defaults to
            :data:`DEFAULT_CONFIG_DIR`).

    Returns:
        ``True`` if at least one legacy entry was moved.
    """
    source = Path(legacy_dir) if legacy_dir is not None else LEGACY_CONFIG_DIR
    target = Path(target_dir) if target_dir is not None else DEFAULT_CONFIG_DIR
    try:
        if source.is_symlink() or not source.is_dir() or target.resolve().is_relative_to(source.resolve()):
            return False
        moved = _move_legacy_contents(source.resolve(), target.resolve())
        _remove_empty_legacy_dir(source)
        if moved:
            logger.info("Migrated Janito configuration from %s to %s", source, target)
        return moved
    except OSError as exc:
        logger.warning("Could not migrate legacy Janito configuration from %s: %s", source, exc)
        return False
