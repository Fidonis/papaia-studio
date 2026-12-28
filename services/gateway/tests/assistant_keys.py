"""Test keys and token builders for the assistant channel (ADR-0072)."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from papaia_studio_gateway.assistant_auth import CONTEXT_TYPE, PARTICIPANTS_TYPE, token_hash

ISSUER = "https://idp.example.com/realms/acme"
AUDIENCE = "papaia-studio-assist"
CONTEXT_ISSUER = "https://assist.example.com"


@dataclass
class AssistKeys:
    """An identity provider key (RS256) and Assist's context key (ES256)."""

    idp: rsa.RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    ctx: ec.EllipticCurvePrivateKey = field(
        default_factory=lambda: ec.generate_private_key(ec.SECP256R1())
    )

    def idp_jwks(self) -> dict[str, Any]:
        jwk = json.loads(RSAAlgorithm.to_jwk(self.idp.public_key()))
        return {"keys": [{**jwk, "kid": "idp-1", "use": "sig", "alg": "RS256"}]}

    def ctx_jwks(self) -> dict[str, Any]:
        jwk = json.loads(ECAlgorithm.to_jwk(self.ctx.public_key()))
        return {"keys": [{**jwk, "kid": "ctx-1", "use": "sig", "alg": "ES256"}]}

    def token(self, sub: str = "u-alice", *, exp_in: int = 240, **overrides: Any) -> str:
        """A person token; ``exp_in`` is its lifetime in seconds from now, not from collection."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "sub": sub,
            "aud": AUDIENCE,
            "azp": "assist-gate",
            "iat": now,
            "exp": now + exp_in,
            "groups": ["purchasing", "hr"],
            "department": "north",
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, self.idp, algorithm="RS256", headers={"kid": "idp-1"})

    def context(
        self,
        bearer: str,
        sub: str = "u-alice",
        *,
        key: Any = None,
        exp_in: int = 50,
        **overrides: Any,
    ) -> str:
        """A signed call context; ``exp_in`` as in :meth:`token`."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": CONTEXT_ISSUER,
            "aud": AUDIENCE,
            "sub": sub,
            "act": {"sub": "assist:team-helper"},
            "ty_tok": token_hash(bearer),
            "ty_room": "direct",
            "iat": now,
            "exp": now + exp_in,
            "jti": uuid.uuid4().hex,
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(
            claims,
            key or self.ctx,
            algorithm="ES256",
            headers={"kid": "ctx-1", "typ": CONTEXT_TYPE},
        )

    def participants(
        self, *subs: str, key: Any = None, header: dict[str, Any] | None = None, **overrides: Any
    ) -> str:
        """A signed participant list of a group room (``X-Papaia-Room-Participants``)."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": CONTEXT_ISSUER,
            "aud": AUDIENCE,
            "qid": "q-" + uuid.uuid4().hex[:12],
            "room_id": "room-7",
            "participants": list(subs),
            "iat": now,
            "exp": now + 50,
            "jti": str(uuid.uuid4()),
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        headers = header if header is not None else {"kid": "ctx-1", "typ": PARTICIPANTS_TYPE}
        return jwt.encode(claims, key or self.ctx, algorithm="ES256", headers=headers)
