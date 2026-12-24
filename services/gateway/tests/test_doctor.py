"""The add-on action ``doctor`` (``papaia-ctl addon run papaia-studio doctor``).

``studio_app_domain`` (S-08 Nr. 7, STU-25-A8, security §4.1 (1)): ``ok`` with a
second domain, ``warn`` with the notice text without one, ``fail`` when a
platform cookie carries a ``Domain`` attribute that covers app hosts. Without
a second domain the doctor reads the cookies the platform hosts set: the
Studio sign-in with the identity provider it redirects to, and every surface
of the platform catalog. Every request goes to the edge proxy with the public
host name as ``Host`` and TLS server name; nothing is signed in, no
credential is used.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from importlib import resources
from pathlib import Path

import httpx
import pytest

from papaia_studio_core.app_domain import NOTICE, CheckStatus
from papaia_studio_gateway import doctor

STUDIO = "https://studio.example.org"
IDP_AUTH = "https://auth.example.org/realms/papaia/protocol/openid-connect/auth?client_id=x"
EDGE = "https://nginx-proxy-manager:443"
EXAMPLE_CATALOG = (
    resources.files("papaia_kit")
    / "_data"
    / "contract"
    / "examples"
    / "platform-services.example.json"
)


def _env(**overrides: str) -> dict[str, str]:
    env = {"PAPAIA_STUDIO_PUBLIC_URL": STUDIO, "PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN": EDGE}
    env.update(overrides)
    return env


Handler = Callable[[httpx.Request], httpx.Response]


def _platform(cookies: dict[str, list[str]]) -> tuple[Handler, list[httpx.Request]]:
    """A platform behind the edge: the Studio sign-in redirects to the IdP."""
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        host = request.headers["host"]
        set_cookie = [("set-cookie", value) for value in cookies.get(host, [])]
        if host == "studio.example.org" and request.url.path == "/gw/v1/auth/login":
            return httpx.Response(302, headers=[("location", IDP_AUTH), *set_cookie])
        return httpx.Response(200, headers=set_cookie, text="<html></html>")

    return handle, seen


async def _run(env: dict[str, str], handler: Handler, catalog: Path | None = None) -> doctor.Check:
    edge = env.get("PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN")
    transport = doctor.EdgeTransport(edge, httpx.MockTransport(handler))
    async with httpx.AsyncClient(transport=transport) as client:
        return await doctor.studio_app_domain(env, catalog_path=catalog, client=client)


async def test_ok_with_a_second_domain_and_nothing_is_probed() -> None:
    handler, seen = _platform({})
    result = await _run(_env(PAPAIA_STUDIO_CORE_APP_DOMAIN="example-apps.org"), handler)
    assert result.status is CheckStatus.OK
    assert seen == []


async def test_warn_without_a_second_domain_after_reading_the_sign_in_cookies() -> None:
    handler, seen = _platform(
        {
            "studio.example.org": ["__Host-ty_login=sealed; Path=/; Secure; HttpOnly"],
            "auth.example.org": ["AUTH_SESSION_ID=abc; Path=/realms/papaia/; Secure; HttpOnly"],
        }
    )
    result = await _run(_env(), handler)
    assert result.status is CheckStatus.WARN
    assert result.message.startswith(NOTICE.title)
    # Every request went to the edge, named by the public host.
    assert [r.headers["host"] for r in seen] == ["studio.example.org", "auth.example.org"]
    assert {r.url.host for r in seen} == {"nginx-proxy-manager"}
    assert all(r.extensions["sni_hostname"] == r.headers["host"] for r in seen)
    # No credential, no cookie is ever sent.
    assert all("authorization" not in r.headers and "cookie" not in r.headers for r in seen)


async def test_fail_when_the_identity_provider_sets_a_cookie_for_the_base_domain() -> None:
    handler, _ = _platform({"auth.example.org": ["KC_RESTART=abc; Domain=example.org; Secure"]})
    result = await _run(_env(), handler)
    assert result.status is CheckStatus.FAIL
    assert "KC_RESTART" in result.message
    assert "abc" not in result.message


async def test_every_catalog_surface_is_read(tmp_path: Path) -> None:
    catalog = tmp_path / "services.json"
    catalog.write_bytes(EXAMPLE_CATALOG.read_bytes())
    handler, seen = _platform({"me.example.org": ["me_session=abc; Domain=.example.org"]})
    result = await _run(_env(), handler, catalog)
    hosts = {r.headers["host"] for r in seen}
    assert {"flow.example.org", "data.example.org", "me.example.org", "map.example.org"} <= hosts
    assert result.status is CheckStatus.FAIL
    assert "me.example.org" in result.message


async def test_an_unreadable_catalog_is_named_and_the_sign_in_is_still_read(tmp_path: Path) -> None:
    catalog = tmp_path / "services.json"
    catalog.write_text("{}", encoding="utf-8")
    handler, seen = _platform({})
    result = await _run(_env(), handler, catalog)
    assert result.status is CheckStatus.WARN
    assert "services.json" in result.message
    assert seen


async def test_an_unreachable_host_is_named_and_never_turns_the_result_green() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = await _run(_env(), handler)
    assert result.status is CheckStatus.WARN
    assert "studio.example.org" in result.message


async def test_redirects_stay_on_https_and_end_after_five_hops() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["host"])
        if request.headers["host"] == "studio.example.org":
            return httpx.Response(302, headers={"location": "http://plain.example.org/"})
        return httpx.Response(302, headers={"location": "https://loop.example.org/"})

    await _run(_env(), handler)
    # The plain-http target is never requested.
    assert "plain.example.org" not in seen

    def looping(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["host"])
        return httpx.Response(302, headers={"location": "https://loop.example.org/"})

    seen.clear()
    await _run(_env(), looping)
    assert len(seen) == doctor.MAX_HOPS + 1


async def test_without_an_edge_origin_the_public_names_are_used() -> None:
    handler, seen = _platform({})
    env = _env()
    del env["PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN"]
    await _run(env, handler)
    assert seen[0].url.host == "studio.example.org"


async def test_an_invalid_studio_url_fails() -> None:
    handler, _ = _platform({})
    result = await _run(_env(PAPAIA_STUDIO_USERCONTENT_URL="https://studio.example.org"), handler)
    assert result.status is CheckStatus.FAIL


def test_main_prints_json_and_exits_by_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake(*_args: object, **_kwargs: object) -> doctor.Check:
        return doctor.Check("studio_app_domain", CheckStatus.WARN, "m", "h")

    monkeypatch.setattr(doctor, "studio_app_domain", fake)
    assert doctor.main(["studio_app_domain", "--json"], env=_env()) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == [{"name": "studio_app_domain", "status": "warn", "message": "m", "hint": "h"}]

    async def failing(*_args: object, **_kwargs: object) -> doctor.Check:
        return doctor.Check("studio_app_domain", CheckStatus.FAIL, "m", None)

    async def console_ok(*_args: object, **_kwargs: object) -> doctor.Check:
        return doctor.Check(doctor.CONSOLE_CHECK, CheckStatus.OK, "c", None)

    monkeypatch.setattr(doctor, "studio_app_domain", failing)

    async def links_ok(*_args: object, **_kwargs: object) -> list[doctor.Check]:
        return [doctor.Check("studio_flow", CheckStatus.OK, "f", None)]

    monkeypatch.setattr(doctor, "studio_console_manifest", console_ok)
    monkeypatch.setattr(doctor, "studio_links", links_ok)
    # Without a name every check runs; one failing check fails the run.
    assert doctor.main([], env=_env()) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("studio_app_domain: fail")
    assert "studio_console_manifest: ok - c" in lines
    assert "studio_flow: ok - f" in lines


def test_main_refuses_an_unknown_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert doctor.main(["network"], env=_env()) == 2
    assert "studio_app_domain" in capsys.readouterr().err


def test_main_refuses_an_invalid_edge_origin(capsys: pytest.CaptureFixture[str]) -> None:
    assert doctor.main([], env=_env(PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN="https://x/path")) == 2
    assert "PAPAIA_STUDIO_DOCTOR_EDGE_ORIGIN" in capsys.readouterr().err


async def _links(answer: httpx.Response | None) -> dict[str, doctor.Check]:
    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == doctor.GATEWAY_STATE
        assert "authorization" not in request.headers
        if answer is None:
            raise httpx.ConnectError("down")
        return answer

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        results = await doctor.studio_links(client, checks=list(doctor.LINK_CHECKS))
    assert [r.name for r in results] == ["studio_flow", "studio_data", "studio_task_source"]
    return {r.name: r for r in results}


@pytest.mark.parametrize(
    ("state", "status", "text"),
    [
        ("reachable", CheckStatus.OK, "Flow: erreichbar."),
        ("off", CheckStatus.OK, "Flow: ausgeschaltet."),
        ("absent", CheckStatus.OK, "Flow: nicht verbunden (nicht installiert)."),
        ("stopped", CheckStatus.OK, "Flow: nicht verbunden (installiert, aber gestoppt)."),
        ("unreachable", CheckStatus.WARN, "Flow: nicht verbunden (installiert, keine Antwort)."),
        ("refused", CheckStatus.WARN, "Flow: abgelehnt"),
        ("insecure", CheckStatus.WARN, "Flow: nicht verbunden (Adresse ohne TLS)."),
        ("something", CheckStatus.WARN, "Flow: unbekannt"),
    ],
)
async def test_each_link_has_one_line(state: str, status: CheckStatus, text: str) -> None:
    body = {"flow": state, "data": "absent", "task_source": "reachable"}
    results = await _links(httpx.Response(200, json=body))
    flow = results["studio_flow"]
    assert flow.status is status
    assert flow.message.startswith(text)
    assert (flow.hint is None) is (status is CheckStatus.OK)
    assert results["studio_data"].status is CheckStatus.OK
    assert results["studio_task_source"].message == "Aufgabenquelle: erreichbar."


@pytest.mark.parametrize(
    "answer",
    [None, httpx.Response(404, text="not found"), httpx.Response(200, text="x"),
     httpx.Response(200, json=["flow"]), httpx.Response(200, json={"flow": 1})],
)  # fmt: skip
async def test_a_silent_gateway_warns_and_never_fails(answer: httpx.Response | None) -> None:
    results = await _links(answer)
    assert {r.status for r in results.values()} == {CheckStatus.WARN}


def test_the_link_checks_can_be_chosen(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake(_client: object, *, checks: list[str]) -> list[doctor.Check]:
        return [doctor.Check(name, CheckStatus.OK, "m", None) for name in checks]

    monkeypatch.setattr(doctor, "studio_links", fake)
    assert doctor.main(["studio_data"], env=_env()) == 0
    assert capsys.readouterr().out == "studio_data: ok - m\n"
