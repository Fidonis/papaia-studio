"""The bundle check pipeline (spec section 12).

``run_checks`` is what both ``papaia-studio check`` (CLI) and the control plane
run before promotion, so an author sees exactly the findings a reviewer will
see. Order: bundle structure and size, manifest (parse + lint + risk), screens
of a block app, vetted library copies (S3), file content scans by type, secrets, fixture personal
data, dependencies and licences, SBOM, capability diff against the previous
release.

Unchanged copies of vetted libraries under ``vendor/<name>@<version>/`` skip
the content scans: they are byte-identical to a reviewed file, and findings
in third-party code would be noise the author cannot act on.

Accessibility hints (axe) need a browser and therefore run in the CLI, not
here.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.checks.block_app import check_block_app
from papaia_studio_core.checks.bundle import Bundle, SizeLimits, check_size
from papaia_studio_core.checks.dependencies import (
    DependencyAllowlist,
    LicensePolicy,
    bundle_packages,
    check_dependencies,
    generate_sbom,
)
from papaia_studio_core.checks.findings import CheckCode, CheckReport, Finding, Severity
from papaia_studio_core.checks.manifest_lint import lint_manifest, parse_bundle_manifest
from papaia_studio_core.checks.patterns import (
    BlobLimits,
    scan_css,
    scan_html,
    scan_javascript,
    scan_text_blobs,
)
from papaia_studio_core.checks.personal_data import is_fixture_path, scan_personal_data
from papaia_studio_core.checks.secrets import is_sensitive_filename, scan_secrets
from papaia_studio_core.checks.store_columns import check_store_columns
from papaia_studio_core.diff import (
    CapabilityDiff,
    ReleaseSnapshot,
    capability_diff,
    hidden_store_data,
)
from papaia_studio_core.manifest import MANIFEST_FILENAME, Manifest
from papaia_studio_core.presets import Preset, load_preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import RiskAssessment
from papaia_studio_core.screens import SCREENS_FILE, reviewed_screen_facts
from papaia_studio_core.vetted import (
    VettedLibrary,
    check_vendor_files,
    load_vetted_libraries,
    vendor_path,
)

__all__ = ["CheckConfig", "run_checks", "snapshot_from_bundle"]

_JS_SUFFIXES = frozenset({".js", ".mjs", ".cjs"})
_HTML_SUFFIXES = frozenset({".html", ".htm", ".svg", ".xhtml"})
_CSS_SUFFIXES = frozenset({".css"})


@dataclass(frozen=True, slots=True)
class CheckConfig:
    """Inputs of the pipeline beyond the bundle. All fields have safe defaults."""

    preset: Preset = field(default_factory=load_preset)
    catalog: CatalogView | None = None
    author: Principal | None = None
    #: The version the diff compares with: the last one that met its requirement.
    previous: ReleaseSnapshot | None = None
    #: Manifest of the version that runs now, when it is another one; its data exists.
    running: Manifest | None = None
    dependency_allowlist: DependencyAllowlist | None = None
    license_policy: LicensePolicy = field(default_factory=LicensePolicy)
    size_limits: SizeLimits = field(default_factory=SizeLimits)
    blob_limits: BlobLimits = field(default_factory=BlobLimits)
    fixture_severity: Severity = Severity.WARN
    allowed_url_prefixes: tuple[str, ...] = ()
    app_version: str = "0.0.0"
    manifest_path: str = MANIFEST_FILENAME
    #: The administration forced the audit-relevant flag for this app (S11).
    force_review: bool = False
    vetted_libraries: tuple[VettedLibrary, ...] = field(default_factory=load_vetted_libraries)


def snapshot_from_bundle(bundle: Bundle, manifest: Manifest) -> ReleaseSnapshot:
    """Release snapshot for the capability diff: prompts, dependencies and screen facts."""
    prompts = {
        path: hashlib.sha256(bundle.files[path]).hexdigest()
        for path in manifest.spec.llm.system_prompts
        if path in bundle
    }
    packages, _, _ = bundle_packages(bundle)
    dependencies = {p.name: f"{p.version} {p.integrity or ''}".strip() for p in packages}
    return ReleaseSnapshot(
        manifest=manifest,
        prompt_digests=prompts,
        dependencies=dependencies,
        bundle_digest=bundle.digest,
        screen_facts=reviewed_screen_facts(bundle.files.get(SCREENS_FILE)),
    )


def _add_vetted_components(
    sbom: dict[str, Any], vetted: frozenset[str], libraries: tuple[VettedLibrary, ...]
) -> None:
    """List vendored vetted libraries in the SBOM (supply-chain transparency)."""
    present = sorted(
        {
            library.folder: library
            for library in libraries
            for item in library.files
            if vendor_path(library, item) in vetted
        }.items()
    )
    if not present:
        return
    components: list[dict[str, Any]] = sbom["components"]
    depends: list[str] = sbom["dependencies"][0]["dependsOn"]
    for folder, library in present:
        ref = f"pkg:npm/{library.name.replace('@', '%40')}@{library.version}"
        components.append(
            {
                "type": "library",
                "bom-ref": ref,
                "name": library.name,
                "version": library.version,
                "purl": ref,
                "licenses": [{"license": {"id": library.license}}],
                "hashes": [
                    {"alg": "SHA-384", "content": item.sha384}
                    for item in library.files
                    if vendor_path(library, item) in vetted
                ],
                "properties": [{"name": "papaia-studio:vetted", "value": folder}],
            }
        )
        depends.append(ref)


def _scan_file(
    path: str, text: str, manifest: Manifest | None, config: CheckConfig
) -> list[Finding]:
    suffix = PurePosixPath(path).suffix.lower()
    allowed = config.allowed_url_prefixes
    findings: list[Finding] = []
    if suffix in _JS_SUFFIXES:
        findings.extend(scan_javascript(text, path, allowed_url_prefixes=allowed))
    elif suffix in _HTML_SUFFIXES:
        findings.extend(scan_html(text, path, allowed_url_prefixes=allowed))
    elif suffix in _CSS_SUFFIXES:
        findings.extend(scan_css(text, path, allowed_url_prefixes=allowed))
    findings.extend(scan_text_blobs(text, path, config.blob_limits))
    findings.extend(scan_secrets(text, path))
    expectations = manifest.spec.tests.expectations if manifest is not None else ()
    if is_fixture_path(path, expectations):
        findings.extend(scan_personal_data(text, path, config.fixture_severity))
    return findings


def run_checks(bundle: Bundle, config: CheckConfig | None = None) -> CheckReport:
    """Run the whole pipeline and return a :class:`CheckReport`."""
    config = config or CheckConfig()
    findings: list[Finding] = list(bundle.load_findings)
    findings.extend(check_size(bundle, config.size_limits))

    manifest, manifest_findings = parse_bundle_manifest(bundle, config.manifest_path)
    findings.extend(manifest_findings)
    risk: RiskAssessment | None = None
    if manifest is not None:
        lint_findings, risk = lint_manifest(
            manifest,
            bundle,
            config.preset,
            catalog=config.catalog,
            author=config.author,
            path=config.manifest_path,
        )
        findings.extend(lint_findings)

    findings.extend(check_block_app(bundle, manifest, config.manifest_path))
    findings.extend(check_store_columns(manifest, config.manifest_path))

    vendor_findings, vetted = check_vendor_files(bundle.files, config.vetted_libraries)
    findings.extend(vendor_findings)
    for path in sorted(bundle.files):
        if is_sensitive_filename(path):
            findings.append(Finding(Severity.BLOCK, CheckCode.SECRET_SENSITIVE_FILE, path))
        if path in vetted:
            continue
        if path.lower().endswith(".wasm"):
            findings.append(Finding(Severity.WARN, CheckCode.JS_WASM, path))
        text = bundle.text(path)
        if text is None or len(bundle.files[path]) > config.size_limits.max_file_bytes:
            continue
        findings.extend(_scan_file(path, text, manifest, config))

    findings.extend(
        check_dependencies(
            bundle, config.dependency_allowlist, config.license_policy, vetted_paths=vetted
        )
    )
    packages, _, _ = bundle_packages(bundle)
    app_name = manifest.metadata.slug if manifest is not None else "unknown"
    sbom = generate_sbom(
        bundle, app_name=app_name, app_version=config.app_version, packages=packages
    )
    _add_vetted_components(sbom, vetted, config.vetted_libraries)

    diff: CapabilityDiff | None = None
    if manifest is not None:
        diff = capability_diff(
            config.previous,
            snapshot_from_bundle(bundle, manifest),
            catalog=config.catalog,
            force_review=config.force_review,
        )
        if diff.requires_review:
            findings.append(
                Finding(
                    Severity.INFO,
                    CheckCode.DIFF_REVIEW_REQUIRED,
                    config.manifest_path,
                    None,
                    diff.max_tier.value,
                )
            )
        for change in diff.changes:
            findings.append(
                Finding(
                    Severity.INFO,
                    CheckCode.DIFF_CHANGE,
                    config.manifest_path,
                    None,
                    f"{change.kind.value} {change.op.value} {change.subject} [{change.tier.value}]",
                )
            )
        previous_manifest = config.running or (
            config.previous.manifest if config.previous is not None else None
        )
        findings.extend(
            Finding(Severity.WARN, CheckCode.STORE_DATA_HIDDEN, config.manifest_path, None, column)
            for column in hidden_store_data(previous_manifest, manifest)
        )

    return CheckReport.build(findings, sbom=sbom, risk=risk, diff=diff, bundle_digest=bundle.digest)
