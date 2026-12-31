"""Malware scan of uploaded files through ClamAV's ``clamd`` (ADR-0117).

The gateway streams each file with the ``INSTREAM`` command: ``zINSTREAM\\0``,
then chunks of a four-byte big-endian length and the bytes, then a zero length.
``clamd`` answers ``stream: OK`` or ``stream: <signature> FOUND``. Every other
answer (``... ERROR``, a size limit, a closed connection, a timeout) is a
failure, and a failure refuses the upload: a configured scanner that cannot
answer never lets a file through.

Size limits: ``clamd`` stops reading a stream above its ``StreamMaxLength``
(25 MiB unless configured), answers ``INSTREAM size limit exceeded. ERROR`` and
closes the connection, often while the gateway is still sending. The gateway
then reads the answer that is already there and refuses the file as too large
(:class:`ScannerLimitError`), never as clean. Above ``MaxFileSize`` or
``MaxScanSize`` clamd answers ``OK`` without having scanned everything unless
``AlertExceedsMax`` is on; the shipped deployments set it, and their limits
(64 MiB) are at least the gateway's highest file size
(:data:`~papaia_studio_gateway.file_safety.MAX_FILE_BYTES`).

Transport: ``clamd`` itself speaks plain TCP. The deployments keep it on an
internal network without a published port, which is the control for the link.
Where the link has to cross a network that is not trusted, ``tls://host:port``
connects with TLS to a terminating proxy in front of clamd (for example a
stunnel sidecar), verified against the configured CA, optionally with a client
certificate.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import ssl
from dataclasses import dataclass
from typing import Final, Literal, Protocol

__all__ = [
    "ClamdScanner",
    "FileScanner",
    "ScanResult",
    "ScannerError",
    "ScannerLimitError",
    "parse_address",
]

_CHUNK: Final = 64 * 1024
_ADDRESS: Final = re.compile(
    r"^(?:(?P<scheme>tcp|tls)://)?(?P<host>[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):(?P<port>\d{1,5})$"
)
_FOUND: Final = re.compile(r"^stream: (?P<signature>[^\r\n]{1,200}) FOUND$")
_LIMIT: Final = "INSTREAM size limit exceeded. ERROR"
#: How long the answer of a scanner that hung up mid-stream may take to be read.
_LATE_ANSWER_SECONDS: Final = 2.0


class ScannerError(RuntimeError):
    """The scanner did not give a usable answer; the upload is refused."""


class ScannerLimitError(ScannerError):
    """The file is above the scanner's stream limit; the upload is refused as too large."""


@dataclass(frozen=True, slots=True)
class ScanResult:
    """The scanner's verdict; ``signature`` names what was found."""

    verdict: Literal["clean", "infected"]
    signature: str | None = None


class FileScanner(Protocol):
    """Something that scans bytes for malware."""

    name: str

    async def scan(self, data: bytes) -> ScanResult:
        """Scan; raises :class:`ScannerError` when there is no usable answer."""
        ...


def parse_address(value: str) -> tuple[str, int]:
    """``host:port``, ``tcp://host:port`` or ``tls://host:port``; else ``ValueError``."""
    match = _ADDRESS.fullmatch(value.strip())
    if match is None:
        raise ValueError("expected host:port, tcp://host:port or tls://host:port")
    port = int(match.group("port"))
    if not 1 <= port <= 65535:  # noqa: PLR2004
        raise ValueError("port out of range")
    return match.group("host").strip("[]"), port


def uses_tls(value: str) -> bool:
    """Whether the address asks for TLS (``tls://``)."""
    return value.strip().startswith("tls://")


class ClamdScanner:
    """``clamd`` over TCP (or TLS to a terminating proxy) with ``INSTREAM``."""

    name = "clamav"

    def __init__(
        self, address: str, *, timeout: float = 60.0, tls: ssl.SSLContext | None = None
    ) -> None:
        self.host, self.port = parse_address(address)
        self.timeout = timeout
        #: ``None`` for plain TCP; a ``tls://`` address always gets a context.
        self.tls = (tls or ssl.create_default_context()) if uses_tls(address) else None

    async def scan(self, data: bytes) -> ScanResult:
        """Stream ``data`` to clamd and read its verdict."""
        try:
            return await asyncio.wait_for(self._scan(data), self.timeout)
        except TimeoutError:
            raise ScannerError("scanner did not answer in time") from None
        except ssl.SSLError as exc:
            raise ScannerError(f"scanner TLS failed: {type(exc).__name__}") from None
        except OSError as exc:
            raise ScannerError(f"scanner unreachable: {type(exc).__name__}") from None

    async def _scan(self, data: bytes) -> ScanResult:
        reader, writer = await asyncio.open_connection(
            self.host,
            self.port,
            ssl=self.tls,
            server_hostname=self.host if self.tls is not None else None,
        )
        try:
            try:
                await self._send(writer, data)
            except OSError:
                # clamd hangs up when a stream passes its limit, usually while
                # chunks are still on their way; its answer may already be here.
                raw = await self._late_answer(reader)
                if raw is None:
                    raise ScannerError("scanner closed the connection") from None
            else:
                raw = await reader.readuntil(b"\0")
        except asyncio.IncompleteReadError:
            raise ScannerError("scanner closed the connection") from None
        except asyncio.LimitOverrunError:
            raise ScannerError("scanner answer too long") from None
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()
        return interpret(raw.rstrip(b"\0").decode("utf-8", "replace").strip())

    @staticmethod
    async def _send(writer: asyncio.StreamWriter, data: bytes) -> None:
        writer.write(b"zINSTREAM\0")
        for offset in range(0, len(data), _CHUNK):
            chunk = data[offset : offset + _CHUNK]
            writer.write(len(chunk).to_bytes(4, "big") + chunk)
            await writer.drain()
        writer.write(b"\0\0\0\0")
        await writer.drain()

    @staticmethod
    async def _late_answer(reader: asyncio.StreamReader) -> bytes | None:
        try:
            return await asyncio.wait_for(reader.readuntil(b"\0"), _LATE_ANSWER_SECONDS)
        except (TimeoutError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            return None


def interpret(answer: str) -> ScanResult:
    """The verdict of one ``INSTREAM`` answer; anything unexpected is an error."""
    if answer == "stream: OK":
        return ScanResult("clean")
    found = _FOUND.fullmatch(answer)
    if found is not None and not found.group("signature").endswith("ERROR"):
        return ScanResult("infected", found.group("signature"))
    if answer == _LIMIT:
        raise ScannerLimitError("file above the scanner's stream limit")
    raise ScannerError("unexpected scanner answer")
