## Summary

<!-- What changed and why (not just what). Link the issue it belongs to. -->

Closes #

## Checklist

- [ ] Title is a Conventional Commit (`feat:`, `fix(web):`, `test(e2e):`, …) — enforced by the PR checks bot
- [ ] `CHANGELOG.md` updated under `[Unreleased]` (required for changes under `janito/` or `tests/` — enforced by the bot)
- [ ] Tests added/updated for new behavior, asserting state not rendered strings (see `dev-docs/testing.md`)
- [ ] Docs updated if user-facing (`docs/`), or testing notes updated (`dev-docs/testing.md`)

## Verification

<!-- Commands you actually ran and their outcomes, e.g. `uv run pytest tests/ -n auto -q`, `node --test tests/web/composer.test.cjs`. CI runs: `Test (Python 3.10–3.14)` (unit + lint/coverage on 3.12), `E2E` (subprocess suite, once), `Web JS` (`node --check` + composer tests), and `PR checks (title/changelog)`. -->
