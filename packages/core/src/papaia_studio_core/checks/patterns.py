"""Forbidden patterns, external URLs and embedded blobs (spec section 12).

The browser sandbox (opaque origin, strict CSP with ``connect-src 'none'``)
is the actual enforcement. These checks exist to give authors early, precise
feedback and to make reviewers aware of code that *tries* to escape: an app
that calls ``eval`` or registers a service worker is either broken under the
platform CSP or attempting something it should not.

Severity policy:

* ``block``: code execution from strings (``eval``, ``Function`` constructor,
  string timers, dynamic ``import()``), ``document.domain``, service workers,
  every network API and every API the platform prelude disables
  (:data:`papaia_studio_core.checks.runtime.BLOCKED_GLOBALS`: fetch, XHR,
  WebSocket, EventSource, beacons, WebRTC, WebTransport, workers,
  ``window.open``), nested frames and other ways to obtain a fresh realm,
  computed access to global objects and identifier escapes (the usual ways
  to hide one of the above from this scan), external resources and form
  targets, password inputs and login forms, ``javascript:`` URLs, large
  base64 blobs;
* ``warn``: things the CSP silently breaks (browser storage, inline scripts
  and handlers), external navigation links, link targets and downloads,
  ``print()``, character-code decoding, medium blobs, WebAssembly, ``<base>``
  tags, and HTML written from strings (``innerHTML``, ``outerHTML``,
  ``insertAdjacentHTML``, ``document.write``, ``createContextualFragment``,
  ``srcdoc``): Trusted Types make these fail at run time (``js.inner_html``,
  release 0.2), and :mod:`papaia_studio_core.checks.fixes` rewrites the simple
  case of plain text to ``textContent``.

The runtime prelude enforces the same list in the browser, so an evasion this
scan misses still fails at runtime and is reported as a security event
(docs/security/data-exfiltration.md).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit

from papaia_studio_core.checks.findings import CheckCode, Finding, Severity
from papaia_studio_core.checks.jslex import JsSource, lex
from papaia_studio_core.checks.runtime import BLOCKED_GLOBALS, FRAME_TAGS

__all__ = [
    "BlobLimits",
    "scan_css",
    "scan_html",
    "scan_javascript",
    "scan_text_blobs",
]

#: Namespace URIs and similar identifiers that look like URLs but are never fetched.
_NAMESPACE_PREFIXES = (
    "http://www.w3.org/",
    "https://www.w3.org/",
    "http://purl.org/dc/",
    "http://ns.adobe.com/",
    "http://creativecommons.org/ns",
    "https://creativecommons.org/ns",
)

_URL_RE = re.compile(r"(?i)\b(?:https?|wss?|ftp)://[^\s\"'<>`)\]\\]+")
_PROTOCOL_RELATIVE_RE = re.compile(r"^//[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:[:/]|$)")


@dataclass(frozen=True, slots=True)
class BlobLimits:
    """Base64 run lengths (characters) that trigger a warning or a block."""

    warn_chars: int = 4096
    block_chars: int = 32768


def _host(url: str) -> str:
    try:
        return urlsplit(url if not url.startswith("//") else "https:" + url).hostname or "?"
    except ValueError:
        return "?"


def is_external_url(value: str, allowed_prefixes: Iterable[str] = ()) -> bool:
    """True for absolute or protocol-relative URLs outside the bundle."""
    candidate = value.strip()
    lowered = candidate.lower()
    if any(lowered.startswith(p) for p in _NAMESPACE_PREFIXES):
        return False
    if any(candidate.startswith(p) for p in allowed_prefixes):
        return False
    if _PROTOCOL_RELATIVE_RE.match(candidate):
        return True
    return bool(re.match(r"(?i)^(?:https?|wss?|ftp):", candidate))


# ---------------------------------------------------------------------------
# JavaScript
# ---------------------------------------------------------------------------

_IDENT_BOUNDARY = r"(?<![\w$])"
#: Sinks that parse HTML from a string. Assignments (not comparisons) to
#: ``innerHTML``/``outerHTML``/``srcdoc`` and the parsing calls.
INNER_HTML_SINKS = re.compile(
    r"\.\s*(?:innerHTML|outerHTML)\s*(?:\+?=)(?!=)"
    r"|\.\s*srcdoc\s*=(?!=)"
    r"|\.\s*insertAdjacentHTML\s*\("
    r"|\.\s*createContextualFragment\s*\("
    r"|document\s*\.\s*(?:write|writeln)\s*\("
)
#: Prelude-blocked globals that are distinctive enough to flag by name in a
#: string key ("open" and "print" are too common as plain words).
_BLOCKED_NAMES = tuple(
    re.escape(name) for name in (*BLOCKED_GLOBALS, "sendBeacon") if name not in {"open", "print"}
)
_STR = r"""(['"`])\s*"""

_CODE_RULES: tuple[tuple[re.Pattern[str], CheckCode, Severity], ...] = (
    (re.compile(_IDENT_BOUNDARY + r"eval(?![\w$])"), CheckCode.JS_EVAL, Severity.BLOCK),
    (
        re.compile(
            _IDENT_BOUNDARY + r"(?:new\s+)?(?:Async|Generator|AsyncGenerator)?Function\s*\("
        ),
        CheckCode.JS_FUNCTION_CONSTRUCTOR,
        Severity.BLOCK,
    ),
    (re.compile(r"(?<![\w$.])import\s*\("), CheckCode.JS_DYNAMIC_IMPORT, Severity.BLOCK),
    (re.compile(r"document\s*\.\s*domain(?![\w$])"), CheckCode.JS_DOCUMENT_DOMAIN, Severity.BLOCK),
    (
        re.compile(_IDENT_BOUNDARY + r"serviceWorker(?![\w$])"),
        CheckCode.JS_SERVICE_WORKER,
        Severity.BLOCK,
    ),
    (
        re.compile(
            r"(?<![\w$.])fetch\s*\("
            r"|(?<![\w$.])(?:window|self|globalThis)\s*\.\s*fetch(?![\w$])"
            r"|" + _IDENT_BOUNDARY + r"(?:XMLHttpRequest|WebSocket(?:Stream)?|EventSource|"
            r"WebTransport|(?:webkit|moz)?RTCPeerConnection|RTCDataChannel|RTCIceCandidate|"
            r"PresentationRequest|BroadcastChannel)(?![\w$])"
            r"|\.\s*sendBeacon(?![\w$])"
        ),
        CheckCode.JS_NETWORK_API,
        Severity.BLOCK,
    ),
    (
        re.compile(
            _IDENT_BOUNDARY + r"(?:localStorage|sessionStorage|indexedDB)(?![\w$])"
            r"|document\s*\.\s*cookie(?![\w$])"
        ),
        CheckCode.JS_BROWSER_STORAGE,
        Severity.WARN,
    ),
    (re.compile(_IDENT_BOUNDARY + r"WebAssembly(?![\w$])"), CheckCode.JS_WASM, Severity.WARN),
    # Popups carry data to external pages (ADR-0010): the sandbox has no
    # allow-popups and the prelude disables window.open; links go through
    # studio.ui.openLink().
    (
        re.compile(
            r"(?<![\w$.])(?:window|self|globalThis|top|parent)\s*\.\s*open\s*\("
            r"|(?<![\w$.])open\s*\(\s*['\"`]"
        ),
        CheckCode.JS_WINDOW_OPEN,
        Severity.BLOCK,
    ),
    # Navigating the frame carries data in a URL (ADR-0025). The shell's
    # frame-src and the app-host stop it at runtime; authors learn here.
    # Fragment changes (hash routing) stay allowed; declarations of a
    # variable called `location` are not navigation.
    (
        re.compile(
            r"(?<![\w$.])(?<!const )(?<!let )(?<!var )"
            r"(?:(?:window|self|globalThis|document|top|parent)\s*\.\s*)?location\s*"
            r"(?:\.\s*(?:href|search|pathname|host|hostname|port|protocol)\s*)?=(?!=)"
            r"|(?<![\w$])location\s*\.\s*(?:assign|replace)\s*\("
            r"|(?<![\w$.])(?:top|parent)\s*\.\s*location(?![\w$])"
            r"|\.\s*httpEquiv(?![\w$])"
        ),
        CheckCode.JS_NAVIGATION,
        Severity.BLOCK,
    ),
    # A fresh realm (nested frame, worker) has unpatched constructors that
    # CSP does not cover (WebRTC); document.write and declarative shadow
    # roots bypass the prelude's insertion checks.
    (
        re.compile(
            r"\.\s*content(?:Window|Document)(?![\w$])"
            r"|\.\s*getSVGDocument\s*\("
            r"|(?<![\w$.])(?:window\s*\.\s*)?frames\s*(?:\[|\.\s*length)"
            r"|(?<![\w$.])(?:window|self|globalThis|top|parent)\s*\[\s*\d"
            r"|(?<![\w$.])new\s+(?:Shared)?Worker\s*\("
            r"|document\s*\.\s*(?:write|writeln|open)\s*\("
            r"|(?:setHTMLUnsafe|parseHTMLUnsafe)(?![\w$])"
        ),
        CheckCode.JS_REALM_ACCESS,
        Severity.BLOCK,
    ),
    # Computed access to the global objects (`window[name]`) hides which API
    # is used; literal keys are allowed (bundler runtimes use them).
    (
        re.compile(
            r"(?<![\w$.])(?:window|self|globalThis|top|parent|frames|navigator|document)"
            r"\s*\[\s*(?![\s'\"`\d])"
            r"|Reflect\s*\.\s*(?:get|apply|construct|getOwnPropertyDescriptor)\s*\(\s*"
            r"(?:window|self|globalThis|navigator|document)(?![\w$])"
            r"|Object\s*\.\s*(?:getOwnPropertyDescriptors?|getPrototypeOf)\s*\(\s*"
            r"(?:window|self|globalThis|navigator)(?![\w$])"
            r"|\\u(?:[0-9A-Fa-f]{4}|\{)"
        ),
        CheckCode.JS_DYNAMIC_GLOBAL,
        Severity.BLOCK,
    ),
    (
        re.compile(r"String\s*\.\s*fromCharCode|(?<![\w$.])atob\s*\("),
        CheckCode.JS_OBFUSCATION,
        Severity.WARN,
    ),
    (
        re.compile(r"(?<![\w$.])(?:window\s*\.\s*|self\s*\.\s*)?print\s*\(\s*\)"),
        CheckCode.JS_PRINT,
        Severity.WARN,
    ),
    # HTML from strings: blocked by Trusted Types in the app frame (M5).
    (INNER_HTML_SINKS, CheckCode.JS_INNER_HTML, Severity.WARN),
)

_MIXED_RULES: tuple[tuple[re.Pattern[str], CheckCode, Severity], ...] = (
    # Property access by string literal: window["eval"], x["Function"], obj["constructor"]("...")
    (
        re.compile(r"\[\s*" + _STR + r"eval\s*\1\s*\]"),
        CheckCode.JS_EVAL,
        Severity.BLOCK,
    ),
    (
        re.compile(r"\[\s*" + _STR + r"(?:Function|constructor)\s*\1\s*\]"),
        CheckCode.JS_FUNCTION_CONSTRUCTOR,
        Severity.BLOCK,
    ),
    # [].map.constructor("code")() and friends
    (
        re.compile(r"\.\s*constructor\s*\(\s*['\"`]"),
        CheckCode.JS_FUNCTION_CONSTRUCTOR,
        Severity.BLOCK,
    ),
    (
        re.compile(_IDENT_BOUNDARY + r"(?:setTimeout|setInterval|setImmediate)\s*\(\s*['\"`]"),
        CheckCode.JS_STRING_TIMER,
        Severity.BLOCK,
    ),
    (
        re.compile(r"document\s*\[\s*" + _STR + r"domain\s*\1\s*\]"),
        CheckCode.JS_DOCUMENT_DOMAIN,
        Severity.BLOCK,
    ),
    (
        re.compile(r"\[\s*" + _STR + r"serviceWorker\s*\1\s*\]"),
        CheckCode.JS_SERVICE_WORKER,
        Severity.BLOCK,
    ),
    # Blocked APIs named by string: window["fetch"], self[`RTCPeerConnection`]
    (
        re.compile(r"\[\s*" + _STR + "(?:" + "|".join(_BLOCKED_NAMES) + r")\s*\1\s*\]"),
        CheckCode.JS_NETWORK_API,
        Severity.BLOCK,
    ),
    # Global objects indexed with a concatenated string: window["fe" + "tch"]
    (
        re.compile(
            r"(?<![\w$.])(?:window|self|globalThis|top|parent|navigator|document)\s*\[\s*"
            + _STR
            + r"[^'\"`]*\1\s*\+"
        ),
        CheckCode.JS_DYNAMIC_GLOBAL,
        Severity.BLOCK,
    ),
    (
        re.compile(
            r"createElement(?:NS)?\s*\([^)]*?" + _STR + "(?:" + "|".join(FRAME_TAGS) + r")\s*\1"
        ),
        CheckCode.JS_REALM_ACCESS,
        Severity.BLOCK,
    ),
)


def _urls_in_strings(
    source: JsSource, path: str, line_offset: int, allowed: Iterable[str]
) -> list[Finding]:
    findings: list[Finding] = []
    allowed = tuple(allowed)
    for offset, value in source.strings:
        stripped = value.strip()
        hits = [m.group(0) for m in _URL_RE.finditer(value)]
        if _PROTOCOL_RELATIVE_RE.match(stripped):
            hits.append(stripped)
        for url in hits:
            if is_external_url(url, allowed):
                findings.append(
                    Finding(
                        Severity.BLOCK,
                        CheckCode.URL_EXTERNAL,
                        path,
                        source.line_of(offset) + line_offset,
                        _host(url),
                    )
                )
    return findings


def scan_javascript(
    text: str, path: str, *, line_offset: int = 0, allowed_url_prefixes: Iterable[str] = ()
) -> list[Finding]:
    """Scan JavaScript source for forbidden patterns and external URLs."""
    source = lex(text)
    findings: list[Finding] = []
    for pattern, code, severity in _CODE_RULES:
        for match in pattern.finditer(source.code):
            findings.append(
                Finding(severity, code, path, source.line_of(match.start()) + line_offset)
            )
    for pattern, code, severity in _MIXED_RULES:
        for match in pattern.finditer(source.code_and_strings):
            findings.append(
                Finding(severity, code, path, source.line_of(match.start()) + line_offset)
            )
    findings.extend(_urls_in_strings(source, path, line_offset, allowed_url_prefixes))
    return findings


# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------

_CSS_URL_RE = re.compile(r"""(?i)url\(\s*(['"]?)\s*([^'")\s]+)\s*\1\s*\)""")
_CSS_IMPORT_RE = re.compile(r"""(?i)@import\s+(['"])\s*([^'"]+)\1""")
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


def scan_css(
    text: str, path: str, *, line_offset: int = 0, allowed_url_prefixes: Iterable[str] = ()
) -> list[Finding]:
    """External ``url()`` and ``@import`` references in CSS."""
    cleaned = _CSS_COMMENT_RE.sub(lambda m: _keep_newlines(m.group(0)), text)
    findings: list[Finding] = []
    for regex in (_CSS_URL_RE, _CSS_IMPORT_RE):
        for match in regex.finditer(cleaned):
            target = match.group(2)
            if is_external_url(target, allowed_url_prefixes):
                line = cleaned.count("\n", 0, match.start()) + 1 + line_offset
                findings.append(
                    Finding(Severity.BLOCK, CheckCode.URL_EXTERNAL, path, line, _host(target))
                )
    return findings


def _keep_newlines(text: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in text)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

_RESOURCE_ATTRS = frozenset(
    {
        "src",
        "srcset",
        "action",
        "formaction",
        "data",
        "poster",
        "background",
        "manifest",
        "xlink:href",
        "ping",
        "codebase",
        "cite",
        "longdesc",
        "archive",
        "icon",
    }
)
_LOGIN_FIELD_RE = re.compile(
    r"(?i)^(?:user(?:name)?|login|j_username|e-?mail|account|benutzer(?:name)?)$"
)
_LOGIN_ACTION_RE = re.compile(r"(?i)(?:login|signin|sign-in|oauth|authorize|saml|openid|sso|auth)")
_META_REFRESH_URL_RE = re.compile(r"""(?i)url\s*=\s*['"]?([^'";\s]+)""")
_SECRET_AUTOCOMPLETE = frozenset({"current-password", "new-password", "one-time-code"})


class _HtmlScanner(HTMLParser):
    """Collects HTML findings; inline scripts and styles are scanned too."""

    def __init__(self, path: str, allowed: tuple[str, ...]) -> None:
        super().__init__(convert_charrefs=True)
        self.path = path
        self.allowed = allowed
        self.findings: list[Finding] = []
        self._in_script = False
        self._in_style = False
        self._form_stack: list[dict[str, bool | int]] = []

    def _add(self, severity: Severity, code: CheckCode, detail: str | None = None) -> None:
        self.findings.append(Finding(severity, code, self.path, self.getpos()[0], detail))

    def _check_url_attr(self, tag: str, name: str, value: str) -> None:
        if value.strip().lower().startswith(("javascript:", "vbscript:")):
            self._add(Severity.BLOCK, CheckCode.HTML_JAVASCRIPT_URL)
            return
        values = (
            [part.strip().split(" ")[0] for part in value.split(",")]
            if name == "srcset"
            else [value]
        )
        for item in values:
            if not is_external_url(item, self.allowed):
                continue
            if tag == "a" and name == "href" or tag == "area" and name == "href":
                self._add(Severity.WARN, CheckCode.URL_EXTERNAL_LINK, _host(item))
            elif tag == "form" and name == "action" or name == "formaction":
                self._add(Severity.BLOCK, CheckCode.HTML_FORM_EXTERNAL_ACTION, _host(item))
            else:
                self._add(Severity.BLOCK, CheckCode.URL_EXTERNAL, _host(item))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:  # noqa: PLR0912 - one dispatch per tag
        values = {name.lower(): (value or "") for name, value in attrs}
        for name, value in values.items():
            if name.startswith("on"):
                self._add(Severity.WARN, CheckCode.HTML_INLINE_HANDLER)
                self.findings.extend(
                    f
                    for f in scan_javascript(value, self.path, line_offset=self.getpos()[0] - 1)
                    if f.code is not CheckCode.URL_EXTERNAL
                )
            elif name in _RESOURCE_ATTRS or name == "href":
                self._check_url_attr(tag, name, value)
            elif name == "style":
                self.findings.extend(
                    scan_css(
                        value,
                        self.path,
                        line_offset=self.getpos()[0] - 1,
                        allowed_url_prefixes=self.allowed,
                    )
                )
        if tag == "script":
            self._in_script = "src" not in values
            if self._in_script:
                self._add(Severity.WARN, CheckCode.HTML_INLINE_SCRIPT)
        elif tag == "style":
            self._in_style = True
        elif tag == "form":
            self._form_stack.append({"user": False, "password": False, "line": self.getpos()[0]})
            if _LOGIN_ACTION_RE.search(values.get("action", "")):
                self._add(Severity.BLOCK, CheckCode.HTML_LOGIN_FORM)
        elif tag == "input":
            self._input(values)
        elif tag == "meta" and values.get("http-equiv", "").lower() == "refresh":
            content = values.get("content", "")
            target = _META_REFRESH_URL_RE.search(content)
            url = target.group(1) if target else ""
            severity = (
                Severity.BLOCK if url and is_external_url(url, self.allowed) else Severity.WARN
            )
            self._add(severity, CheckCode.HTML_META_REFRESH, _host(url) if url else None)
        elif tag == "base":
            self._add(Severity.WARN, CheckCode.HTML_BASE_TAG)
        elif tag in FRAME_TAGS:
            self._add(Severity.BLOCK, CheckCode.HTML_EMBEDDED_FRAME)
        if tag in {"a", "area", "form", "base"} and (
            values.get("target", "").strip().lower() not in {"", "_self"} or "download" in values
        ):
            self._add(Severity.WARN, CheckCode.HTML_LINK_TARGET)

    def _input(self, values: dict[str, str]) -> None:
        kind = values.get("type", "text").lower()
        autocomplete = values.get("autocomplete", "").lower().split()
        if kind == "password":
            self._add(Severity.BLOCK, CheckCode.HTML_PASSWORD_INPUT)
            if self._form_stack:
                self._form_stack[-1]["password"] = True
        if _SECRET_AUTOCOMPLETE.intersection(autocomplete):
            self._add(Severity.BLOCK, CheckCode.HTML_LOGIN_FORM)
        if self._form_stack and (
            "username" in autocomplete
            or _LOGIN_FIELD_RE.match(values.get("name", ""))
            or _LOGIN_FIELD_RE.match(values.get("id", ""))
        ):
            self._form_stack[-1]["user"] = True

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag in {"script", "style"}:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False
        elif tag == "style":
            self._in_style = False
        elif tag == "form" and self._form_stack:
            form = self._form_stack.pop()
            if form["user"] and form["password"]:
                self.findings.append(
                    Finding(Severity.BLOCK, CheckCode.HTML_LOGIN_FORM, self.path, int(form["line"]))
                )

    def handle_data(self, data: str) -> None:
        offset = self.getpos()[0] - 1
        if self._in_script:
            self.findings.extend(
                scan_javascript(
                    data, self.path, line_offset=offset, allowed_url_prefixes=self.allowed
                )
            )
        elif self._in_style:
            self.findings.extend(
                scan_css(data, self.path, line_offset=offset, allowed_url_prefixes=self.allowed)
            )


def scan_html(text: str, path: str, *, allowed_url_prefixes: Iterable[str] = ()) -> list[Finding]:
    """Scan an HTML (or SVG) document."""
    scanner = _HtmlScanner(path, tuple(allowed_url_prefixes))
    scanner.feed(text)
    scanner.close()
    return scanner.findings


# ---------------------------------------------------------------------------
# Base64 blobs
# ---------------------------------------------------------------------------

_BASE64_RUN_RE = re.compile(r"[A-Za-z0-9+/]{256,}={0,2}")


def scan_text_blobs(text: str, path: str, limits: BlobLimits) -> list[Finding]:
    """Long base64 runs (inline payloads, packed code, embedded binaries)."""
    findings: list[Finding] = []
    for match in _BASE64_RUN_RE.finditer(text):
        run = match.group(0)
        # Hex digests and plain words are not base64 payloads.
        if not (re.search(r"[A-Z]", run) and re.search(r"[a-z]", run) and re.search(r"\d", run)):
            continue
        line = text.count("\n", 0, match.start()) + 1
        if len(run) >= limits.block_chars:
            findings.append(
                Finding(Severity.BLOCK, CheckCode.BLOB_BASE64_LARGE, path, line, str(len(run)))
            )
        elif len(run) >= limits.warn_chars:
            findings.append(
                Finding(Severity.WARN, CheckCode.BLOB_BASE64, path, line, str(len(run)))
            )
    return findings
