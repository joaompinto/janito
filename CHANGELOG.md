# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased](https://github.com/joaompinto/janito/compare/v4.58.0...HEAD)

Changes since `v4.58.0` (2026-12-22).

## [v4.58.0](https://github.com/joaompinto/janito/compare/v4.57.0...v4.58.0) - 2026-12-22

Changes since `v4.57.0` (2026-12-14).

### Added

- New flat `steering` config key (default `true`). `janito --set steering=False`
  disables mid-turn steering in both the terminal and the web chat, restoring
  the previous single-prompt behavior: busy submissions are queued as separate
  follow-up turns. Composer labels/shortcuts adapt (Queue instead of Steer),
  the web `session_start` greeting reports `steering_enabled`, and busy
  `mode=steer` WebSocket frames are routed to the follow-up queue.
- Web chat: Enter steers an active response at the next safe model step;
  Ctrl/Cmd+Enter queues a follow-up after the response. The composer includes
  Steer/Queue buttons with shortcut badges and a per-conversation pending-message list.
- Interactive terminal chat: keep a working input available during model/tool
  execution. Enter steers at safe round boundaries; Ctrl+Enter queues FIFO
  follow-ups, with Alt+Enter / Ctrl+J fallbacks for terminal compatibility.
  Tool questions use the same input, and unfinished drafts survive turn completion.

### Changed

- Interactive terminal chat: the busy steering prompt now shows an animated
  `Working... >` label (dots cycle while the turn runs toward a fixed-column
  `>` prompt indicator) instead of the static `Working >` prompt.
- Default configuration directory moved from `~/.janito` to `~/.config/janito`. On startup, an existing legacy `~/.janito` directory is automatically migrated (moved) to `~/.config/janito` when no explicit `-c`/`--config-dir` is given; existing files at the new location are never overwritten.

### Fixed

- On narrow screens, the conversation sidebar opens over the chat so it no
  longer pushes Send, Steer or Queue off screen.
- Web chat composer: show only Send when idle, and Steer plus Queue while the
  agent is working. Display shortcuts directly on the buttons, without a separate help block.
- Web chat cancellation and errors clear pending messages and roll back the
  entire active turn, including steering instructions, without removing earlier turns.
