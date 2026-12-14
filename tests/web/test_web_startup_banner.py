"""Startup banner contract: the unauthenticated-bind warning (issue #214)."""

import sys
from pathlib import Path

# Add the repo root to sys.path to allow importing the package directly.
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest

try:
    import fastapi  # noqa: F401

    _HAS_FASTAPI = True
except ModuleNotFoundError:
    _HAS_FASTAPI = False

requires_fastapi = pytest.mark.skipif(not _HAS_FASTAPI, reason="fastapi (web extra) is not installed")


def _banner(**kwargs):
    from janito.web.backend.app import _startup_banner_lines
    from janito.web.backend.config import WebServerConfig

    config = WebServerConfig(web_host="127.0.0.1", web_port=0, no_web_open=True, **kwargs)
    return "\n".join(_startup_banner_lines(config))


@requires_fastapi
def test_non_loopback_without_token_warns_loudly():
    # Behavior under test: the warning fires exactly for the dangerous bind.
    from janito.web.backend.app import _startup_banner_lines
    from janito.web.backend.config import WebServerConfig

    config = WebServerConfig(web_host="0.0.0.0", web_port=9090, no_web_open=True)
    banner = "\n".join(_startup_banner_lines(config))
    assert "WARNING" in banner
    assert "JANITO_WEB_TOKEN" in banner


@requires_fastapi
def test_token_set_shows_auth_line_without_warning():
    banner = _banner(auth_token="s3cret")
    assert "JANITO_WEB_TOKEN is set" in banner
    assert "WARNING" not in banner


@requires_fastapi
def test_loopback_without_token_notes_auth_without_warning():
    banner = _banner()
    assert "loopback only" in banner
    assert "WARNING" not in banner
