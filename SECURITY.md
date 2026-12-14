# Security Policy

## Reporting a vulnerability

Please report security vulnerabilities privately through GitHub's
[private vulnerability reporting](https://github.com/joaompinto/janito/security/advisories/new)
("Report a vulnerability" on the Security tab). Do not open a public issue
for a security problem, and do not include secrets or credentials in the
report.

You can expect an initial response within a few days. Fixes are released
as patches on the latest release line and credited in the advisory unless
you prefer to remain anonymous.

## Scope notes for reporters

Janito is an AI coding agent: with write/execute privileges it runs model-
requested tools (including shell commands) on the user's machine by
design. The `--web` UI additionally binds a server whose tool execution
is powerful by design. Reports are most useful where they show a way to
cross a boundary the project actually draws, for example:

- executing code or reading/writing files **beyond the granted privileges**
  (the default session is read-only) or outside the configured workspace;
- reaching the web UI or its API **without** the configured
  `JANITO_WEB_TOKEN`, or bypassing the browser session checks;
- leaking API keys, OAuth tokens, or `secrets.json` contents into logs,
  chat output, or session files;
- XSS in the web UI via model/tool output rendered in the browser.

Setting `--web-host 0.0.0.0` (the Docker default) without
`JANITO_WEB_TOKEN` leaves the UI unauthenticated — the startup banner
warns about this. Use a token (and a TLS-terminating proxy) for any
deployment reachable by others.
