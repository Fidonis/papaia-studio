"""Smoke test: the package is importable and reports the workspace version."""

import papaia_studio_gateway


def test_version_is_exposed() -> None:
    assert papaia_studio_gateway.__version__ == "0.2.0"
