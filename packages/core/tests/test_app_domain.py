"""``doctor studio_app_domain``: operating mode and platform cookies (S-08 Nr. 7, STU-25-A7/A8).

With a second domain the check is ``ok``. Without one (apps below the base
domain, E-20) it is ``warn`` with the fixed wording of the console notice.
It is ``fail`` as soon as a platform cookie carries a ``Domain`` attribute
that covers an app host, in either mode.
"""

from __future__ import annotations

import pytest

from papaia_studio_core.app_domain import (
    CHECK_NAME,
    HANDBOOK_URL,
    NOTICE,
    CheckStatus,
    ObservedCookie,
    check_app_domain,
    cookie_covering_app_hosts,
)

STUDIO = "https://studio.example.com"
SINGLE = "https://apps.example.com"
TWO = "https://example-apps.com"


def test_the_notice_carries_the_fixed_wording_of_s08_no_7() -> None:
    assert NOTICE.title == "Studio-Apps laufen unter Ihrer Hauptdomain"
    assert NOTICE.risk == (
        "Apps teilen sich die Website mit papaia. Sandbox und Sicherheitsrichtlinie schützen "
        "weiter, doch Apps sind von Anmeldung und Verwaltung schwächer getrennt als mit einer "
        "eigenen Domain."
    )
    assert NOTICE.remedy == (
        "Richten Sie eine zweite Domain nur für Studio-Apps ein (z. B. <name>-apps.<tld>) und "
        "tragen Sie sie in der Installation als Domain für Studio-Apps ein."
    )
    assert HANDBOOK_URL.startswith("https://")
    assert HANDBOOK_URL.endswith("docs/operations/app-domain.md")


def test_ok_with_a_second_domain() -> None:
    result = check_app_domain(STUDIO, TWO, [])
    assert result.name == CHECK_NAME == "studio_app_domain"
    assert result.status is CheckStatus.OK
    assert "example-apps.com" in result.message
    assert result.hint is None


def test_warn_with_the_notice_text_without_a_second_domain() -> None:
    result = check_app_domain(STUDIO, SINGLE, [])
    assert result.status is CheckStatus.WARN
    # The same text as the console notice: title and risk, remedy and handbook.
    assert result.message == f"{NOTICE.title}. {NOTICE.risk}"
    assert result.hint == f"{NOTICE.remedy} Handbuch: {HANDBOOK_URL}"


def test_the_local_single_domain_is_single_domain_too() -> None:
    result = check_app_domain(
        "https://studio.itest.papaia.localhost:8443", "https://apps.itest.papaia.localhost:8443", []
    )
    assert result.status is CheckStatus.WARN


@pytest.mark.parametrize(
    "header",
    [
        "KC_RESTART=abc; Path=/; Domain=example.com; Secure; HttpOnly",
        "KC_RESTART=abc; Path=/; domain=.Example.COM; Secure",
        "_oauth2_proxy=abc; Domain=apps.example.com",
        # Only one app host, still an app host (`<app>.apps.<domain>`, S-08 Nr. 1).
        "session=abc; Domain=crm.apps.example.com",
        # The last Domain attribute counts (RFC 6265 section 5.3).
        "session=abc; Domain=studio.example.com; Domain=example.com",
    ],
)
def test_a_platform_cookie_whose_domain_covers_app_hosts_fails(header: str) -> None:
    observed = [ObservedCookie(host="auth.example.com", header=header)]
    result = check_app_domain(STUDIO, SINGLE, observed)
    assert result.status is CheckStatus.FAIL
    assert "auth.example.com" in result.message
    # The value never appears in the result.
    assert "abc" not in result.message
    assert result.hint is not None
    assert "Domain" in result.hint


@pytest.mark.parametrize(
    "header",
    [
        "__Host-ty_session=abc; Path=/; Secure; HttpOnly; SameSite=Lax",
        "AUTH_SESSION_ID=abc; Path=/realms/papaia/; Secure; HttpOnly",
        "session=abc; Domain=studio.example.com",
        "session=abc; Domain=",
        "session=abc; Domain=other-example.com",
        # Not a cookie at all.
        "garbage",
    ],
)
def test_host_bound_cookies_pass(header: str) -> None:
    observed = [ObservedCookie(host="studio.example.com", header=header)]
    assert check_app_domain(STUDIO, SINGLE, observed).status is CheckStatus.WARN
    assert check_app_domain(STUDIO, TWO, observed).status is CheckStatus.OK


def test_a_covering_cookie_fails_with_a_second_domain_too() -> None:
    observed = [ObservedCookie(host="auth.example.com", header="a=b; Domain=example-apps.com")]
    assert check_app_domain(STUDIO, TWO, observed).status is CheckStatus.FAIL


def test_cookie_covering_app_hosts_names_the_cookie() -> None:
    assert cookie_covering_app_hosts("KC_RESTART=x; Domain=example.com", "apps.example.com") == (
        "KC_RESTART",
        "example.com",
    )
    assert cookie_covering_app_hosts("KC_RESTART=x", "apps.example.com") is None


def test_unreachable_hosts_are_named_and_never_turn_the_result_green() -> None:
    result = check_app_domain(STUDIO, SINGLE, [], unreachable=["auth.example.com"])
    assert result.status is CheckStatus.WARN
    assert "auth.example.com" in result.message


def test_a_bad_app_origin_fails() -> None:
    result = check_app_domain(STUDIO, None, [], problem="the app origin must differ")
    assert result.status is CheckStatus.FAIL
    assert "the app origin must differ" in result.message


def test_to_dict() -> None:
    assert check_app_domain(STUDIO, TWO, []).to_dict()["status"] == "ok"
