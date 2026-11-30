"""Token endpoint double for the gateway tests: RFC 8693 answers as the core realm gives them.

The double models the realm rules the gateway relies on (security 1.2, 1.4):
one ``audience`` and exactly the matching ``aud-<a>`` scope per request, an
issued token whose ``aud`` is that audience alone, ``azp`` the requesting
client and ``sub``, ``sid`` and ``auth_time`` taken over from the subject
token. A person marked as revoked gets ``invalid_grant``. Signatures use a
dummy key: neither the gateway nor the kit verify them, the resource server does.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs

import httpx
import jwt

GATEWAY_CLIENT = "papaia-studio-gateway"
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"  # noqa: S105 - a URN
_DUMMY_KEY = "dummy-signing-key-of-the-issuer-double-only"


def person_token(
    sub: str = "u-alice",
    *,
    azp: str = GATEWAY_CLIENT,
    sid: str = "sid-alice",
    lifetime: int = 600,
    now: float | None = None,
    **extra: Any,
) -> str:
    """A session access token of the gateway's own sign-in."""
    issued_at = int(time.time() if now is None else now)
    claims = {
        "iss": "https://idp.example.com/realms/papaia",
        "sub": sub,
        "azp": azp,
        "sid": sid,
        "auth_time": issued_at - 5,
        "iat": issued_at,
        "exp": issued_at + lifetime,
        "person_id": sub,
        **extra,
    }
    return jwt.encode(claims, _DUMMY_KEY, algorithm="HS256")


def claims_of(token: str) -> dict[str, Any]:
    """The claims of a token issued by the double (signature not checked)."""
    claims: dict[str, Any] = jwt.decode(token, options={"verify_signature": False})
    return claims


class IssuerDouble:
    """A respx side effect for the token endpoint; records every form it receives."""

    def __init__(self, *, lifetime: int = 300, clock: Callable[[], float] = time.time) -> None:
        self.lifetime = lifetime
        self.clock = clock
        self.forms: list[dict[str, list[str]]] = []
        self.revoked: set[str] = set()
        #: Audiences the double adds to every issued token (a broken realm).
        self.extra_audiences: tuple[str, ...] = ()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode("ascii"))
        self.forms.append(form)
        subject = claims_of(form["subject_token"][0])
        if subject["sub"] in self.revoked:
            return httpx.Response(400, json={"error": "invalid_grant"})
        audiences = form.get("audience", [])
        aud_scopes = [s for s in " ".join(form.get("scope", [])).split() if s.startswith("aud-")]
        if len(audiences) != 1 or aud_scopes != [f"aud-{audiences[0]}"]:
            return httpx.Response(400, json={"error": "invalid_request"})
        now = int(self.clock())
        aud: str | list[str] = audiences[0]
        if self.extra_audiences:
            aud = [audiences[0], *self.extra_audiences]
        token = jwt.encode(
            {
                "iss": subject["iss"],
                "sub": subject["sub"],
                "azp": subject["azp"],
                "aud": aud,
                "sid": subject.get("sid"),
                "auth_time": subject.get("auth_time"),
                "iat": now,
                "exp": now + self.lifetime,
            },
            _DUMMY_KEY,
            algorithm="HS256",
        )
        return httpx.Response(
            200,
            json={
                "access_token": token,
                "token_type": "Bearer",
                "expires_in": self.lifetime,
                "issued_token_type": ACCESS_TOKEN_TYPE,
            },
        )

    def audiences(self) -> list[list[str]]:
        """The ``audience`` values of each request, in order."""
        return [form.get("audience", []) for form in self.forms]
