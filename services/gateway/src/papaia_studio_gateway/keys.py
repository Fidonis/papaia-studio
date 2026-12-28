"""ES256 signing keys of the gateway token service, with rotation.

Rotation model (spec section 4, "keys rotated, 2 active keys during rotation"):

* A key is *created*, then *published* in the JWKS immediately, but only used
  for signing after ``activation_delay``. Verifiers that cache the JWKS
  therefore learn a new key before the first token signed with it arrives.
* The *signing key* is the newest key whose activation time has passed.
* The previous key stays published for ``retire_after`` once its successor
  became the signing key, so tokens it signed (lifetime at most 300 s) remain
  verifiable. After that it is removed from the JWKS and from storage.
* When the signing key is older than ``rotation_period`` and no successor is
  pending, :meth:`KeyRing.maintain` creates one.

During a rotation the JWKS therefore contains exactly two keys. ``kid`` is the
RFC 7638 JWK thumbprint, so a ``kid`` can never point at a different key.

Storage: :class:`FileKeyStore` keeps PKCS#8 PEM files named
``<created-unix>-<kid>.pem`` (mode 0600) in ``PAPAIA_STUDIO_STS_KEYS_DIR``, shared by
all replicas. When the directory is read-only (for example a Kubernetes
secret), rotation is performed outside the gateway by adding a file.
:class:`MemoryKeyStore` is for tests and single-replica development only.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from psycopg_pool import AsyncConnectionPool

from papaia_studio_gateway.crypto import b64url_encode

__all__ = [
    "FileKeyStore",
    "KeyRing",
    "KeyStore",
    "MemoryKeyStore",
    "SigningKey",
    "first_maintenance",
    "jwk_thumbprint",
]

_LOG = logging.getLogger("papaia_studio.gateway.keys")
# Advisory lock key: an arbitrary constant reserved for the first signing key.
_FIRST_KEY_LOCK = 0x7459_6778
_FILE_PATTERN = re.compile(r"^(\d{1,12})-([A-Za-z0-9_-]{43})\.pem$")


def _int_bytes(value: int) -> bytes:
    return value.to_bytes(32, "big")


def public_jwk(public_key: ec.EllipticCurvePublicKey) -> dict[str, str]:
    """Public JWK members of a P-256 key (without ``kid``/``use``/``alg``)."""
    numbers = public_key.public_numbers()
    return {
        "crv": "P-256",
        "kty": "EC",
        "x": b64url_encode(_int_bytes(numbers.x)),
        "y": b64url_encode(_int_bytes(numbers.y)),
    }


def jwk_thumbprint(public_key: ec.EllipticCurvePublicKey) -> str:
    """RFC 7638 thumbprint (SHA-256, base64url) of an EC public key."""
    canonical = json.dumps(public_jwk(public_key), separators=(",", ":"), sort_keys=True)
    return b64url_encode(hashlib.sha256(canonical.encode("ascii")).digest())


@dataclass(frozen=True, slots=True)
class SigningKey:
    """One ES256 key with its creation time."""

    kid: str
    created_at: datetime
    private_key: ec.EllipticCurvePrivateKey

    def __repr__(self) -> str:  # never print key material
        return f"SigningKey(kid={self.kid!r}, created_at={self.created_at.isoformat()})"

    @classmethod
    def generate(cls, now: datetime) -> SigningKey:
        """Create a fresh P-256 key."""
        private = ec.generate_private_key(ec.SECP256R1())
        return cls(jwk_thumbprint(private.public_key()), now, private)

    def jwk(self) -> dict[str, str]:
        """Public JWK including ``kid``, ``use`` and ``alg``."""
        return {
            **public_jwk(self.private_key.public_key()),
            "kid": self.kid,
            "use": "sig",
            "alg": "ES256",
        }

    def pem(self) -> bytes:
        """PKCS#8 PEM of the private key."""
        return self.private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )


class KeyStore(Protocol):
    """Persistence for signing keys."""

    def load(self) -> list[SigningKey]:
        """All stored keys."""
        ...

    def save(self, key: SigningKey) -> bool:
        """Persist a new key; return ``False`` if storage is read-only."""
        ...

    def delete(self, key: SigningKey) -> None:
        """Remove a retired key (best effort)."""
        ...


class MemoryKeyStore:
    """In-process key storage (tests and single-replica development)."""

    def __init__(self) -> None:
        self._keys: dict[str, SigningKey] = {}

    def load(self) -> list[SigningKey]:
        """All stored keys."""
        return list(self._keys.values())

    def save(self, key: SigningKey) -> bool:
        """Store a key."""
        self._keys[key.kid] = key
        return True

    def delete(self, key: SigningKey) -> None:
        """Remove a key."""
        self._keys.pop(key.kid, None)


class FileKeyStore:
    """PEM files in a directory shared by all gateway replicas."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory

    def load(self) -> list[SigningKey]:
        """Read every well-formed key file; malformed files are skipped with a warning."""
        keys: list[SigningKey] = []
        if not self._dir.is_dir():
            return keys
        for path in sorted(self._dir.iterdir()):
            match = _FILE_PATTERN.fullmatch(path.name)
            if match is None or path.is_symlink() or not path.is_file():
                continue
            try:
                loaded = serialization.load_pem_private_key(path.read_bytes(), password=None)
            except (OSError, ValueError, TypeError):
                _LOG.warning("skipping unreadable signing key file", extra={"file": path.name})
                continue
            if not isinstance(loaded, ec.EllipticCurvePrivateKey) or not isinstance(
                loaded.curve, ec.SECP256R1
            ):
                _LOG.warning("skipping signing key that is not P-256", extra={"file": path.name})
                continue
            kid = jwk_thumbprint(loaded.public_key())
            if kid != match.group(2):
                _LOG.warning("skipping signing key whose name does not match its thumbprint")
                continue
            created = datetime.fromtimestamp(int(match.group(1)), UTC)
            keys.append(SigningKey(kid, created, loaded))
        return keys

    def save(self, key: SigningKey) -> bool:
        """Write the key atomically with mode 0600; ``False`` if not writable."""
        name = f"{int(key.created_at.timestamp())}-{key.kid}.pem"
        try:
            self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self._dir / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return True
        except OSError:
            return False
        with os.fdopen(fd, "wb") as handle:
            handle.write(key.pem())
        return True

    def delete(self, key: SigningKey) -> None:
        """Remove the key file (best effort; another replica may have done it)."""
        name = f"{int(key.created_at.timestamp())}-{key.kid}.pem"
        try:
            (self._dir / name).unlink()
        except FileNotFoundError:
            pass
        except OSError:
            _LOG.warning("could not delete retired signing key", extra={"kid": key.kid})


async def first_maintenance(ring: KeyRing, pool: AsyncConnectionPool[Any] | None) -> None:
    """:meth:`KeyRing.maintain` at start, one gateway of the installation at a time.

    Whoever waits for the lock finds the key of the one before and creates none.
    Without a database there is a single gateway and nothing to wait for.
    """
    if pool is None:
        ring.maintain()
        return
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (_FIRST_KEY_LOCK,))
        await asyncio.to_thread(ring.maintain)


class KeyRing:
    """Selects the signing key and the published key set; performs rotation."""

    def __init__(
        self,
        store: KeyStore,
        *,
        rotation_period: timedelta,
        activation_delay: timedelta,
        retire_after: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if retire_after <= timedelta(0):
            raise ValueError("retire_after must be positive")
        self._store = store
        self._rotation = rotation_period
        self._activation = activation_delay
        self._retire_after = retire_after
        self._clock = clock
        self._keys: list[SigningKey] = []

    @property
    def keys(self) -> tuple[SigningKey, ...]:
        """Current keys, oldest first."""
        return tuple(self._keys)

    def _active_at(self, key: SigningKey) -> datetime:
        return key.created_at + self._activation

    def _sorted(self, keys: list[SigningKey]) -> list[SigningKey]:
        return sorted(keys, key=lambda k: (k.created_at, k.kid))

    def reload(self) -> None:
        """Refresh the in-memory view from storage."""
        self._keys = self._sorted(self._store.load())

    def maintain(self) -> None:
        """Reload, create a first or successor key when due, drop retired keys.

        Safe to run concurrently on several replicas once a key exists: the worst
        case is two successor keys created at the same moment, which are both
        published before the newer one signs. The *first* key signs at once, so
        the start of a gateway runs this under a database lock
        (:func:`first_maintenance`); otherwise two gateways on an empty store
        would each sign with a key the other does not publish yet.
        """
        self.reload()
        now = self._clock()
        if not self._keys:
            # Bootstrapping: the first key signs immediately (nothing to wait for).
            first = SigningKey.generate(now - self._activation)
            if not self._store.save(first):
                raise RuntimeError("no signing key available and the key store is read-only")
            self._keys = [first]
            return
        signing = self.signing_key()
        pending = [k for k in self._keys if self._active_at(k) > now]
        if not pending and now - self._active_at(signing) >= self._rotation:
            successor = SigningKey.generate(now)
            if self._store.save(successor):
                self._keys = self._sorted([*self._keys, successor])
            else:
                _LOG.warning("signing key is due for rotation but the key store is read-only")
        for key in self._retired():
            self._store.delete(key)
        retired = {k.kid for k in self._retired()}
        self._keys = [k for k in self._keys if k.kid not in retired]

    def signing_key(self) -> SigningKey:
        """Newest key whose activation time has passed (oldest key as fallback)."""
        if not self._keys:
            raise RuntimeError("key ring is empty; call maintain() first")
        now = self._clock()
        active = [k for k in self._keys if self._active_at(k) <= now]
        return active[-1] if active else self._keys[0]

    def _retired(self) -> list[SigningKey]:
        now = self._clock()
        signing = self.signing_key()
        successor_since = self._active_at(signing)
        return [
            k
            for k in self._keys
            if k.created_at < signing.created_at and now - successor_since >= self._retire_after
        ]

    def published(self) -> list[SigningKey]:
        """Keys in the JWKS: signing key, pending successors and the predecessor in overlap."""
        retired = {k.kid for k in self._retired()}
        signing = self.signing_key()
        older = [
            k for k in self._keys if k.created_at < signing.created_at and k.kid not in retired
        ]
        newer = [k for k in self._keys if k.created_at >= signing.created_at]
        return [*older[-1:], *newer]

    def jwks(self) -> dict[str, Any]:
        """The JWKS document for ``/.well-known/jwks.json``."""
        return {"keys": [k.jwk() for k in self.published()]}

    def find(self, kid: str) -> SigningKey | None:
        """Published key with ``kid`` (used by tests and the token verifier)."""
        for key in self.published():
            if key.kid == kid:
                return key
        return None
