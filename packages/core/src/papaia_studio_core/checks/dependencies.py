"""Vendored dependencies: allowlist, licences and CycloneDX SBOM (spec section 12).

Static bundles vendor their libraries. The bundle lockfile
(``package-lock.json``, lockfile version 2 or 3) is the source of truth for
what is vendored; each non-dev package is checked against

* the dependency allowlist (packages mirrored and approved for apps),
* the trusted registry prefixes (``resolved`` URL must point at the mirror),
* the presence of an integrity hash, and
* the licence policy (SPDX expressions evaluated with ``AND``/``OR``/``WITH``).

The same package list feeds a CycloneDX 1.5 JSON SBOM. The SBOM is
deterministic (serial number derived from the bundle digest, no timestamp)
so that identical bundles produce identical SBOMs.
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any
from urllib.parse import quote

from papaia_studio_core import __version__
from papaia_studio_core.checks.bundle import Bundle
from papaia_studio_core.checks.findings import CheckCode, Finding, Severity

__all__ = [
    "LOCKFILE_NAMES",
    "DependencyAllowlist",
    "LicensePolicy",
    "LicenseStatus",
    "LockedPackage",
    "check_dependencies",
    "evaluate_license",
    "generate_sbom",
    "parse_lockfile",
]

LOCKFILE_NAMES = ("package-lock.json", "npm-shrinkwrap.json")
_MAX_LOCKFILE_BYTES = 5 * 1024 * 1024
_SBOM_NAMESPACE = uuid.UUID("6b1f3c0e-6f2a-5b8e-9a51-3d6e1a7c2f40")


@dataclass(frozen=True, slots=True)
class LockedPackage:
    """One vendored package from the lockfile."""

    name: str
    version: str
    resolved: str | None = None
    integrity: str | None = None
    license: str | None = None

    @property
    def purl(self) -> str:
        """Package URL (``pkg:npm/%40scope/name@version``)."""
        return f"pkg:npm/{quote(self.name, safe='/')}@{quote(self.version, safe='')}"


def _package_key(package: LockedPackage) -> tuple[str, str, str, str, str]:
    return (
        package.name,
        package.version,
        package.resolved or "",
        package.integrity or "",
        package.license or "",
    )


class LockfileError(ValueError):
    """Raised for unreadable or unsupported lockfiles."""


def parse_lockfile(text: str) -> tuple[LockedPackage, ...]:
    """Parse an npm lockfile (v2/v3 ``packages`` map). Dev and linked packages are skipped."""
    if len(text.encode("utf-8")) > _MAX_LOCKFILE_BYTES:
        raise LockfileError("lockfile too large")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LockfileError("lockfile is not valid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("packages"), dict):
        raise LockfileError("lockfile needs a 'packages' map (lockfileVersion 2 or 3)")
    result: list[LockedPackage] = []
    for key, meta in data["packages"].items():
        if not key or not isinstance(meta, dict):
            continue
        if meta.get("dev") is True or meta.get("link") is True:
            continue
        name = meta.get("name") or key.rsplit("node_modules/", 1)[-1]
        version = meta.get("version")
        if not isinstance(name, str) or not isinstance(version, str):
            raise LockfileError(f"package entry {key!r} lacks name or version")
        license_value = meta.get("license")
        result.append(
            LockedPackage(
                name=name,
                version=version,
                resolved=meta.get("resolved") if isinstance(meta.get("resolved"), str) else None,
                integrity=meta.get("integrity") if isinstance(meta.get("integrity"), str) else None,
                license=license_value if isinstance(license_value, str) else None,
            )
        )
    return tuple(sorted(set(result), key=_package_key))


# ---------------------------------------------------------------------------
# Licences
# ---------------------------------------------------------------------------


class LicenseStatus(IntEnum):
    """Ordered from worst to best so that OR takes the max and AND the min."""

    FORBIDDEN = 0
    UNKNOWN = 1
    REVIEW = 2
    ALLOWED = 3


_PERMISSIVE = frozenset(
    {
        "MIT", "MIT-0", "ISC", "0BSD", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "Zlib",
        "Unlicense", "CC0-1.0", "BlueOak-1.0.0", "Python-2.0", "CC-BY-4.0", "BSL-1.0", "WTFPL",
    }
)  # fmt: skip
_WEAK_COPYLEFT = frozenset(
    {
        "MPL-2.0", "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later",
        "EPL-2.0", "CDDL-1.0", "CDDL-1.1", "LGPL-2.1", "LGPL-3.0",
    }
)  # fmt: skip
_FORBIDDEN = frozenset(
    {
        "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later", "AGPL-3.0-only",
        "AGPL-3.0-or-later", "SSPL-1.0", "BUSL-1.1", "CC-BY-NC-4.0", "CC-BY-NC-SA-4.0",
        "Commons-Clause", "GPL-2.0", "GPL-3.0", "AGPL-3.0",
    }
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class LicensePolicy:
    """Licence sets. Defaults suit an MIT-licensed platform shipping apps internally."""

    allowed: frozenset[str] = _PERMISSIVE
    review: frozenset[str] = _WEAK_COPYLEFT
    forbidden: frozenset[str] = _FORBIDDEN

    def status_of(self, license_id: str) -> LicenseStatus:
        """Status of a single SPDX identifier (``+`` means "or later")."""
        normalized = license_id.strip()
        if normalized.endswith("+"):
            normalized = normalized[:-1] + "-or-later"
        if normalized in self.forbidden or normalized.replace("-or-later", "") in self.forbidden:
            return LicenseStatus.FORBIDDEN
        if normalized in self.allowed:
            return LicenseStatus.ALLOWED
        if normalized in self.review or normalized.replace("-or-later", "-only") in self.review:
            return LicenseStatus.REVIEW
        return LicenseStatus.UNKNOWN


_TOKEN = re.compile(r"\s*(\(|\)|AND\b|OR\b|WITH\b|[A-Za-z0-9.+\-:]+)", re.IGNORECASE)


def evaluate_license(expression: str | None, policy: LicensePolicy | None = None) -> LicenseStatus:
    """Evaluate an SPDX licence expression. Malformed expressions are UNKNOWN."""
    policy = policy or LicensePolicy()
    if not expression or not expression.strip():
        return LicenseStatus.UNKNOWN
    tokens: list[str] = []
    position = 0
    text = expression.strip()
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            return LicenseStatus.UNKNOWN
        tokens.append(match.group(1))
        position = match.end()
    index = 0

    def parse_or() -> LicenseStatus:
        nonlocal index
        result = parse_and()
        while index < len(tokens) and tokens[index].upper() == "OR":
            index += 1
            result = max(result, parse_and())
        return result

    def parse_and() -> LicenseStatus:
        nonlocal index
        result = parse_atom()
        while index < len(tokens) and tokens[index].upper() == "AND":
            index += 1
            result = min(result, parse_atom())
        return result

    def parse_atom() -> LicenseStatus:
        nonlocal index
        if index >= len(tokens):
            raise ValueError("unexpected end")
        item = tokens[index]
        index += 1
        if item == "(":
            result = parse_or()
            if index >= len(tokens) or tokens[index] != ")":
                raise ValueError("missing ')'")
            index += 1
            return result
        if item.upper() in {"AND", "OR", "WITH", ")"}:
            raise ValueError("unexpected operator")
        status = policy.status_of(item)
        if index < len(tokens) and tokens[index].upper() == "WITH":
            index += 2  # the exception narrows obligations; status follows the base licence
        return status

    try:
        status = parse_or()
    except ValueError:
        return LicenseStatus.UNKNOWN
    return status if index == len(tokens) else LicenseStatus.UNKNOWN


# ---------------------------------------------------------------------------
# Allowlist check
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DependencyAllowlist:
    """Approved packages (``"*"`` allows every version) and trusted registries."""

    packages: Mapping[str, frozenset[str]] = field(default_factory=dict)
    registry_prefixes: tuple[str, ...] = ("https://registry.npmjs.org/",)

    def permits(self, package: LockedPackage) -> bool:
        """Whether name and version are approved."""
        versions = self.packages.get(package.name)
        return versions is not None and ("*" in versions or package.version in versions)


def _find_lockfile(bundle: Bundle) -> str | None:
    for name in LOCKFILE_NAMES:
        if name in bundle:
            return name
    return None


# The platform's own packages (SDK and block runtime) are copied into every
# bundle by the builder and the CLI. They are not third-party dependencies, so
# a lockfile could not list them; their files are still scanned like app code.
PLATFORM_VENDOR_DIRS = ("vendor/papaia-studio-sdk/", "vendor/papaia-studio-blocks/")

_LICENCE_NAMES = ("license", "licence", "notice", "copying")


def _licence_of_vetted(path: str, vetted_dirs: set[str]) -> bool:
    """A licence text in the folder of a vetted library: shipped with it, not code."""
    folder, _, name = path.rpartition("/")
    return f"{folder}/" in vetted_dirs and name.lower().split(".", 1)[0] in _LICENCE_NAMES


def bundle_packages(bundle: Bundle) -> tuple[tuple[LockedPackage, ...], str | None, Finding | None]:
    """Packages of the bundle lockfile, its path, and a finding if it is invalid."""
    path = _find_lockfile(bundle)
    if path is None:
        return (), None, None
    text = bundle.text(path)
    try:
        return parse_lockfile(text or ""), path, None
    except LockfileError as exc:
        return (
            (),
            path,
            Finding(Severity.BLOCK, CheckCode.DEPENDENCY_LOCKFILE_INVALID, path, None, str(exc)),
        )


def check_dependencies(
    bundle: Bundle,
    allowlist: DependencyAllowlist | None,
    license_policy: LicensePolicy | None = None,
    *,
    vetted_paths: frozenset[str] = frozenset(),
) -> list[Finding]:
    """Allowlist, source, integrity and licence findings for the bundle lockfile.

    ``vetted_paths`` are unchanged copies of vetted libraries (S3); they are
    identified by hash, so they need no lockfile entry.
    """
    packages, path, invalid = bundle_packages(bundle)
    if invalid is not None:
        return [invalid]
    findings: list[Finding] = []
    if path is None:
        vetted_dirs = {p.rsplit("/", 1)[0] + "/" for p in vetted_paths if "/" in p}
        vendored = any(
            p.startswith(("node_modules/", "vendor/"))
            and p not in vetted_paths
            and not p.startswith(PLATFORM_VENDOR_DIRS)
            and not _licence_of_vetted(p, vetted_dirs)
            for p in bundle.files
        )
        if vendored:
            findings.append(Finding(Severity.WARN, CheckCode.DEPENDENCY_NO_LOCKFILE))
        return findings
    if allowlist is None and packages:
        findings.append(Finding(Severity.INFO, CheckCode.DEPENDENCY_ALLOWLIST_NOT_CONFIGURED, path))
    policy = license_policy or LicensePolicy()
    for package in packages:
        ident = f"{package.name}@{package.version}"
        if allowlist is not None:
            if not allowlist.permits(package):
                findings.append(
                    Finding(Severity.BLOCK, CheckCode.DEPENDENCY_NOT_ALLOWLISTED, path, None, ident)
                )
            if package.resolved is not None and not package.resolved.startswith(
                allowlist.registry_prefixes
            ):
                findings.append(
                    Finding(
                        Severity.BLOCK, CheckCode.DEPENDENCY_UNTRUSTED_SOURCE, path, None, ident
                    )
                )
        if not package.integrity:
            findings.append(
                Finding(Severity.WARN, CheckCode.DEPENDENCY_MISSING_INTEGRITY, path, None, ident)
            )
        status = evaluate_license(package.license, policy)
        if status is LicenseStatus.FORBIDDEN:
            findings.append(Finding(Severity.BLOCK, CheckCode.LICENSE_FORBIDDEN, path, None, ident))
        elif status is LicenseStatus.REVIEW:
            findings.append(Finding(Severity.WARN, CheckCode.LICENSE_REVIEW, path, None, ident))
        elif status is LicenseStatus.UNKNOWN:
            findings.append(Finding(Severity.WARN, CheckCode.LICENSE_UNKNOWN, path, None, ident))
    return findings


# ---------------------------------------------------------------------------
# SBOM
# ---------------------------------------------------------------------------

_INTEGRITY_ALGS = {"sha512": "SHA-512", "sha384": "SHA-384", "sha256": "SHA-256", "sha1": "SHA-1"}


def _hashes(integrity: str | None) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for item in (integrity or "").split():
        alg, _, value = item.partition("-")
        name = _INTEGRITY_ALGS.get(alg.lower())
        if name is None:
            continue
        try:
            result.append({"alg": name, "content": base64.b64decode(value, validate=True).hex()})
        except ValueError:
            continue
    return result


def _licenses(expression: str | None) -> list[dict[str, Any]]:
    if not expression:
        return []
    if re.fullmatch(r"[A-Za-z0-9.\-+]+", expression):
        return [{"license": {"id": expression}}]
    return [{"expression": expression}]


def generate_sbom(
    bundle: Bundle,
    *,
    app_name: str,
    app_version: str,
    packages: Iterable[LockedPackage] | None = None,
) -> dict[str, Any]:
    """CycloneDX 1.5 JSON SBOM for the bundle's vendored packages."""
    items = (
        tuple(sorted(packages, key=_package_key))
        if packages is not None
        else bundle_packages(bundle)[0]
    )
    digest = bundle.digest
    app_ref = f"app:{app_name}@{app_version}"
    components = []
    for package in items:
        component: dict[str, Any] = {
            "type": "library",
            "bom-ref": package.purl,
            "name": package.name,
            "version": package.version,
            "purl": package.purl,
        }
        hashes = _hashes(package.integrity)
        if hashes:
            component["hashes"] = hashes
        licenses = _licenses(package.license)
        if licenses:
            component["licenses"] = licenses
        components.append(component)
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid5(_SBOM_NAMESPACE, digest)}",
        "version": 1,
        "metadata": {
            "tools": {
                "components": [
                    {"type": "application", "name": "papaia-studio-core", "version": __version__}
                ]
            },
            "component": {
                "type": "application",
                "bom-ref": app_ref,
                "name": app_name,
                "version": app_version,
                "hashes": [{"alg": "SHA-256", "content": digest}],
            },
        },
        "components": components,
        "dependencies": [{"ref": app_ref, "dependsOn": [c["bom-ref"] for c in components]}],
    }
