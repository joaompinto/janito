# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased](https://github.com/joaompinto/janito/compare/v4.57.0...HEAD)

Changes since `v4.57.0` (2026-12-14).

## [v4.57.0](https://github.com/joaompinto/janito/compare/v4.56.0...v4.57.0) - 2026-12-14

Changes since `v4.56.0` (2026-12-09).

### Added

- End-to-end test harness (`tests/e2e/`): runs the real `janito` binary as
  a subprocess (CLI stdin-prompt mode, `--web` server with WebSocket chat
  and token auth, and the `--acp` stdio agent) against a scripted fake
  OpenAI-compatible LLM server. Covers tool execution on disk, privilege
  gating, provider errors, config commands, and session persistence —
  loopback only, no real API keys or network.

### Fixed

- Tool JSON schemas: PEP 604 optional hints (`float | None`, `int | None`,
  `list[int] | None`, ...) were silently degraded to `"string"` because the
  schema generator only unwrapped `typing.Union`. They now resolve to
  `number`/`integer`/`array` as declared (affected e.g. `StartTask.timeout`
  and `WaitForTask.max_lines`).
- `--info` stateless-mode test no longer depends on the host machine having
  an active ChatGPT OAuth session or a user `stateless-mode` override.
- Web UI: markdown rendering is now fail-closed — if the DOMPurify
  sanitizer is unavailable, model output is escaped instead of emitted as
  raw HTML.
- `ARCHITECTURE.md` documented the wrong privilege default (read-only);
  corrected to match `_setup_privileges`: explicit `-r/-w/-x` flags, else
  the `privileges` config key, else full privileges with a warning.

### Changed

- CI: new test/lint workflow (ruff, pytest on Python 3.10–3.14, coverage
  gate) runs on pushes and pull requests; the release and Docker publish
  workflows now require passing tests before publishing. Ruff rule set
  widened (`B`, `S`) with documented per-file ignores for the agent's
  intentional subprocess/URL surface; black/isort pre-commit hooks removed
  in favor of the single Ruff toolchain.
- Web UI: third-party browser libraries (marked, highlight.js, Alpine.js,
  DOMPurify) are vendored locally at pinned versions instead of loaded
  from unpinned CDNs at runtime, so the UI works offline and executes no
  mutable third-party code.
- Web UI: startup banner now warns loudly when binding to a non-loopback
  host without `JANITO_WEB_TOKEN` (previously the unauthenticated bind was
  silent).
- Docker image installs dependencies from the locked `uv.lock`
  (`uv sync --frozen`) for reproducible builds instead of floating
  lower-bound constraints.
- `pathspec` dependency raised to `>=1.0.0` and ignore-file matching
  migrated off the deprecated `GitWildMatchPattern` API; docs toolchain
  aligned on zensical (matching the documentation workflow).
- `dev-docs/ARCHITECTURE.md` mojibake repaired; `mkdocs.yml` `site_url`
  corrected to the published docs URL.
