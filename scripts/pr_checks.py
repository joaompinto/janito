#!/usr/bin/env python3
"""PR auto-checks for the GitHub Actions bot (see .github/workflows/pr-checks.yml).

Pure stdlib logic so it can be exercised locally:

    python scripts/pr_checks.py --title "feat(web): add x" --files changed.txt

Reads changed paths (one per line; ``-`` for stdin), prints a Markdown summary
to stdout, writes ``labels=<comma-separated>`` to ``$GITHUB_OUTPUT`` when set,
and exits non-zero when a *gating* check fails:

- the PR title follows Conventional Commits (the repo commits that way and
  the release notes are derived from the changelog, not titles, so a clear
  title is the cheapest review signal we have);
- code changes (``janito/`` or ``tests/``) also touch ``CHANGELOG.md``.

Everything else (size, touched areas) is advisory: it shows in the bot's
sticky comment / step summary but never fails the check.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

TITLE_RE = re.compile(
    r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(\([a-z0-9._/-]+\))?!?:\s+\S"
)
# Dependabot and merge commits do not follow Conventional Commits.
TITLE_EXEMPT_PREFIXES = ("bump ", "merge ", "revert \"")
CHANGELOG = "CHANGELOG.md"
CODE_PREFIXES = ("janito/", "tests/")
DOC_ONLY_PREFIXES = ("docs/", "dev-docs/")
DOC_ONLY_SUFFIXES = (".md", ".rst", ".txt")
DOC_ONLY_FILES = {CHANGELOG, "mkdocs.yml", "README.md", "CONTRIBUTING.md"}

# Path prefix -> label. First match wins per file; a PR gets every label any
# of its files maps to. Labels are created idempotently by the workflow.
LABEL_RULES: list[tuple[str, str]] = [
    ("janito/web/", "web"),
    ("tests/web/", "web"),
    ("janito/shell/", "shell"),
    ("janito/llm_clients/", "llm"),
    ("janito/llm_adapters/", "llm"),
    ("janito/tools/", "tools"),
    ("janito/mcp_client/", "mcp"),
    ("tests/e2e/", "e2e"),
    ("tests/", "tests"),
    (".github/", "ci"),
    ("docs/", "docs"),
    ("dev-docs/", "docs"),
    ("scripts/", "ci"),
]
LABEL_COLORS = {
    "web": "5319e7", "shell": "1d76db", "llm": "0e8a16", "tools": "fbca04",
    "mcp": "fbca04", "e2e": "c5def5", "tests": "c5def5", "ci": "ededed",
    "docs": "0075ca",
}
ADVISORY_FILE_LIMIT = 30


def title_ok(title: str) -> bool:
    lowered = title.lower()
    return bool(TITLE_RE.match(title)) or lowered.startswith(TITLE_EXEMPT_PREFIXES)


def changelog_required(files: list[str]) -> bool:
    """Code under janito/ or tests/ needs a changelog entry; docs/CI-only PRs don't."""
    if CHANGELOG in files:
        return False
    return any(f.startswith(CODE_PREFIXES) for f in files)


def is_docs_only(files: list[str]) -> bool:
    return bool(files) and all(
        f.startswith(DOC_ONLY_PREFIXES) or f.endswith(DOC_ONLY_SUFFIXES) or f in DOC_ONLY_FILES
        or f.startswith(".github/")
        for f in files
    )


def labels_for(files: list[str]) -> list[str]:
    labels: list[str] = []
    for path in files:
        for prefix, label in LABEL_RULES:
            if path.startswith(prefix) and label not in labels:
                labels.append(label)
                break
    return labels


def evaluate(title: str, files: list[str]) -> dict:
    checks = {
        "title": title_ok(title),
        "changelog": not changelog_required(files),
    }
    return {
        "title": title,
        "files": files,
        "file_count": len(files),
        "checks": checks,
        "passed": all(checks.values()),
        "docs_only": is_docs_only(files),
        "labels": labels_for(files),
        "advisories": [
            f"large PR: {len(files)} files (advisory limit {ADVISORY_FILE_LIMIT})"
        ] if len(files) > ADVISORY_FILE_LIMIT else [],
    }


def render_markdown(result: dict) -> str:
    checks = result["checks"]
    lines = [
        "<!-- janito-pr-check -->",
        "### Janito PR auto-checks",
        "",
        f"- {'✅' if checks['title'] else '❌'} **Title:** conventional-commit title"
        + ("" if checks["title"] else f" — got `{result['title']}`; expected e.g. `feat(web): …`, `fix: …`"),
        f"- {'✅' if checks['changelog'] else '❌'} **Changelog:**"
        + (
            " `CHANGELOG.md` updated (or not required for this change)"
            if checks["changelog"]
            else " code changed under `janito/`/`tests/` but `CHANGELOG.md` is untouched — add an `[Unreleased]` entry"
        ),
        f"- ℹ️ **Files:** {result['file_count']}"
        + (" (docs/CI only)" if result["docs_only"] else ""),
    ]
    lines += [f"- ⚠️ {note}" for note in result["advisories"]]
    if result["labels"]:
        lines.append(f"- 🏷️ Labels: {', '.join('`' + label + '`' for label in result['labels'])}")
    lines.append("")
    lines.append(
        "_Checks: `Test (Python …)`, `E2E`, `Web JS`, and this job. "
        "Maintainers: keep them required in branch protection._"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True)
    parser.add_argument("--files", required=True, help="file with one changed path per line, or - for stdin")
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.files == "-" else Path(args.files).read_text(encoding="utf-8")
    files = [line.strip() for line in raw.splitlines() if line.strip()]
    result = evaluate(args.title, files)

    print(render_markdown(result))
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a", encoding="utf-8") as handle:
            handle.write(f"labels={','.join(result['labels'])}\n")
            handle.write(f"passed={'true' if result['passed'] else 'false'}\n")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
