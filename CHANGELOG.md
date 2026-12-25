# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased](https://github.com/joaompinto/janito/compare/v4.58.0...HEAD)

Changes since `v4.58.0` (2026-12-22).

### Changed

- CI now runs the subprocess E2E suite once in its own `E2E` job instead of in every Python matrix entry, uploads a JUnit artifact, and bounds jobs with timeouts and PR-run cancellation.
- CI gained a `Web JS` job (`node --check` on frontend JS plus the composer `node:test` suite), which previously ran in no CI job.

### Added

- PR auto-check bot (`.github/workflows/pr-checks.yml`, `scripts/pr_checks.py`): Conventional Commit title and `CHANGELOG.md` checks for code changes, a sticky summary comment on every PR (fork PRs included, via `pull_request_target` with base-branch-only checkout), and path-based labels; plus a PR template and weekly Dependabot updates for GitHub Actions.
