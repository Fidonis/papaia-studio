"""Client TLS contexts (ADR-0068)."""

from __future__ import annotations

import ssl
from pathlib import Path

import pytest

from papaia_studio_core.tlsclient import ClientTls


def test_minimum_version_is_tls_1_3_under_kritis() -> None:
    assert ClientTls().context().minimum_version is ssl.TLSVersion.TLSv1_2
    assert ClientTls(min_version="1.3").context().minimum_version is ssl.TLSVersion.TLSv1_3
    strict = ClientTls(min_version="1.2").context(strict=True)
    assert strict.minimum_version is ssl.TLSVersion.TLSv1_3
    assert strict.verify_mode is ssl.CERT_REQUIRED and strict.check_hostname


def test_files_must_exist_and_pair(tmp_path: Path) -> None:
    present = tmp_path / "c.pem"
    present.write_text("x")
    with pytest.raises(ValueError, match="needs its key"):
        ClientTls(client_cert=present)
    with pytest.raises(ValueError, match="readable file"):
        ClientTls(ca_file=tmp_path / "missing.pem")
    assert not ClientTls().configured
    assert ClientTls(ca_file=present).configured
