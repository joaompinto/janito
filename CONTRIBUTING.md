# Contributing

Thanks for your interest in contributing to Janito.

The full guide — development setup (`uv sync`), code style, testing
guidelines, and the pull-request workflow — lives in the documentation:

- **Contributing guide:** [docs/development/contributing.md](docs/development/contributing.md)
- **Testing guidelines:** [dev-docs/testing.md](dev-docs/testing.md)
- **Architecture:** [dev-docs/ARCHITECTURE.md](dev-docs/ARCHITECTURE.md)

Quick version:

```bash
uv sync --extra web           # dev environment (locked)
uv run ruff check janito tests
uv run pytest tests/ -n auto -q
```

CI runs Ruff, the test suite on Python 3.10–3.14 with a coverage gate, the
subprocess E2E suite once (`E2E` job), frontend JS checks (`node --check` +
composer tests, `Web JS` job), and a PR bot requiring a Conventional Commit
title and a `CHANGELOG.md` entry for code changes; a red CI blocks release
publishing. Please add tests for new behavior (see
the testing guidelines: assert state/behavior, not rendered strings) and
update `CHANGELOG.md` under `[Unreleased]`.
