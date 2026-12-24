"""Sign-in metadata for modules that call the server by its service name (ADR-0094).

Chat clients reach the server at the Studio URL and sign in at Studio's
gateway, and the server's metadata says so. A module of the papaia stack calls
the service name from the platform catalog with a token of the platform's
identity provider. Before it exchanges a person's token, the workplace reads
who issues tokens for the server: the metadata has to be on the host it calls
and has to name the platform's issuer. Studio's gateway in that place made the
workplace refuse the server, so none of its tools ever arrived there.

So a request that names the internal host gets the metadata of that host. What
is accepted does not change here: the gateway checks every token.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any, Final

from starlette.responses import JSONResponse

__all__ = ["InternalNameMetadata"]

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
AsgiApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_WELL_KNOWN: Final = "/.well-known/oauth-protected-resource"
_UNAUTHORIZED: Final = 401


class InternalNameMetadata:
    """ASGI middleware: metadata and 401 challenge for requests to ``host``."""

    def __init__(self, app: AsgiApp, *, host: str, path: str, issuer: str) -> None:
        self._app = app
        self._host = host.lower().encode("ascii")
        self._paths = {_WELL_KNOWN, _WELL_KNOWN + path}
        self._document = {
            "resource": f"http://{host}{path}",
            "authorization_servers": [issuer],
            "bearer_methods_supported": ["header"],
        }
        self._challenge = (
            f'Bearer error="invalid_token", error_description="Authentication required", '
            f'resource_metadata="http://{host}{_WELL_KNOWN}{path}"'
        ).encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer the metadata and correct the challenge; everything else passes unchanged."""
        named = scope.get("type") == "http" and any(
            name == b"host" and value.lower() == self._host for name, value in scope["headers"]
        )
        if not named:
            await self._app(scope, receive, send)
            return
        if scope["path"] in self._paths and scope["method"] in {"GET", "HEAD"}:
            await JSONResponse(self._document)(scope, receive, send)
            return

        async def challenged(message: MutableMapping[str, Any]) -> None:
            if (
                message.get("type") == "http.response.start"
                and message.get("status") == _UNAUTHORIZED
            ):
                kept = [h for h in message["headers"] if h[0].lower() != b"www-authenticate"]
                message["headers"] = [*kept, (b"www-authenticate", self._challenge)]
            await send(message)

        await self._app(scope, receive, challenged)
