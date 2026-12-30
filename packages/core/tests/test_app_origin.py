"""Where Studio apps run: app origin, operating mode and site separation (S-08, E-20)."""

from __future__ import annotations

import pytest

from papaia_studio_core.app_origin import (
    AppOriginError,
    OriginMode,
    SiteRelation,
    derive_app_origin,
    is_app_origin,
    origin_mode,
    site_relation,
)


@pytest.mark.parametrize(
    ("public", "usercontent", "core_app_domain", "expected"),
    [
        ("https://studio.example.com", "https://example-apps.com", "", "https://example-apps.com"),
        ("https://studio.example.com", "", "", "https://apps.example.com"),
        ("https://studio.example.com/", "", "", "https://apps.example.com"),
        ("https://studio.example.com:443", "", "", "https://apps.example.com"),
        ("https://studio.example.com", "", "example-apps.com", "https://example-apps.com"),
        ("https://studio.example.com", "", "Example-Apps.com", "https://example-apps.com"),
        (
            "https://studio.example.com:8443",
            "",
            "example-apps.com",
            "https://example-apps.com:8443",
        ),
        (
            "https://studio.itest.papaia.localhost:8443",
            "",
            "",
            "https://itest.papaia-apps.localhost:8443",
        ),
        ("https://studio.papaia.localhost", "", "", "https://papaia-apps.localhost"),
        ("http://localhost:5173", "http://127.0.0.1:5174", "", "http://127.0.0.1:5174"),
    ],
)
def test_app_origin_follows_the_core(
    public: str, usercontent: str, core_app_domain: str, expected: str
) -> None:
    assert derive_app_origin(public, usercontent, core_app_domain) == expected


@pytest.mark.parametrize(
    ("public", "usercontent", "core_app_domain"),
    [
        # Never on the console and gateway origin, never the bare base domain.
        ("https://studio.example.com", "https://studio.example.com", ""),
        ("https://studio.example.com", "https://studio.example.com:443", ""),
        ("https://studio.example.com", "https://example.com", ""),
        # Nothing to derive from, or not a bare origin.
        ("", "", ""),
        ("https://example", "", ""),
        ("https://studio.example.com", "https://apps.example.com/a", ""),
        ("https://studio.example.com", "http://apps.example.com", ""),
        ("https://studio.example.com", "https://apps.example.com; script-src *", ""),
        # Another origin than the core's apps host.
        ("https://studio.example.com", "https://other-apps.com", "example-apps.com"),
        ("https://studio.example.com", "", "localhost"),
    ],
)
def test_app_origin_refused(public: str, usercontent: str, core_app_domain: str) -> None:
    with pytest.raises(AppOriginError):
        derive_app_origin(public, usercontent, core_app_domain)


@pytest.mark.parametrize(
    ("console", "app", "relation"),
    [
        # Local names (betrieb §1.7.2): `localhost` is not on the public suffix
        # list, so the default rule makes `papaia.localhost` and
        # `papaia-apps.localhost` two registrable domains (STU-25-A2-L).
        ("studio.itest.papaia.localhost", "itest.papaia-apps.localhost", SiteRelation.SEPARATE),
        ("studio.itest.papaia.localhost", "x.itest.papaia-apps.localhost", SiteRelation.SEPARATE),
        ("studio.itest.papaia.localhost", "apps.itest.papaia.localhost", SiteRelation.SAME),
        # Real domains differing below the top-level domain are separate sites
        # whatever the public suffix list says.
        ("studio.example.com", "example-apps.com", SiteRelation.SEPARATE),
        ("studio.example.com", "apps.example.org", SiteRelation.SEPARATE),
        # Sharing more than the top-level domain needs the public suffix list:
        # not proven either way.
        ("studio.example.com", "apps.example.com", SiteRelation.UNKNOWN),
        ("studio.example.co.uk", "example-apps.co.uk", SiteRelation.UNKNOWN),
        # Hosts and addresses.
        ("studio.example.com", "studio.example.com", SiteRelation.SAME),
        ("localhost", "127.0.0.1", SiteRelation.SEPARATE),
        ("127.0.0.1", "127.0.0.1", SiteRelation.SAME),
    ],
)
def test_site_relation(console: str, app: str, relation: SiteRelation) -> None:
    assert site_relation(console, app) is relation
    assert site_relation(app, console) is relation


@pytest.mark.parametrize(
    ("public", "app", "mode"),
    [
        ("https://studio.example.com", "https://example-apps.com", OriginMode.TWO_ORIGINS),
        (
            "https://studio.itest.papaia.localhost:8443",
            "https://itest.papaia-apps.localhost:8443",
            OriginMode.TWO_ORIGINS,
        ),
        ("https://studio.example.com", "https://apps.example.com", OriginMode.SINGLE_DOMAIN),
        (
            "https://studio.itest.papaia.localhost:8443",
            "https://apps.itest.papaia.localhost:8443",
            OriginMode.SINGLE_DOMAIN,
        ),
        # Below a top-level domain of one label two names are separate sites.
        (
            "https://papaia-studio.localhost",
            "https://papaia-studio-apps.localhost",
            OriginMode.TWO_ORIGINS,
        ),
        ("https://studio.x.localhost", "https://apps.x.localhost", OriginMode.SINGLE_DOMAIN),
        ("https://studio.localhost", "https://apps.studio.localhost", OriginMode.SINGLE_DOMAIN),
        ("https://studio.internal", "https://apps.internal", OriginMode.TWO_ORIGINS),
    ],
)
def test_origin_mode(public: str, app: str, mode: OriginMode) -> None:
    assert origin_mode(public, app) is mode


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("https://apps.example.com", True),
        ("https://APPS.example.com:443", True),
        # Per-app host names below the app host (`<app>.apps.<domain>`).
        ("https://crm.apps.example.com", True),
        ("https://studio.example.com", False),
        ("https://apps.example.com:8443", False),
        ("http://apps.example.com", False),
        ("https://evilapps.example.com", False),
        ("null", False),
        ("", False),
        ("https://apps.example.com/path", False),
    ],
)
def test_is_app_origin(origin: str, *, expected: bool) -> None:
    assert is_app_origin(origin, "https://apps.example.com") is expected
