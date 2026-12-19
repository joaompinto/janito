# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased](https://github.com/joaompinto/janito/compare/v4.57.0...HEAD)

Changes since `v4.57.0` (2026-12-14).

### Changed

- Default configuration directory moved from `~/.janito` to `~/.config/janito`. On startup, an existing legacy `~/.janito` directory is automatically migrated (moved) to `~/.config/janito` when no explicit `-c`/`--config-dir` is given; existing files at the new location are never overwritten.
