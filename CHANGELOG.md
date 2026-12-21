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

### Fixed

- Configuration migration keeps workspace history in `~/.janito` and preserves
  relative symlink destinations.
- Terminal chat skips remaining tool calls after Ctrl+C and avoids hanging on
  `TERM=dumb` by disabling live input there.
- Web chat rolls back unfinished turns on disconnect, clears pending messages,
  and refreshes conversation history when the connection returns.
