"""Entry point and logging set-up."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from papaia_studio_app_host import __main__ as entry
from papaia_studio_app_host.logs import configure_logging


def test_main_exits_on_configuration_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("os.environ", {})
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 2


def test_main_refuses_invalid_drain_timings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "os.environ",
        {
            "PAPAIA_STUDIO_SHELL_ORIGIN": "https://tools.example.com",
            "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp",
            "PAPAIA_STUDIO_DRAIN_DELAY_S": "-1",
        },
    )
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 2


def test_main_runs_uvicorn_with_hardened_options(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        "os.environ",
        {
            "PAPAIA_STUDIO_SHELL_ORIGIN": "https://tools.example.com",
            "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp",
            "PAPAIA_STUDIO_LOG_FORMAT": "text",
        },
    )

    async def fake_serve(app: Any, **kw: Any) -> None:
        captured.update(kw, app=app)

    monkeypatch.setattr(entry, "serve", fake_serve)
    entry.main()
    # Drain on the stop signal (ADR-0067), defaults 5 s and 20 s.
    assert (captured["delay"], captured["shutdown_timeout"]) == (5.0, 20)
    assert captured["server_header"] is False
    assert captured["access_log"] is False
    assert captured["proxy_headers"] is False
    assert captured["port"] == 8080


def test_json_logging(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("info", "json")
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("t").exception("failed %s", "x")
    line = capsys.readouterr().err.strip().splitlines()[-1]
    entry_ = json.loads(line)
    assert entry_["msg"] == "failed x"
    assert entry_["level"] == "error"
    assert entry_["exc_type"] == "ValueError"
    configure_logging("warning", "text")
    assert logging.getLogger().level == logging.WARNING


def test_main_refuses_weakening_settings_under_kritis(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "os.environ",
        {
            "PAPAIA_SECURITY_PROFILE": "kritis",
            "PAPAIA_STUDIO_SHELL_ORIGIN": "https://tools.example.com",
            "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp",
            "PAPAIA_STUDIO_APP_HOST_ALLOW_MISSING_FETCH_METADATA": "true",
        },
    )
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    for name in (
        "PAPAIA_STUDIO_CONTROL_PLANE_URL",
        "PAPAIA_STUDIO_INTERNAL_MTLS_CERT",
        "PAPAIA_STUDIO_APP_HOST_ALLOW_MISSING_FETCH_METADATA",
    ):
        assert name in err
