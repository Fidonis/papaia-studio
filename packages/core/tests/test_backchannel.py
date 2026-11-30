"""Public origin -> internal origin for server-to-server calls without egress (STU-13)."""

from __future__ import annotations

import pytest

from papaia_studio_core.backchannel import Backchannel, BackchannelError, parse_origin

ISSUER = "https://id.example.com/realms/papaia"


def test_a_url_on_the_public_origin_goes_to_the_internal_origin() -> None:
    channel = Backchannel.of(ISSUER, "https://keycloak:8443")
    assert channel.route(f"{ISSUER}/.well-known/openid-configuration") == (
        "https://keycloak:8443/realms/papaia/.well-known/openid-configuration"
    )
    assert channel.route(f"{ISSUER}/protocol/openid-connect/token?x=1") == (
        "https://keycloak:8443/realms/papaia/protocol/openid-connect/token?x=1"
    )


def test_default_ports_and_case_name_the_same_origin() -> None:
    channel = Backchannel.of(ISSUER, "https://keycloak:8443")
    assert channel.route("https://ID.example.com:443/realms/papaia/certs") == (
        "https://keycloak:8443/realms/papaia/certs"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example.com/realms/papaia/certs",
        "http://id.example.com/realms/papaia/certs",  # another scheme is another origin
        "https://id.example.com:8443/realms/papaia/certs",
        "https://id.example.com.evil.test/realms/papaia/certs",
        "https://user@id.example.com/realms/papaia/certs",
        "not a url",
    ],
)
def test_every_other_url_is_left_alone(url: str) -> None:
    assert Backchannel.of(ISSUER, "https://keycloak:8443").route(url) is None


def test_the_internal_side_may_be_plain_http_on_the_app_network() -> None:
    channel = Backchannel.of("https://studio.example.com", "http://papaia-studio-gateway:8080")
    assert channel.route("https://studio.example.com/gw/v1/oauth/introspect") == (
        "http://papaia-studio-gateway:8080/gw/v1/oauth/introspect"
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "keycloak:8443",
        "ftp://keycloak",
        "https://keycloak:8443/realms/papaia",  # a path would redirect to another resource
        "https://keycloak:8443?x=1",
        "https://user:pw@keycloak:8443",
        "https://keycloak:99999",
        "https://" + "k" * 300,
    ],
)
def test_a_malformed_internal_origin_is_refused(value: str) -> None:
    with pytest.raises(BackchannelError):
        parse_origin(value)


def test_origins_are_canonical() -> None:
    assert parse_origin("HTTPS://Keycloak:443/") == "https://keycloak"
    assert parse_origin("http://[::1]:8080") == "http://[::1]:8080"
