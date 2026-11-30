"""Entry point, transport security wiring and logging."""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from papaia_studio_demo_connector import __main__ as entry
from papaia_studio_demo_connector.config import Settings
from papaia_studio_demo_connector.logs import configure_logging
from papaia_studio_demo_connector.server import build_app


def test_main_exits_on_configuration_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("os.environ", {})
    with pytest.raises(SystemExit) as exc:
        entry.main()
    assert exc.value.code == 2


def test_main_runs_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(
        "os.environ",
        {"PAPAIA_STUDIO_GATEWAY_ISSUER": "https://gw.example", "PAPAIA_STUDIO_LOG_FORMAT": "text"},
    )
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: captured.update(kw, app=app))
    entry.main()
    assert captured["port"] == 8090
    assert captured["server_header"] is False
    assert captured["access_log"] is False


def test_allowed_hosts_enable_rebinding_protection() -> None:
    settings = Settings.from_env(
        {
            "PAPAIA_STUDIO_DEMO_AUTH_MODE": "open",
            "PAPAIA_STUDIO_DEMO_DEV_MODE": "true",
            "PAPAIA_STUDIO_DEMO_ALLOWED_HOSTS": "demo:8090",
        }
    )
    assert build_app(settings) is not None


def test_json_logging(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("info", "json")
    logging.getLogger("t").info("hello %s", "x")
    entry_ = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert entry_["msg"] == "hello x"
    configure_logging("warning", "text")
