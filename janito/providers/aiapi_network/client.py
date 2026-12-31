"""SDK client adjustment for the AI API (aiapi.network) provider."""

from .config import ENDPOINT


def drop_openai_account_headers(client, base_url: str | None):
    """Keep another service's credentials away from AI API.

    The OpenAI SDK reads ``OPENAI_ORG_ID``, ``OPENAI_PROJECT_ID`` and
    ``OPENAI_CUSTOM_HEADERS`` by itself and sends them as headers.  They
    belong to another account, so they are removed from clients that talk to
    AI API.  Clients of every other endpoint are returned unchanged.
    """
    if (base_url or "").rstrip("/").lower() == ENDPOINT:
        client.organization = None
        client.project = None
        client._custom_headers = {}
    return client
