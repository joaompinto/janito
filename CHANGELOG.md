# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased](https://github.com/joaompinto/janito/compare/v4.58.0...HEAD)

Changes since `v4.58.0` (2026-12-22).

### Added

- End-to-end tests verify Steer and Queue through completion in the terminal
  and headless Chrome. They also exercise terminal cancellation, session
  resume after configuration migration, and web chat recovery.
- PR auto-check bot (`.github/workflows/pr-checks.yml`, `scripts/pr_checks.py`): Conventional Commit title and `CHANGELOG.md` checks for code changes, a sticky summary comment on every PR (fork PRs included, via `pull_request_target` with base-branch-only checkout), and path-based labels; plus a PR template and weekly Dependabot updates for GitHub Actions.
- Optional non-destructive live reasoning summarization (`reasoning-summary` config, disabled by default): a background single-flight small-model call updates a short summary with original-reasoning offsets, rendered alongside the untouched reasoning in the CLI and as a distinct clickable summary card in the web UI. Web summaries stream as `reasoning_summary` events and persist in a separate `reasoning_summary` message field; errors/timeouts stay silent and never block the main turn.

### Changed

- CI now runs the subprocess E2E suite once in its own `E2E` job instead of in every Python matrix entry, uploads a JUnit artifact, and bounds jobs with timeouts and PR-run cancellation.
- CI gained a `Web JS` job (`node --check` on frontend JS plus the composer `node:test` suite), which previously ran in no CI job.

### Fixed

- Configuration migration keeps workspace history in `~/.janito` and preserves
  relative symlink destinations.
- Terminal chat skips remaining tool calls after Ctrl+C and avoids hanging on
  `TERM=dumb` by disabling live input there.
- Web chat rolls back unfinished turns on disconnect, clears pending messages,
  and refreshes conversation history when the connection returns.
