"""The Helm chart declares the project licence MIT (ADR-0083, PLT-40-A5).

Artifact Hub shows the `artifacthub.io/license` annotation; `license` is the
chart field `helm show chart` prints. Both name the licence of the repository.
"""

from __future__ import annotations

from deploy_helpers import HELM_DIR, load_yaml

REPO = HELM_DIR.parents[2]


def test_chart_license_is_mit() -> None:
    chart = load_yaml(HELM_DIR / "Chart.yaml")
    assert chart["license"] == "MIT"


def test_artifact_hub_annotation_is_mit() -> None:
    chart = load_yaml(HELM_DIR / "Chart.yaml")
    assert chart["annotations"]["artifacthub.io/license"] == "MIT"


def test_chart_readme_names_mit() -> None:
    readme = (HELM_DIR / "README.md").read_text(encoding="utf-8")
    assert "\nMIT. Copyright Fidonis GmbH and contributors." in readme
    assert "Apache" not in readme


def test_chart_licence_matches_the_repository_licence() -> None:
    assert (REPO / "LICENSE").read_text(encoding="utf-8").startswith("MIT License\n")
