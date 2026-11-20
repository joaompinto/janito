# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased](https://github.com/joaompinto/janito/compare/v4.55.0...HEAD)

Changes since `v4.55.0` (2026-12-08).

### Added

- Web chat: Enter steers an active response at the next safe model step;
  Ctrl/Cmd+Enter queues a follow-up after the response. The composer includes
  Steer/Queue buttons with shortcut badges and a per-conversation pending-message list.

### Fixed

- Web chat shortcut discovery: keep Queue visible beside Send/Steer and display
  shortcuts directly on the two buttons, without a separate help block.
- Web chat cancellation and errors clear pending messages and roll back the
  entire active turn, including steering instructions, without removing earlier turns.
