"""Runtime half of the no-egress guarantee: the platform prelude.

The static checks in :mod:`papaia_studio_core.checks.patterns` tell authors early
that code tries to reach the network; the browser enforces the sandbox. Some
channels are invisible to CSP, though: WebRTC sends ICE candidates to
STUN/TURN servers whatever ``connect-src`` says, and a same-origin
``about:blank`` iframe hands app code a fresh copy of every constructor. The
*prelude* closes those gaps at runtime. It is a small script that the
app-host (and ``papaia-studio dev``) inserts as the very first script of every app
document; see ``prelude.js`` for what it does and why.

This module is the single source for

* the prelude text (shell origin filled in) and its content-addressed path,
* how the prelude is inserted into a document,
* the list of globals the prelude disables (the static checks flag the same
  names, so authors learn about a blocked API before runtime does), and
* the closed vocabulary of APIs the prelude reports to the shell.

Pure functions only; no I/O beyond reading the packaged script once.
"""

from __future__ import annotations

import hashlib
import re
from functools import cache
from importlib import resources
from typing import Final

__all__ = [
    "BLOCKED_GLOBALS",
    "CSP_DIRECTIVES",
    "FRAME_TAGS",
    "PRELUDE_ROUTE_PREFIX",
    "REPORTED_APIS",
    "contains_frame_markup",
    "inject_prelude",
    "prelude_path",
    "prelude_source",
]

#: Globals the prelude replaces with throwing stubs (``prelude.js`` GLOBALS).
BLOCKED_GLOBALS: Final = (
    "fetch",
    "XMLHttpRequest",
    "WebSocket",
    "WebSocketStream",
    "EventSource",
    "WebTransport",
    "RTCPeerConnection",
    "webkitRTCPeerConnection",
    "mozRTCPeerConnection",
    "RTCDataChannel",
    "RTCRtpSender",
    "RTCRtpReceiver",
    "RTCIceTransport",
    "RTCSctpTransport",
    "RTCDtlsTransport",
    "Worker",
    "SharedWorker",
    "BroadcastChannel",
    "PresentationRequest",
    "PaymentRequest",
    "Notification",
    "open",
    "print",
)

#: CSP directives whose violations the prelude reports as ``csp.<directive>``.
CSP_DIRECTIVES: Final = (
    "default-src",
    "connect-src",
    "img-src",
    "media-src",
    "font-src",
    "style-src",
    "style-src-elem",
    "style-src-attr",
    "script-src",
    "script-src-elem",
    "script-src-attr",
    "frame-src",
    "child-src",
    "worker-src",
    "object-src",
    "manifest-src",
    "form-action",
    "base-uri",
    "trusted-types",
    "require-trusted-types-for",
)

#: Every ``api`` value the prelude may report. The shell bridge accepts no
#: other value, so a report can never carry app data.
REPORTED_APIS: Final = frozenset(
    {
        *BLOCKED_GLOBALS,
        "sendBeacon",
        "serviceWorker",
        "mediaDevices",
        "clipboard",
        "share",
        "registerProtocolHandler",
        "nested-frame",
        "setHTMLUnsafe",
        "parseHTMLUnsafe",
        "document.write",
        "document.open",
        "execCommand",
        "navigation",
        *(f"csp.{directive}" for directive in CSP_DIRECTIVES),
    }
)

#: Elements that create a nested browsing context (a fresh JavaScript realm).
FRAME_TAGS: Final = ("iframe", "frame", "frameset", "object", "embed", "portal", "fencedframe")

#: Path prefix under which the app-host serves the prelude.
PRELUDE_ROUTE_PREFIX: Final = "/_ty/"

_PLACEHOLDER: Final = "__TY_SHELL_ORIGIN__"
_ORIGIN_RE: Final = re.compile(r"^https?://[A-Za-z0-9.\[\]:-]{1,255}$")
_FRAME_MARKUP_RE: Final = re.compile(
    rb"<\s*(?:" + b"|".join(t.encode() for t in FRAME_TAGS) + rb")(?=[\s/>])", re.IGNORECASE
)
_BOM: Final = b"\xef\xbb\xbf"
_LEADING_RE: Final = re.compile(rb"\A(?:\s+|<!--.*?-->)*", re.DOTALL)
_DOCTYPE_RE: Final = re.compile(rb"\A<!doctype[^>]{0,256}>", re.IGNORECASE)


@cache
def _template() -> str:
    return (resources.files("papaia_studio_core.checks") / "prelude.js").read_text(encoding="utf-8")


def prelude_source(shell_origin: str) -> bytes:
    """The prelude script with the shell origin filled in.

    The origin is the only target the prelude (and the SDK, which reads it
    from the prelude) ever posts messages to, so no message from an app
    frame is sent with a wildcard target origin. It is validated here because
    it ends up inside a JavaScript string literal.
    """
    if not _ORIGIN_RE.match(shell_origin):
        raise ValueError("shell origin must be a bare http(s) origin")
    return _template().replace(_PLACEHOLDER, shell_origin).encode("utf-8")


def prelude_path(shell_origin: str) -> str:
    """Content-addressed path of the prelude: changes whenever its bytes change.

    The path is cached immutably by browsers; a new prelude (new platform
    version or new shell origin) gets a new path, so no stale copy runs.
    """
    digest = hashlib.sha256(prelude_source(shell_origin)).hexdigest()[:24]
    return f"{PRELUDE_ROUTE_PREFIX}prelude-{digest}.js"


def inject_prelude(document: bytes, script_path: str) -> bytes:
    """Insert ``<script src=script_path>`` as the first element of ``document``.

    The tag goes directly after the doctype (or at the very start when there
    is none), *not* after ``<head>``: a document may contain a script before
    its ``<head>`` tag, which the HTML parser would run first. A classic,
    parser-blocking script at that position runs before any other script of
    the document. Leading whitespace and comments are skipped so that a
    doctype after a comment still keeps the document in standards mode.
    """
    # A single leading slash: "//host/x.js" would load from another host.
    if not re.fullmatch(r"/[A-Za-z0-9_.-][A-Za-z0-9/_.-]{0,127}", script_path):
        raise ValueError("prelude path must be a plain absolute path")
    tag = f'<script src="{script_path}"></script>'.encode("ascii")
    body = document.removeprefix(_BOM)
    lead = _LEADING_RE.match(body)
    lead_end = lead.end() if lead else 0
    doctype = _DOCTYPE_RE.match(body[lead_end:])
    position = lead_end + doctype.end() if doctype else 0
    return body[:position] + tag + body[position:]


def contains_frame_markup(document: bytes) -> bool:
    """True when the markup contains a frame-like start tag anywhere.

    Deliberately coarse: a frame tag inside a comment or a script string also
    matches. Frames are never legitimate in apps (CSP ``frame-src 'none'``),
    and a statically parsed ``about:blank`` frame would give app code a
    realm the prelude has not locked down, so false positives are accepted.
    """
    return _FRAME_MARKUP_RE.search(document) is not None
