"""CSP template validation: connect-src and frame-ancestors cannot be loosened."""

from __future__ import annotations

import pytest

from papaia_studio_app_host.csp import (
    DEFAULT_TEMPLATE,
    FORCED_NONE,
    CspError,
    build_policy,
    parse_template,
    svg_policy,
    validate_origin,
)

SHELL = "https://tools.example.com"


def test_default_template_matches_spec() -> None:
    policy = build_policy(DEFAULT_TEMPLATE, SHELL)
    assert policy.overridden == ()
    assert policy.header_value == (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; "
        "connect-src 'none'; form-action 'none'; frame-src 'none'; child-src 'none'; "
        "worker-src 'none'; object-src 'none'; manifest-src 'none'; base-uri 'none'; "
        "require-trusted-types-for 'script'; trusted-types 'none'; "
        f"frame-ancestors {SHELL}"
    )


@pytest.mark.parametrize("directive", list(FORCED_NONE))
@pytest.mark.parametrize("value", ["'self'", "data:", "blob:"])
def test_every_egress_and_realm_directive_is_forced_to_none(directive: str, value: str) -> None:
    policy = build_policy(f"script-src 'self'; {directive} {value}", SHELL)
    assert f"{directive} 'none'" in policy.header_value
    assert directive in policy.overridden


def test_trusted_types_templates() -> None:
    policy = build_policy(
        "script-src 'self'; require-trusted-types-for 'script'; "
        "trusted-types app-policy 'allow-duplicates'",
        SHELL,
    )
    assert "trusted-types app-policy 'allow-duplicates'" in policy.header_value
    for bad in (
        "trusted-types *",
        "trusted-types 'allow-duplicates' https://x",
        "require-trusted-types-for 'style'",
    ):
        with pytest.raises(CspError):
            build_policy(bad, SHELL)


@pytest.mark.parametrize("value", ["'self'", "'none' ", "data:", "blob:"])
def test_connect_src_is_forced_to_none(value: str) -> None:
    policy = build_policy(f"default-src 'none'; connect-src {value}", SHELL)
    assert "connect-src 'none'" in policy.header_value
    if value.strip() != "'none'":
        assert "connect-src" in policy.overridden


def test_missing_connect_and_default_src_are_added() -> None:
    policy = build_policy("script-src 'self'", SHELL)
    assert policy.header_value.startswith("default-src 'none';")
    assert "connect-src 'none'" in policy.header_value


@pytest.mark.parametrize(
    "template",
    [
        "script-src 'self'",
        "script-src 'self'; trusted-types app-policy",
        "script-src 'self'; require-trusted-types-for 'script'",
    ],
)
def test_trusted_types_are_always_required(template: str) -> None:
    """A tenant template cannot leave out Trusted Types (security review 2026-12-30, L4)."""
    policy = build_policy(template, SHELL)
    assert policy.header_value.count("require-trusted-types-for 'script'") == 1
    if "trusted-types app-policy" in template:
        assert "trusted-types app-policy" in policy.header_value


def test_frame_ancestors_always_from_configuration() -> None:
    policy = build_policy(f"{DEFAULT_TEMPLATE}; frame-ancestors https://evil.example", SHELL)
    assert f"frame-ancestors {SHELL}" in policy.header_value
    assert "evil" not in policy.header_value
    assert "frame-ancestors" in policy.overridden


@pytest.mark.parametrize(
    "template",
    [
        "connect-src https://evil.example",
        "connect-src *",
        "img-src https:",
        "img-src *.example.com",
        "img-src https://cdn.example.com",
        "script-src 'self' 'unsafe-eval'",
        "script-src 'self' 'unsafe-inline'",
        "script-src 'nonce-abc'",
        "script-src 'sha256-abc'",
        "script-src 'strict-dynamic'",
        "default-src 'self' 'none'",
        "report-uri https://evil.example/r",
        "report-to evil",
        "sandbox allow-scripts",
        "unknown-src 'self'",
        "img-src",
        "img-src 'self'; img-src data:",
        "img-src 'self'\nconnect-src *",
        "img-src 'self' é",
        "x" * 5000,
        "Img-Src ws://x",
    ],
)
def test_loosening_templates_are_rejected(template: str) -> None:
    with pytest.raises(CspError):
        build_policy(template, SHELL)


def test_unsafe_inline_only_for_styles() -> None:
    parsed = parse_template("style-src 'self' 'unsafe-inline'; style-src-attr 'unsafe-inline'")
    assert parsed["style-src"] == ("'self'", "'unsafe-inline'")


def test_directive_names_are_case_insensitive() -> None:
    parsed = parse_template("IMG-SRC 'self'")
    assert parsed == {"img-src": ("'self'",)}


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("https://tools.example.com", "https://tools.example.com"),
        ("https://tools.example.com/", "https://tools.example.com"),
        ("https://TOOLS.example.com:8443", "https://tools.example.com:8443"),
        ("http://localhost:5173", "http://localhost:5173"),
        ("http://127.0.0.1:8080", "http://127.0.0.1:8080"),
        ("http://[::1]:8080", "http://[::1]:8080"),
        # RFC 6761 reserves every name below `localhost` for loopback; the
        # local test names of both operating modes (betrieb §1.7.2).
        ("http://studio.itest.papaia.localhost:4730", "http://studio.itest.papaia.localhost:4730"),
    ],
)
def test_valid_origins(origin: str, expected: str) -> None:
    assert validate_origin(origin) == expected


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "http://tools.example.com",
        "http://localhost.example.com",
        "http://studio.localhost.example.com",
        "https://*.example.com",
        "https://tools.example.com/path",
        "https://tools.example.com?q",
        "https://user@tools.example.com",
        "https://a.example https://b.example",
        "https://tools.example.com;script-src *",
        "https://tools.example.com:99999",
        "ftp://tools.example.com",
        "https://",
        "'self'",
    ],
)
def test_invalid_origins(origin: str) -> None:
    with pytest.raises(CspError):
        validate_origin(origin)


def test_insecure_localhost_can_be_disallowed() -> None:
    with pytest.raises(CspError):
        validate_origin("http://localhost:5173", allow_insecure_localhost=False)


def test_svg_policy_blocks_scripts() -> None:
    value = svg_policy(SHELL)
    assert value.startswith("default-src 'none'")
    assert value.endswith("sandbox")
    assert "script-src" not in value
