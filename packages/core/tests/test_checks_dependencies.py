"""Lockfile parsing, allowlist, licence evaluation and CycloneDX SBOM."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any

import pytest

from papaia_studio_core.checks.bundle import Bundle
from papaia_studio_core.checks.dependencies import (
    DependencyAllowlist,
    LicensePolicy,
    LicenseStatus,
    LockedPackage,
    LockfileError,
    check_dependencies,
    evaluate_license,
    generate_sbom,
    parse_lockfile,
)
from papaia_studio_core.checks.findings import CheckCode, Severity

INTEGRITY = "sha512-" + base64.b64encode(hashlib.sha512(b"chart").digest()).decode()


def lockfile(packages: dict[str, dict[str, Any]]) -> str:
    return json.dumps(
        {"name": "app", "lockfileVersion": 3, "packages": {"": {"name": "app"}, **packages}}
    )


GOOD: dict[str, dict[str, Any]] = {
    "node_modules/chart-lib": {
        "version": "4.4.1",
        "resolved": "https://registry.npmjs.org/chart-lib/-/chart-lib-4.4.1.tgz",
        "integrity": INTEGRITY,
        "license": "MIT",
    },
    "node_modules/@acme/ui": {
        "version": "1.0.0",
        "resolved": "https://registry.npmjs.org/@acme/ui/-/ui-1.0.0.tgz",
        "integrity": INTEGRITY,
        "license": "(MIT OR GPL-3.0-only)",
    },
    "node_modules/dev-only": {"version": "1.0.0", "dev": True, "license": "GPL-3.0-only"},
    "node_modules/linked": {"link": True},
}


def test_parse_lockfile() -> None:
    packages = parse_lockfile(lockfile(GOOD))
    assert [p.name for p in packages] == ["@acme/ui", "chart-lib"]
    assert packages[0].purl == "pkg:npm/%40acme/ui@1.0.0"


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        json.dumps({"lockfileVersion": 1, "dependencies": {}}),
        json.dumps({"packages": {"node_modules/x": {"license": "MIT"}}}),
        "[]",
    ],
)
def test_parse_lockfile_errors(text: str) -> None:
    with pytest.raises(LockfileError):
        parse_lockfile(text)


def test_parse_lockfile_size_limit() -> None:
    with pytest.raises(LockfileError, match="too large"):
        parse_lockfile(" " * (5 * 1024 * 1024 + 1))


@pytest.mark.parametrize(
    ("expression", "status"),
    [
        ("MIT", LicenseStatus.ALLOWED),
        ("Apache-2.0", LicenseStatus.ALLOWED),
        ("MPL-2.0", LicenseStatus.REVIEW),
        ("LGPL-2.1-or-later", LicenseStatus.REVIEW),
        ("GPL-3.0-only", LicenseStatus.FORBIDDEN),
        ("GPL-2.0+", LicenseStatus.FORBIDDEN),
        ("AGPL-3.0", LicenseStatus.FORBIDDEN),
        ("(MIT OR GPL-3.0-only)", LicenseStatus.ALLOWED),
        ("MIT AND GPL-3.0-only", LicenseStatus.FORBIDDEN),
        ("(MIT AND (BSD-3-Clause OR MPL-2.0))", LicenseStatus.ALLOWED),
        ("MIT AND MPL-2.0", LicenseStatus.REVIEW),
        ("Apache-2.0 WITH LLVM-exception", LicenseStatus.ALLOWED),
        ("GPL-2.0-only WITH Classpath-exception-2.0", LicenseStatus.FORBIDDEN),
        ("LicenseRef-Proprietary", LicenseStatus.UNKNOWN),
        ("", LicenseStatus.UNKNOWN),
        (None, LicenseStatus.UNKNOWN),
        ("(MIT", LicenseStatus.UNKNOWN),
        ("MIT OR", LicenseStatus.UNKNOWN),
        ("MIT MIT", LicenseStatus.UNKNOWN),
        ("AND MIT", LicenseStatus.UNKNOWN),
        ("MIT; rm -rf", LicenseStatus.UNKNOWN),
    ],
)
def test_license_expressions(expression: str | None, status: LicenseStatus) -> None:
    assert evaluate_license(expression) is status


def test_custom_license_policy() -> None:
    policy = LicensePolicy(
        allowed=frozenset({"MPL-2.0"}), review=frozenset(), forbidden=frozenset()
    )
    assert evaluate_license("MPL-2.0", policy) is LicenseStatus.ALLOWED
    assert evaluate_license("MIT", policy) is LicenseStatus.UNKNOWN


def test_check_dependencies_with_allowlist() -> None:
    packages: dict[str, dict[str, Any]] = dict(GOOD)
    packages["node_modules/evil"] = {
        "version": "6.6.6",
        "resolved": "https://evil.example.com/evil.tgz",
        "license": "SSPL-1.0",
    }
    packages["node_modules/weak"] = {
        "version": "1.0.0",
        "resolved": "https://registry.npmjs.org/weak/-/weak-1.0.0.tgz",
        "integrity": INTEGRITY,
        "license": "MPL-2.0",
    }
    bundle = Bundle.from_mapping({"package-lock.json": lockfile(packages)})
    allowlist = DependencyAllowlist(
        packages={
            "chart-lib": frozenset({"4.4.1"}),
            "@acme/ui": frozenset({"*"}),
            "weak": frozenset({"1.0.0"}),
        }
    )
    findings = check_dependencies(bundle, allowlist)
    got = {(f.code, f.detail) for f in findings}
    assert (CheckCode.DEPENDENCY_NOT_ALLOWLISTED, "evil@6.6.6") in got
    assert (CheckCode.DEPENDENCY_UNTRUSTED_SOURCE, "evil@6.6.6") in got
    assert (CheckCode.DEPENDENCY_MISSING_INTEGRITY, "evil@6.6.6") in got
    assert (CheckCode.LICENSE_FORBIDDEN, "evil@6.6.6") in got
    assert (CheckCode.LICENSE_REVIEW, "weak@1.0.0") in got
    assert not any(d and d.startswith(("chart-lib", "@acme/ui")) for _, d in got)
    assert (
        DependencyAllowlist(packages={"chart-lib": frozenset({"4.0.0"})}).permits(
            LockedPackage("chart-lib", "4.4.1")
        )
        is False
    )


def test_check_dependencies_without_allowlist_and_lockfile() -> None:
    bundle = Bundle.from_mapping({"package-lock.json": lockfile(GOOD)})
    findings = check_dependencies(bundle, None)
    assert {f.code for f in findings} == {CheckCode.DEPENDENCY_ALLOWLIST_NOT_CONFIGURED}
    vendored = Bundle.from_mapping({"vendor/lib.js": "x"})
    assert [f.code for f in check_dependencies(vendored, None)] == [
        CheckCode.DEPENDENCY_NO_LOCKFILE
    ]
    assert check_dependencies(Bundle.from_mapping({"index.html": "x"}), None) == []
    broken = check_dependencies(Bundle.from_mapping({"package-lock.json": "{"}), None)
    assert (
        broken[0].code is CheckCode.DEPENDENCY_LOCKFILE_INVALID
        and broken[0].severity is Severity.BLOCK
    )
    unknown: dict[str, dict[str, Any]] = {
        "node_modules/x": {"version": "1.0.0", "integrity": INTEGRITY}
    }
    assert CheckCode.LICENSE_UNKNOWN in {
        f.code
        for f in check_dependencies(
            Bundle.from_mapping({"package-lock.json": lockfile(unknown)}), None
        )
    }


def test_sbom_is_cyclonedx_and_deterministic() -> None:
    bundle = Bundle.from_mapping({"package-lock.json": lockfile(GOOD), "index.html": "<p>x</p>"})
    sbom = generate_sbom(bundle, app_name="purchase-requests", app_version="1.2.0")
    assert sbom["bomFormat"] == "CycloneDX" and sbom["specVersion"] == "1.5"
    assert sbom["serialNumber"].startswith("urn:uuid:")
    assert generate_sbom(bundle, app_name="purchase-requests", app_version="1.2.0") == sbom
    components = {c["name"]: c for c in sbom["components"]}
    chart = components["chart-lib"]
    assert chart["purl"] == "pkg:npm/chart-lib@4.4.1"
    assert chart["licenses"] == [{"license": {"id": "MIT"}}]
    assert chart["hashes"] == [{"alg": "SHA-512", "content": hashlib.sha512(b"chart").hexdigest()}]
    assert components["@acme/ui"]["licenses"] == [{"expression": "(MIT OR GPL-3.0-only)"}]
    assert sbom["metadata"]["component"]["hashes"][0]["content"] == bundle.digest
    assert sbom["dependencies"][0]["dependsOn"] == [c["bom-ref"] for c in sbom["components"]]
    json.dumps(sbom)  # serialisable


def test_sbom_with_explicit_packages_and_odd_integrity() -> None:
    bundle = Bundle.from_mapping({})
    packages = [
        LockedPackage("b", "1", integrity="md5-xyz sha256-!!notbase64"),
        LockedPackage("a", "2"),
    ]
    sbom = generate_sbom(bundle, app_name="x", app_version="1", packages=packages)
    assert [c["name"] for c in sbom["components"]] == ["a", "b"]
    assert "hashes" not in sbom["components"][1] and "licenses" not in sbom["components"][0]


def test_platform_packages_need_no_lockfile() -> None:
    platform = Bundle.from_mapping(
        {
            "vendor/papaia-studio-sdk/index.js": "x",
            "vendor/papaia-studio-blocks/blocks.js": "x",
        }
    )
    assert check_dependencies(platform, None) == []
    # A third-party file next to them still needs one; a look-alike folder is not exempt.
    mixed = Bundle.from_mapping(
        {"vendor/papaia-studio-sdk/index.js": "x", "vendor/papaia-studio-sdkx/a.js": "x"}
    )
    assert [f.code for f in check_dependencies(mixed, None)] == [CheckCode.DEPENDENCY_NO_LOCKFILE]


def test_licence_next_to_a_vetted_library_needs_no_lockfile() -> None:
    bundle = Bundle.from_mapping(
        {"vendor/lib@1.0.0/lib.js": "x", "vendor/lib@1.0.0/LICENSE.md": "MIT"}
    )
    vetted = frozenset({"vendor/lib@1.0.0/lib.js"})
    assert check_dependencies(bundle, None, vetted_paths=vetted) == []
    # Only licence texts: other files next to a vetted library still count.
    extra = Bundle.from_mapping({"vendor/lib@1.0.0/lib.js": "x", "vendor/lib@1.0.0/patch.js": "x"})
    assert [f.code for f in check_dependencies(extra, None, vetted_paths=vetted)] == [
        CheckCode.DEPENDENCY_NO_LOCKFILE
    ]
