"""Content-Security-Policy construction for app bundles (spec section 3).

The CSP is the main barrier between untrusted app code and the network: an app
that can open a connection can exfiltrate whatever the gateway handed it. The
specification makes the CSP a tenant-configurable template but pins
``connect-src 'none'``. A template that is free-form text could still re-open
the network through other directives (``img-src https:``, a missing
``default-src``, ``report-uri``), so templates are *parsed and validated*
instead of being copied:

- Only known fetch, navigation and Trusted Types directives are accepted.
  Reporting directives (``report-uri``, ``report-to``) are rejected because a
  report is itself an outbound request carrying page data; ``sandbox`` is
  rejected because the app-host appends its own.
- Source expressions are limited to keywords that never name a remote host:
  ``'self'``, ``'none'``, ``data:`` and ``blob:``; ``'unsafe-inline'`` only in
  style directives. Hosts, schemes, wildcards, nonces, hashes and
  ``'unsafe-eval'`` are configuration errors.
- Every directive that governs a way *out* of the document or into a fresh
  JavaScript realm is forced to ``'none'`` (:data:`FORCED_NONE`: network,
  form targets, nested frames, workers, plugins, the manifest and ``<base>``),
  and ``frame-ancestors`` is always the configured shell origin, whatever the
  template says. Forced overrides are reported so the operator sees them.
  Operators can tune only what an app may *load from its own bundle*
  (scripts, styles, images, fonts, media) and Trusted Types.

The resulting header value is computed once at start-up; requests only look it
up.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

__all__ = [
    "DEFAULT_TEMPLATE",
    "FORCED_NONE",
    "CspError",
    "CspPolicy",
    "build_policy",
    "parse_template",
    "svg_policy",
    "validate_origin",
]

#: The template from spec section 3 (as amended by ADR-0025) without
#: ``frame-ancestors``, which always comes from configuration.
#:
#: Trusted Types with no policy at all (``trusted-types 'none'``) turn every
#: HTML string sink (``innerHTML``, ``document.write``, ``srcdoc``, script URLs)
#: into an error in engines that support them: apps build their DOM with
#: ``createElement``/``textContent`` (as the templates do), and there is no
#: string path left to smuggle a frame or script into the document.
DEFAULT_TEMPLATE = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; "
    "connect-src 'none'; form-action 'none'; frame-src 'none'; child-src 'none'; "
    "worker-src 'none'; object-src 'none'; manifest-src 'none'; base-uri 'none'; "
    "require-trusted-types-for 'script'; trusted-types 'none'"
)

#: Directives that are always ``'none'``, whatever a template says.
FORCED_NONE = (
    "default-src",
    "connect-src",
    "form-action",
    "frame-src",
    "child-src",
    "worker-src",
    "object-src",
    "manifest-src",
    "base-uri",
)

_ALLOWED_DIRECTIVES = frozenset(
    {
        "default-src",
        "script-src",
        "script-src-elem",
        "script-src-attr",
        "style-src",
        "style-src-elem",
        "style-src-attr",
        "img-src",
        "font-src",
        "media-src",
        "object-src",
        "manifest-src",
        "frame-src",
        "child-src",
        "worker-src",
        "connect-src",
        "form-action",
        "frame-ancestors",
        "base-uri",
        "require-trusted-types-for",
        "trusted-types",
    }
)

_TRUSTED_TYPES_KEYWORDS = frozenset({"'none'", "'allow-duplicates'"})
_TRUSTED_TYPES_POLICY = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_STYLE_DIRECTIVES = frozenset({"style-src", "style-src-elem", "style-src-attr"})
_BASE_SOURCES = frozenset({"'self'", "'none'", "data:", "blob:"})
_DIRECTIVE_NAME = re.compile(r"^[a-z][a-z-]{0,40}$")
_MAX_TEMPLATE_LENGTH = 4096
_PRINTABLE_FIRST = 0x20
_PRINTABLE_LAST = 0x7E


class CspError(ValueError):
    """A CSP template or origin violates the app-host hardening rules."""


@dataclass(frozen=True, slots=True)
class CspPolicy:
    """A validated policy ready to be sent as a header value.

    ``overridden`` names directives whose template value was replaced by a
    forced value, so start-up can log what the operator's template tried.
    """

    header_value: str
    overridden: tuple[str, ...] = ()


def validate_origin(origin: str, *, allow_insecure_localhost: bool = True) -> str:
    """Return ``origin`` in canonical ``scheme://host[:port]`` form.

    ``frame-ancestors`` accepts host sources with paths and wildcards; the
    shell is exactly one origin, so anything beyond scheme, host and port is
    rejected. Plain ``http`` is accepted only for loopback hosts so that a
    development setup works without TLS; names below ``localhost`` are
    loopback by RFC 6761 (the local test names of betrieb §1.7.2).
    """
    if not origin or any(c.isspace() or c in ";,'\"" for c in origin):
        raise CspError("shell origin must be a single origin without separators")
    parts = urlsplit(origin)
    if parts.path not in {"", "/"} or parts.query or parts.fragment or parts.username:
        raise CspError("shell origin must not contain a path, query, fragment or credentials")
    host = parts.hostname
    if not host or "*" in host:
        raise CspError("shell origin needs an explicit host")
    loopback = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
    if parts.scheme != "https" and not (
        parts.scheme == "http" and loopback and allow_insecure_localhost
    ):
        raise CspError("shell origin must use https (http only for loopback development)")
    try:
        port = parts.port
    except ValueError as exc:
        raise CspError("shell origin has an invalid port") from exc
    rendered_host = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{rendered_host}" + (f":{port}" if port is not None else "")


def parse_template(template: str) -> dict[str, tuple[str, ...]]:
    """Parse and validate a CSP template into ``{directive: sources}``.

    Directive order is preserved (dicts keep insertion order) so the rendered
    header follows the operator's template.
    """
    if len(template) > _MAX_TEMPLATE_LENGTH:
        raise CspError("CSP template is too long")
    if any(not _PRINTABLE_FIRST <= ord(c) <= _PRINTABLE_LAST for c in template):
        raise CspError("CSP template must be printable ASCII on one line")
    directives: dict[str, tuple[str, ...]] = {}
    for raw in template.split(";"):
        tokens = raw.split()
        if not tokens:
            continue
        name, sources = tokens[0].lower(), tuple(tokens[1:])
        if not _DIRECTIVE_NAME.match(name) or name not in _ALLOWED_DIRECTIVES:
            raise CspError(f"CSP directive not allowed in templates: {name[:40]}")
        if name in directives:
            raise CspError(f"CSP directive given twice: {name}")
        if not sources:
            raise CspError(f"CSP directive without sources: {name}")
        if "'none'" in sources and len(sources) > 1:
            raise CspError(f"'none' must be the only source of {name}")
        if name != "frame-ancestors":
            for source in sources:
                _check_source(name, source)
        directives[name] = sources
    return directives


def _check_source(directive: str, source: str) -> None:
    if directive == "require-trusted-types-for":
        if source != "'script'":
            raise CspError(f"CSP source not allowed in {directive}: {source[:60]}")
        return
    if directive == "trusted-types":
        # Policy names only; the wildcard would re-allow every policy name.
        if source not in _TRUSTED_TYPES_KEYWORDS and not _TRUSTED_TYPES_POLICY.match(source):
            raise CspError(f"CSP source not allowed in {directive}: {source[:60]}")
        return
    allowed = _BASE_SOURCES | ({"'unsafe-inline'"} if directive in _STYLE_DIRECTIVES else set())
    if source not in allowed:
        # Hosts, schemes, wildcards, nonces, hashes and eval keywords would all
        # widen what app code can load or execute.
        raise CspError(f"CSP source not allowed in {directive}: {source[:60]}")


def build_policy(template: str, shell_origin: str) -> CspPolicy:
    """Build the bundle CSP from ``template`` with the forced directives applied."""
    origin = validate_origin(shell_origin)
    directives = parse_template(template)
    overridden: list[str] = []
    for name in FORCED_NONE:
        if name in directives and directives[name] != ("'none'",):
            overridden.append(name)
        directives[name] = ("'none'",)
    if "frame-ancestors" in directives and directives["frame-ancestors"] != (origin,):
        overridden.append("frame-ancestors")
    directives["frame-ancestors"] = (origin,)
    # Trusted Types are always required, like frame-ancestors (security review
    # 2026-12-30, L4): a template may name policies, but never leave the HTML
    # string sinks open. 'script' is the only value the parser accepts.
    directives["require-trusted-types-for"] = ("'script'",)
    # default-src first: it is the fallback for everything not listed.
    ordered = {"default-src": directives.pop("default-src"), **directives}
    value = "; ".join(f"{name} {' '.join(sources)}" for name, sources in ordered.items())
    return CspPolicy(value, tuple(overridden))


def svg_policy(shell_origin: str) -> str:
    """CSP for SVG files: no scripts, no external loads, sandboxed.

    An SVG opened as a document executes embedded scripts in the app-host
    origin. Bundles use SVG as images, so the document form is locked down
    completely; inline styles and data images keep icons rendering.
    """
    origin = validate_origin(shell_origin)
    return (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
        f"frame-ancestors {origin}; sandbox"
    )
