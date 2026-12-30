"""Malware scan of uploaded files through ClamAV's ``clamd`` (ADR-0117).

The gateway streams each file with the ``INSTREAM`` command: ``zINSTREAM\\0``,
then chunks of a four-byte big-endian length and the bytes, then a zero length.
``clamd`` answers ``stream: OK`` or ``stream: <signature> FOUND``. Every other
answer (``... ERROR``, a size limit, a closed connection, a timeout) is a
failure, and a failure refuses the upload: a configured scanner that cannot
answer never lets a file through.

``clamd`` answers ``OK`` for content above its own ``StreamMaxLength``,
``MaxFileSize`` or ``MaxScanSize`` without having read it all, unless it is
told otherwise. The defaults (100 MiB, 100 MiB, 400 MiB) are above the
gateway's highest file size (64 MiB); an operator who lowers them must keep
them above ``PAPAIA_STUDIO_FILE_MAX_BYTES``.

The link is plain TCP inside the deployment's network; ``clamd`` has no TLS.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from dataclasses import dataclass
from typing import Final, Literal, Protocol

__all__ = [
    "ClamdScanner",
    "FileScanner",
    "ScanResult",
    "ScannerError",
    "parse_address",
]

_CHUNK: Final = 64 * 1024
_ADDRESS: Final = re.compile(
    r"^(?:tcp://)?(?P<host>[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):(?P<port>\d{1,5})$"
)
_FOUND: Final = re.compile(r"^stream: (?P<signature>[^\r\n]{1,200}) FOUND$")


class ScannerError(RuntimeError):
    """The scanner did not give a usable answer; the upload is refused."""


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
    """``host:port`` or ``tcp://host:port``; raises ``ValueError`` otherwise."""
    match = _ADDRESS.fullmatch(value.strip())
    if match is None:
        raise ValueError("expected host:port or tcp://host:port")
    port = int(match.group("port"))
    if not 1 <= port <= 65535:  # noqa: PLR2004
        raise ValueError("port out of range")
    return match.group("host").strip("[]"), port


class ClamdScanner:
    """``clamd`` over TCP with ``INSTREAM``."""

    name = "clamav"

    def __init__(self, address: str, *, timeout: float = 60.0) -> None:
        self.host, self.port = parse_address(address)
        self.timeout = timeout

    async def scan(self, data: bytes) -> ScanResult:
        """Stream ``data`` to clamd and read its verdict."""
        try:
            return await asyncio.wait_for(self._scan(data), self.timeout)
        except TimeoutError:
            raise ScannerError("scanner did not answer in time") from None
        except OSError as exc:
            raise ScannerError(f"scanner unreachable: {type(exc).__name__}") from None

    async def _scan(self, data: bytes) -> ScanResult:
        reader, writer = await asyncio.open_connection(self.host, self.port)
        try:
            writer.write(b"zINSTREAM\0")
            for offset in range(0, len(data), _CHUNK):
                chunk = data[offset : offset + _CHUNK]
                writer.write(len(chunk).to_bytes(4, "big") + chunk)
                await writer.drain()
            writer.write(b"\0\0\0\0")
            await writer.drain()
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


def interpret(answer: str) -> ScanResult:
    """The verdict of one ``INSTREAM`` answer; anything unexpected is an error."""
    if answer == "stream: OK":
        return ScanResult("clean")
    found = _FOUND.fullmatch(answer)
    if found is not None and not found.group("signature").endswith("ERROR"):
        return ScanResult("infected", found.group("signature"))
    raise ScannerError("unexpected scanner answer")
