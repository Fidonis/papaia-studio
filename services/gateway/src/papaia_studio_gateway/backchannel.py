"""The gateway's outbound HTTP client, with the identity provider on the platform network.

In the papaia add-on the gateway has no route off the host (STU-13). The
issuer is the browser-facing URL of the identity provider; discovery, token,
key and exchange calls go to the provider's internal origin
(``PAPAIA_STUDIO_OIDC_BACKCHANNEL_ORIGIN``, for example
``https://keycloak:8443``) with the URL path unchanged. Everything the
protocol compares (issuer, endpoints, the ``Host`` header) stays public.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import httpx

from papaia_studio_core.backchannel import Backchannel
from papaia_studio_gateway.config import Settings

__all__ = ["BackchannelTransport", "outbound_client"]


class BackchannelTransport(httpx.AsyncBaseTransport):
    """Sends requests for the public origin of ``channel`` to its internal origin."""

    def __init__(self, channel: Backchannel, inner: httpx.AsyncBaseTransport | None = None) -> None:
        self._channel = channel
        self._inner = inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Rewrite the connection target; headers (``Host`` included) stay as built."""
        target = self._channel.route(str(request.url))
        if target is not None:
            request.url = httpx.URL(target)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        """Close the wrapped transport."""
        await self._inner.aclose()


def outbound_client(
    settings: Settings,
    *,
    event_hooks: Mapping[str, list[Callable[..., Any]]] | None = None,
) -> httpx.AsyncClient:
    """Client for connectors and the identity provider (no redirects, connector timeout)."""
    transport = None
    if settings.oidc_backchannel_origin is not None:
        transport = BackchannelTransport(
            Backchannel.of(settings.oidc_issuer, settings.oidc_backchannel_origin)
        )
    return httpx.AsyncClient(
        timeout=settings.connector_timeout,
        follow_redirects=False,
        event_hooks=event_hooks,
        transport=transport,
    )
