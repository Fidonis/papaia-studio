"""Skipped and expected-to-fail tests are registered, counted and never hide a missing stack.

PLT-38-A3: every skipped or expected-to-fail test is listed with its reason
(and an open ticket when the skip is pending work); the count per kind goes
into the acceptance report. TS-11 no. 3: a test that needs a live
environment is a pairing test; it never skips in the pull request run
because a variable is missing.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
import skip_register

REPO = Path(__file__).resolve().parents[2]


def _write(root: Path, rel: str, body: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding="utf-8")


def _register(root: Path, body: str) -> Path:
    path = root / "tests" / "skip-register.toml"
    _write(root, "tests/skip-register.toml", body)
    return path


PY_SKIPS = """\
    import shutil
    import pytest

    @pytest.mark.skipif(shutil.which("helm") is None, reason="helm is not installed")
    def test_helm() -> None:
        pass

    def test_tool() -> None:
        if shutil.which("openssl") is None:
            pytest.skip("openssl is not installed")
"""

TS_SKIPS = """\
    test.skip(browserName !== "chromium", "one engine is enough");
    test.fixme(true, "flaky on webkit");
    test("plain", async () => {});
"""


def test_sites_are_found_in_python_and_playwright_tests(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/tests/test_a.py", PY_SKIPS)
    _write(tmp_path, "tests/e2e/a.spec.ts", TS_SKIPS)
    _write(tmp_path, "pkg/src/not_a_test.py", PY_SKIPS)
    sites = skip_register.find_sites(tmp_path)
    assert sorted((s.path, s.line) for s in sites) == [
        ("pkg/tests/test_a.py", 4),
        ("pkg/tests/test_a.py", 10),
        ("tests/e2e/a.spec.ts", 1),
        ("tests/e2e/a.spec.ts", 2),
    ]


def test_matching_register_passes_and_counts_per_kind(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/tests/test_a.py", PY_SKIPS)
    _write(tmp_path, "tests/e2e/a.spec.ts", TS_SKIPS)
    register = _register(
        tmp_path,
        """\
        [[skip]]
        path = "pkg/tests/test_a.py"
        count = 2
        kind = "tool"
        why = "helm and openssl are provided by the CI job"

        [[skip]]
        path = "tests/e2e/a.spec.ts"
        count = 2
        kind = "pending"
        why = "webkit run is unstable"
        ticket = "Fidonis/papaia-studio#99"
        """,
    )
    report = skip_register.check(tmp_path, register)
    assert report.problems == []
    assert report.counts == {"tool": 2, "pending": 2}


def test_unregistered_and_miscounted_sites_fail(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/tests/test_a.py", PY_SKIPS)
    _write(tmp_path, "tests/e2e/a.spec.ts", TS_SKIPS)
    register = _register(
        tmp_path,
        """\
        [[skip]]
        path = "pkg/tests/test_a.py"
        count = 1
        kind = "tool"
        why = "helm and openssl are provided by the CI job"

        [[skip]]
        path = "pkg/tests/test_gone.py"
        count = 1
        kind = "tool"
        why = "this file no longer exists"
        """,
    )
    problems = skip_register.check(tmp_path, register).problems
    assert any("pkg/tests/test_a.py" in p and "2 found, 1 registered" in p for p in problems)
    assert any("tests/e2e/a.spec.ts" in p and "not registered" in p for p in problems)
    assert any("pkg/tests/test_gone.py" in p and "0 found, 1 registered" in p for p in problems)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ('kind = "pending"\nwhy = "waits for the new driver"', "needs a ticket"),
        (
            'kind = "pending"\nwhy = "waits for the new driver"\nticket = "#12"',
            "needs a ticket",
        ),
        ('kind = "later"\nwhy = "waits for the new driver"', "unknown kind"),
        ('kind = "tool"\nwhy = "short"', "reason"),
        ('kind = "tool"\nwhy = "helm and openssl in the CI job"\nextra = 1', "unknown field"),
    ],
)
def test_invalid_entries_fail(tmp_path: Path, entry: str, message: str) -> None:
    _write(tmp_path, "pkg/tests/test_a.py", PY_SKIPS)
    register = _register(tmp_path, f'[[skip]]\npath = "pkg/tests/test_a.py"\ncount = 2\n{entry}\n')
    problems = skip_register.check(tmp_path, register).problems
    assert any(message in p for p in problems), problems


ENV_SKIP_IN_FIXTURE = """\
    import os
    import pytest

    @pytest.fixture
    def target() -> str:
        dsn = os.environ.get("PAPAIA_STUDIO_TEST_MSSQL_DSN")
        if not dsn:
            pytest.skip("PAPAIA_STUDIO_TEST_MSSQL_DSN is not set")
        return dsn
"""

ENV_SKIPIF = """\
    import os
    import pytest

    @pytest.mark.skipif("X_URL" not in os.environ, reason="X_URL is not set")
    def test_live() -> None:
        pass
"""

DOCKER_FALLBACK = """\
    import os
    import shutil
    import pytest

    @pytest.fixture
    def database() -> str:
        existing = os.getenv("PAPAIA_STUDIO_TEST_DATABASE_URL")
        if existing:
            return existing
        if shutil.which("docker") is None:
            pytest.skip("Docker is not available")
        return "started"
"""


@pytest.mark.parametrize("body", [ENV_SKIP_IN_FIXTURE, ENV_SKIPIF])
def test_a_skip_on_a_missing_environment_variable_fails(tmp_path: Path, body: str) -> None:
    _write(tmp_path, "pkg/tests/test_live.py", body)
    register = _register(
        tmp_path,
        """\
        [[skip]]
        path = "pkg/tests/test_live.py"
        count = 1
        kind = "tool"
        why = "registered, but the skip hides a missing stack"
        """,
    )
    problems = skip_register.check(tmp_path, register).problems
    assert any("pkg/tests/test_live.py" in p and "pairing" in p for p in problems), problems


def test_a_container_fallback_is_not_an_environment_skip(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/tests/conftest.py", DOCKER_FALLBACK)
    register = _register(
        tmp_path,
        """\
        [[skip]]
        path = "pkg/tests/conftest.py"
        count = 1
        kind = "tool"
        why = "Docker is provided by the CI job"
        """,
    )
    assert skip_register.check(tmp_path, register).problems == []


def test_the_repository_register_is_complete() -> None:
    report = skip_register.check(REPO, REPO / "tests" / "skip-register.toml")
    assert report.problems == []
    assert sum(report.counts.values()) == len(skip_register.find_sites(REPO))
