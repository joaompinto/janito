# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased](https://github.com/joaompinto/janito/compare/v4.59.0...HEAD)

Changes since `v4.59.0` (2026-12-26).

## [v4.59.0](https://github.com/joaompinto/janito/compare/v4.58.0...v4.59.0) - 2026-12-26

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
- Web favicon gradient now uses the theme palette (`--accent` `#2f5fdd` to `--magenta` `#7a52e0` from `css/tokens.css`) instead of an ad-hoc blue, and gains `role`/`aria-label` for accessibility.
- GitHub Actions dependencies bumped: `astral-sh/setup-uv` 10.4.2, `actions/upload-artifact` v7, `actions/setup-node` v7, `docker/setup-buildx-action` v4, `docker/login-action` v4, `docker/metadata-action` v6 and `docker/build-push-action` v7.
- **Provider model catalogs updated for OpenAI, Anthropic and Google**
  (verified against the official pricing/model pages on 2026-12-22):
  - OpenAI: added `gpt-6.3-astra`, `gpt-6.2-sol` (new default) and
    `gpt-6.1-terra`; the 6.2/6.3 generation declares the extended reasoning
    scale (`low`/`medium`/`high`/`xhigh`/`max`; `gpt-6.1-terra` also accepts
    `none`). Existing GPT-6 models are unchanged.
  - Anthropic: added `claude-opus-5-6` and `claude-sonnet-5-6` (new default).
  - Google: replaced the deprecated `gemini-4-argon` (auto-routes to Carbon
    since 2026-12-15) with `gemini-4-carbon`, and added `gemini-4-neon`,
    `gemini-helium` and `gemini-4-hydrogen` with their per-model thinking
    levels. The auto-routing `gemini-3.7-flash` alias was dropped from the
    built-in models.
- **Provider cost tables refreshed for all vendors**:
  - Anthropic cache-read rates corrected: Opus 5.5/5.6 and Sonnet 5.5/5.6
    bill cache hits at 0.05x input ($0.20 / $0.10), Fable 5.2 / Mythos 5.2
    at 0.025x ($0.20).
  - Google: Gemini 4 Carbon/Argon at $4/$0.20/$20 (intro pricing ended);
    Neon $3/$0.15/$15; Helium/Hydrogen $1.50/$0.075/$7.50; Flash cache read
    corrected to $0.075 (promo rates valid through 2026-12-31, doubling
    2027-01-01).
  - Moonshot: `kimi-k3` now $3.00/$0.30/$15.00 per 1M tokens.
  - Mistral: `mistral-large-4` list price now $0.70/$0.07/$2.10.
  - Z.ai: `glm-5.3-flash` at the post-promotion list price
    $0.15/$0.03/$0.50; added `glm-5.4` rates.
  - Meta: removed the contributor tier (withdrawn from Model API on
    2026-12-16); added `muse-ember-1.1` ($0.07/$0.002/$0.35). The
    `muse-spark-1.3-contributor` entry was also dropped from the built-in
    model catalog and docs (requests to it fail); use `muse-spark-1.3`.
  - MiniMax: added `MiniMax-M4`, `MiniMax-M4-Highspeed` and
    `MiniMax-M3.1-Flash` rates; the >512K high-context tier now applies
    only to the legacy `MiniMax-M3`.
  - xAI: added `grok-4.7` rates; the long-context tier applies from 200K
    input tokens (inclusive), per the official rate card.
  - OpenCode Go: cost catalog synced with the live Go model list
    (new models incl. `glm-5.4`, `minimax-m4`, `qwen4-max`, `hy4-flash`,
    `muse-ember-1.1`, `beam-contributor`, `subq-savant-1.4-free`; removed
    retired entries; Argon and Qwen3.7-Plus tier rates corrected).
  - DeepSeek/Alibaba/Xiaomi: rates re-verified unchanged; documentation
    refreshed (DeepSeek peak hours now exclude Chinese public holidays,
    not modelled in the estimate).

### Fixed

- Configuration migration keeps workspace history in `~/.janito` and preserves
  relative symlink destinations.
- Terminal chat skips remaining tool calls after Ctrl+C and avoids hanging on
  `TERM=dumb` by disabling live input there.
- Web chat rolls back unfinished turns on disconnect, clears pending messages,
  and refreshes conversation history when the connection returns.
