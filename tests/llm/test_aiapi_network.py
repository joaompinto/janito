"""
Tests for the AI API provider (``aiapi-network``).

AI API is an aggregator like OpenRouter: no built-in default model, any model
name accepted.  Its SDK clients must not carry the account settings that the
OpenAI SDK picks up from ``OPENAI_*`` environment variables.
"""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import janito.config_dir as config_dir_mod
from janito.auth_config import set_api_key
from janito.llm_clients.openai.completions_api import CompletionsClient
from janito.llm_clients.openai.conversations_api import ResponsesClient
from janito.providers.aiapi_network import client as aiapi_client
from janito.providers.aiapi_network.config import ENDPOINT
from janito.providers.models import Provider
from janito.providers.validation import list_supported_providers, validate_model_name
from janito.runtime_config import resolve_runtime_config
from janito.web.backend.agent import completions as web_completions
from janito.web.backend.agent import responses as web_responses


@pytest.fixture
def temp_config(monkeypatch, tmp_path):
    monkeypatch.setattr(config_dir_mod, "_config_dir", tmp_path / ".janito")


@pytest.fixture
def openai_account(monkeypatch):
    """Settings of someone's OpenAI account in the environment."""
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")  # pragma: allowlist secret
    monkeypatch.setenv("OPENAI_ORG_ID", "openai-org")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "openai-project")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "X-Other-Service: secret")


@pytest.fixture
def server():
    """A local endpoint recording the headers of each chat request."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            seen.append({name.lower(): value for name, value in self.headers.items()})
            message = {"role": "assistant", "content": "ok"}
            body = json.dumps(
                {
                    "id": "r",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "m",
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1", seen
    httpd.shutdown()
    httpd.server_close()


def test_provider_config_shape():
    provider = Provider("aiapi-network")
    assert "aiapi-network" in list_supported_providers()
    assert provider.endpoint_for("Completions") == ENDPOINT
    assert provider.model_config().get("default_api_type") == "Completions"
    assert provider.has_usable_builtin_models() is False
    assert validate_model_name("aiapi-network", "gpt-6.1-terra") == "gpt-6.1-terra"


def test_runtime_config_needs_own_key_and_model(temp_config, openai_account):
    set_api_key("openai", "openai-key")  # pragma: allowlist secret
    with pytest.raises(ValueError, match="aiapi-network"):
        resolve_runtime_config("deepseek-v4.1-flash", "aiapi-network")

    set_api_key("aiapi-network", "aiapi-test")  # pragma: allowlist secret
    with pytest.raises(ValueError, match="model"):
        resolve_runtime_config(None, "aiapi-network")
    assert resolve_runtime_config("deepseek-v4.1-flash", "aiapi-network") == (
        ENDPOINT,
        "aiapi-test",
        "deepseek-v4.1-flash",
    )


REQUEST = {"model": "deepseek-v4.1-flash", "messages": [{"role": "user", "content": "hi"}]}


def _request(client, api_type):
    if api_type == "Responses":
        return client.responses.create(model="deepseek-v4.1-flash", input="hi")
    return client.chat.completions.create(**REQUEST)


def _send_cli(base_url, api_type):
    client_class = {"Completions": CompletionsClient, "Responses": ResponsesClient}[api_type]
    _request(client_class.__new__(client_class)._create_sdk_client(base_url, "aiapi-test"), api_type)


def _send_web(base_url, api_type):
    module = {"Completions": web_completions, "Responses": web_responses}[api_type]

    async def run():
        async with module.create_client(base_url, "aiapi-test") as client:
            await _request(client, api_type)

    asyncio.run(run())


@pytest.mark.parametrize("api_type", ["Completions", "Responses"])
@pytest.mark.parametrize("send", [_send_cli, _send_web])
def test_openai_account_headers_stay_out(monkeypatch, openai_account, server, send, api_type):
    base_url, seen = server
    account_headers = {"openai-organization", "openai-project", "x-other-service"}

    # Any other endpoint keeps the SDK's behavior.
    send(base_url, api_type)
    assert account_headers <= seen[-1].keys()

    monkeypatch.setattr(aiapi_client, "ENDPOINT", base_url)
    send(base_url, api_type)
    assert not account_headers & seen[-1].keys()
    assert seen[-1]["authorization"] == "Bearer aiapi-test"
