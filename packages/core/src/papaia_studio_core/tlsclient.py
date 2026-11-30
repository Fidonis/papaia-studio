"""Client TLS contexts for outbound links with a private CA or a client certificate.

Used for the language-model backends (ADR-0068) and the SIEM sinks: an
operator names a CA bundle (``*_CA_FILE``), optionally a client certificate
and key (``*_CLIENT_CERT``/``*_CLIENT_KEY``) and the lowest TLS version.
Under the security profile ``kritis`` the lowest version is TLS 1.3 whatever
was configured.
"""

from __future__ import annotations

import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

__all__ = ["ClientTls", "TlsVersion"]

TlsVersion = Literal["1.2", "1.3"]

_VERSIONS = {"1.2": ssl.TLSVersion.TLSv1_2, "1.3": ssl.TLSVersion.TLSv1_3}


@dataclass(frozen=True, slots=True)
class ClientTls:
    """What a client trusts and presents; all fields optional."""

    ca_file: Path | None = None
    client_cert: Path | None = None
    client_key: Path | None = None
    min_version: TlsVersion | None = None

    def __post_init__(self) -> None:
        if (self.client_cert is None) != (self.client_key is None):
            raise ValueError("a client certificate needs its key, and a key its certificate")
        for name in ("ca_file", "client_cert", "client_key"):
            path = getattr(self, name)
            if path is not None and not Path(path).is_file():
                raise ValueError(f"{name} must name a readable file: {path}")

    @property
    def configured(self) -> bool:
        """True when anything differs from the system defaults."""
        return any(v is not None for v in (self.ca_file, self.client_cert, self.min_version))

    def effective_min_version(self, *, strict: bool) -> TlsVersion:
        """The lowest version: ``1.3`` under ``kritis``, else the setting or ``1.2``."""
        if strict:
            return "1.3"
        return self.min_version or "1.2"

    def context(self, *, strict: bool = False) -> ssl.SSLContext:
        """A verifying client context (hostname and chain are always checked)."""
        context = ssl.create_default_context(
            cafile=str(self.ca_file) if self.ca_file is not None else None
        )
        context.minimum_version = _VERSIONS[self.effective_min_version(strict=strict)]
        if self.client_cert is not None and self.client_key is not None:
            context.load_cert_chain(str(self.client_cert), str(self.client_key))
        return context
