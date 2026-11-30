"""scripts/ci/license_check.py: papaia Studio is licensed under MIT (ADR-0083, PLT-40-A5).

The check runs on the real tree (every pull request, `make check-project-license`)
and on synthetic git trees here, so that each rule is shown to refuse what it must:
an Apache-2.0 SPDX header in a project file, Apache-2.0 named as the project
licence outside third-party listings and vendored files, a package, chart or image
declaring another licence, a project NOTICE, and a vendored licence file that the
third-party listing does not name.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import license_check as lc
import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "ci" / "license_check.py"
GIT = shutil.which("git")

CHART = """apiVersion: v2
name: papaia-studio
version: 0.2.0
license: {license}
annotations:
  artifacthub.io/license: {annotation}
"""

DOCKERFILE = """FROM docker.io/library/python:3.13-slim@sha256:{digest} AS runtime
LABEL org.opencontainers.image.title="papaia-studio-gateway" \\
      org.opencontainers.image.licenses="{license}" \\
      org.opencontainers.image.vendor="Fidonis GmbH and contributors"
COPY {docs} /usr/share/doc/papaia-studio/
USER 10001:10001
"""


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - this interpreter and script, test arguments
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False
    )


def _write(root: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _git_tree(root: Path, files: dict[str, str | None]) -> Path:
    """A minimal licensed tree, committed to the index so that `git ls-files` lists it."""
    if GIT is None:
        pytest.fail("git is required for the licence check")
    base: dict[str, str | None] = {
        "LICENSE": lc.license_text(),
        lc.NOTICES: "# Third-party licenses\n\n- `templates/vendor-libs/htm@3.1.1/LICENSE`\n",
        "templates/vendor-libs/htm@3.1.1/LICENSE": "Apache License\nVersion 2.0, January 2004\n",
        "templates/vendor-libs/htm@3.1.1/htm.module.js": (
            "/* SPDX-License-Identifier: Apache-2.0 */\n"
        ),
        "packages/core/pyproject.toml": '[project]\nname = "core"\nlicense = "MIT"\n',
        "pyproject.toml": "[tool.uv]\npackage = false\n",
        "package.json": json.dumps(
            {"name": "root", "license": "MIT", "workspaces": ["packages/sdk"]}
        ),
        "packages/sdk/package.json": json.dumps({"name": "sdk", "license": "MIT"}),
        "package-lock.json": json.dumps(
            {
                "packages": {
                    "": {"name": "root", "license": "MIT"},
                    "packages/sdk": {"name": "sdk", "license": "MIT"},
                    "node_modules/htm": {"license": "Apache-2.0"},
                }
            }
        ),
        "deploy/helm/papaia-studio/Chart.yaml": CHART.format(license="MIT", annotation="MIT"),
        "services/gateway/Dockerfile": DOCKERFILE.format(
            digest="ab" * 32, license="MIT", docs=f"LICENSE {lc.NOTICES}"
        ),
        "templates/form/app.js": "// SPDX-License-Identifier: MIT\nexport {};\n",
        "README.md": "papaia Studio is licensed under the [MIT License](LICENSE).\n",
    }
    base.update(files)
    _write(root, {name: text for name, text in base.items() if text is not None})
    subprocess.run([GIT, "init", "-q", str(root)], check=True)  # noqa: S603 - resolved git, test path
    subprocess.run([GIT, "-C", str(root), "add", "-A"], check=True)  # noqa: S603 - as above
    return root


# --- the real tree ---------------------------------------------------------


def test_the_tree_passes() -> None:
    assert lc.check(REPO) == []


def test_command_passes() -> None:
    result = _run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_license_file_is_mit_with_the_fidonis_copyright() -> None:
    text = (REPO / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License\n")
    assert "Copyright (c) 2026 Fidonis GmbH and contributors" in text
    assert "Apache" not in text


def test_project_notice_is_gone_and_the_listing_ships() -> None:
    assert not (REPO / "NOTICE").exists()
    listing = (REPO / lc.NOTICES).read_text(encoding="utf-8")
    for name in ("Lucide", "htm", "Preact"):
        assert name in listing, name


def test_every_package_declares_mit() -> None:
    for relative in lc.package_files(REPO):
        assert lc.declared_license(REPO, relative) == "MIT", relative


def test_published_images_are_labelled_mit_and_ship_the_listing() -> None:
    dockerfiles = lc.published_dockerfiles(REPO)
    assert {path.parent.name for path in dockerfiles} >= {"gateway", "console", "control-plane"}
    for path in dockerfiles:
        text = path.read_text(encoding="utf-8")
        assert 'org.opencontainers.image.licenses="MIT"' in text, path
        assert f"COPY LICENSE {lc.NOTICES} /usr/share/doc/papaia-studio/" in text, path


def test_listing_reaches_the_build_context() -> None:
    ignore = (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert f"!{lc.NOTICES}" in ignore


# --- synthetic trees: each rule refuses ----------------------------------------


def test_synthetic_tree_passes(tmp_path: Path) -> None:
    assert lc.check(_git_tree(tmp_path, {})) == []


def test_apache_license_file_is_refused(tmp_path: Path) -> None:
    root = _git_tree(tmp_path, {"LICENSE": "Apache License\nVersion 2.0, January 2004\n"})
    assert any(f.startswith("LICENSE:") for f in lc.check(root))


def test_apache_spdx_header_in_a_project_file_is_refused(tmp_path: Path) -> None:
    root = _git_tree(
        tmp_path, {"templates/form/app.js": "// SPDX-License-Identifier: Apache-2.0\nexport {};\n"}
    )
    findings = lc.check(root)
    assert any(f.startswith("templates/form/app.js:1: SPDX") for f in findings), findings


def test_vendored_file_keeps_its_own_header(tmp_path: Path) -> None:
    root = _git_tree(tmp_path, {})
    assert not any("htm.module.js" in f for f in lc.check(root))


def test_apache_named_as_project_license_is_refused(tmp_path: Path) -> None:
    root = _git_tree(
        tmp_path, {"docs/README.md": "Documentation is licensed under Apache-2.0 like the code.\n"}
    )
    findings = lc.check(root)
    assert any(f.startswith("docs/README.md:1: ") for f in findings), findings


@pytest.mark.parametrize(
    "wording",
    [
        "Apache License 2.0",
        "Apache-2.0",
        "Apache 2.0",
        "http://www.apache.org/licenses/LICENSE-2.0",
    ],
)
def test_every_spelling_of_the_apache_license_is_found(tmp_path: Path, wording: str) -> None:
    root = _git_tree(tmp_path, {"GOVERNANCE.md": f"Licensed under the {wording}.\n"})
    assert any(f.startswith("GOVERNANCE.md:1: ") for f in lc.check(root))


def test_the_apache_web_server_is_not_a_license(tmp_path: Path) -> None:
    root = _git_tree(
        tmp_path, {"deploy/wiki.sh": "# Apache runs as www-data\nexec apache2-foreground\n"}
    )
    assert lc.check(root) == []


def test_project_notice_is_refused(tmp_path: Path) -> None:
    root = _git_tree(tmp_path, {"NOTICE": "papaia Studio\n"})
    assert any(f.startswith("NOTICE:") for f in lc.check(root))


def test_missing_listing_is_refused(tmp_path: Path) -> None:
    root = _git_tree(tmp_path, {lc.NOTICES: None})
    assert any(f.startswith(f"{lc.NOTICES}:") for f in lc.check(root))


def test_vendored_license_missing_from_the_listing_is_refused(tmp_path: Path) -> None:
    root = _git_tree(tmp_path, {"templates/vendor-libs/example@1.0.0/LICENSE": "MIT\n"})
    findings = lc.check(root)
    assert any("example@1.0.0/LICENSE" in f for f in findings), findings


@pytest.mark.parametrize(
    ("relative", "text"),
    [
        ("packages/core/pyproject.toml", '[project]\nname = "core"\nlicense = "Apache-2.0"\n'),
        ("packages/core/pyproject.toml", '[project]\nname = "core"\n'),
        ("packages/sdk/package.json", json.dumps({"name": "sdk", "license": "Apache-2.0"})),
        ("package.json", json.dumps({"name": "root", "workspaces": ["packages/sdk"]})),
    ],
)
def test_package_with_another_license_is_refused(tmp_path: Path, relative: str, text: str) -> None:
    root = _git_tree(tmp_path, {relative: text})
    assert any(f.startswith(f"{relative}:") for f in lc.check(root))


def test_lock_entry_of_a_workspace_with_another_license_is_refused(tmp_path: Path) -> None:
    lock = {"packages": {"": {"license": "MIT"}, "packages/sdk": {"license": "Apache-2.0"}}}
    root = _git_tree(tmp_path, {"package-lock.json": json.dumps(lock)})
    assert any(f.startswith("package-lock.json packages/sdk:") for f in lc.check(root))


@pytest.mark.parametrize(("license", "annotation"), [("Apache-2.0", "MIT"), ("MIT", "Apache-2.0")])
def test_chart_with_another_license_is_refused(
    tmp_path: Path, license: str, annotation: str
) -> None:
    chart = CHART.format(license=license, annotation=annotation)
    root = _git_tree(tmp_path, {"deploy/helm/papaia-studio/Chart.yaml": chart})
    assert any(f.startswith("deploy/helm/papaia-studio/Chart.yaml:") for f in lc.check(root))


@pytest.mark.parametrize(
    ("license", "docs"),
    [("Apache-2.0", f"LICENSE {lc.NOTICES}"), ("MIT", "LICENSE NOTICE"), ("MIT", "LICENSE")],
)
def test_image_without_mit_label_or_listing_is_refused(
    tmp_path: Path, license: str, docs: str
) -> None:
    dockerfile = DOCKERFILE.format(digest="ab" * 32, license=license, docs=docs)
    root = _git_tree(tmp_path, {"services/gateway/Dockerfile": dockerfile})
    assert any(f.startswith("services/gateway/Dockerfile:") for f in lc.check(root))


def test_command_reports_findings_and_fails(tmp_path: Path) -> None:
    root = _git_tree(tmp_path, {"NOTICE": "papaia Studio\n"})
    result = _run("--root", str(root))
    assert result.returncode == 1
    assert "NOTICE:" in result.stdout
