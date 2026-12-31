"""Finding and report types of the check pipeline (spec section 12)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from papaia_studio_core.diff import CapabilityDiff
    from papaia_studio_core.risk import RiskAssessment

__all__ = ["CheckCode", "CheckReport", "Finding", "Severity"]


class Severity(StrEnum):
    """``block`` prevents promotion; ``warn`` needs attention; ``info`` is advisory."""

    INFO = "info"
    WARN = "warn"
    BLOCK = "block"

    @property
    def rank(self) -> int:
        """0 = info, 1 = warn, 2 = block."""
        return {Severity.INFO: 0, Severity.WARN: 1, Severity.BLOCK: 2}[self]


class CheckCode(StrEnum):
    """Every finding code the pipeline can emit. Values are stable."""

    # bundle structure and size
    BUNDLE_INVALID_PATH = "bundle.invalid_path"
    BUNDLE_SYMLINK = "bundle.symlink"
    SIZE_FILE_TOO_LARGE = "size.file_too_large"
    SIZE_BUNDLE_TOO_LARGE = "size.bundle_too_large"
    SIZE_TOO_MANY_FILES = "size.too_many_files"
    # manifest
    MANIFEST_MISSING = "manifest.missing"
    MANIFEST_INVALID = "manifest.invalid"
    MANIFEST_PURPOSE_MISSING = "manifest.purpose_missing"
    MANIFEST_RETENTION_MISSING = "manifest.retention_missing"
    MANIFEST_TESTGROUP_TOO_LARGE = "manifest.testgroup_too_large"
    MANIFEST_OVERBROAD_TOOLS = "manifest.overbroad_tools"
    MANIFEST_DELETE_UNCONSTRAINED = "manifest.delete_unconstrained"
    MANIFEST_WRITE_UNCONSTRAINED = "manifest.write_unconstrained"
    MANIFEST_ENTRY_MISSING = "manifest.entry_missing"
    MANIFEST_PROMPT_MISSING = "manifest.prompt_missing"
    MANIFEST_EXPECTATIONS_MISSING = "manifest.expectations_missing"
    MANIFEST_REPORT_RELEVANT_WITHOUT_TESTS = "manifest.report_relevant_without_tests"
    MANIFEST_EMPLOYEE_DATA_NOT_AGGREGATED = "manifest.employee_data_not_aggregated"
    MANIFEST_PURPOSE_FORBIDDEN = "manifest.purpose_forbidden"
    MANIFEST_LEGACY_PASSTHROUGH_FORBIDDEN = "manifest.legacy_passthrough_forbidden"
    MANIFEST_UNKNOWN_RESOURCE = "manifest.unknown_resource"
    MANIFEST_LLM_ROUTE_UNAVAILABLE = "manifest.llm_route_unavailable"
    MANIFEST_CONSTRAINT_UNKNOWN_ARGUMENT = "manifest.constraint_unknown_argument"
    MANIFEST_OFFLINE_CLASS_TOO_HIGH = "manifest.offline_class_too_high"
    MANIFEST_MEDIA_CLASS_MISSING = "manifest.media_class_missing"
    MANIFEST_ASSISTANT_CLASS_TOO_HIGH = "manifest.assistant_class_too_high"
    MANIFEST_ASSISTANT_PERSONAL_DATA = "manifest.assistant_personal_data"
    MANIFEST_ASSISTANT_NO_EXAMPLES = "manifest.assistant_no_examples"
    MANIFEST_ASSISTANT_SUMMARY_CLASS = "manifest.assistant_summary_class"
    RISK_TIER = "risk.tier"
    RISK_TIER_BLOCKED = "risk.tier_blocked"
    DIFF_REVIEW_REQUIRED = "diff.review_required"
    DIFF_CHANGE = "diff.change"
    #: A column of an app table would no longer be visible (STU-09-A3).
    STORE_DATA_HIDDEN = "store.data_hidden"
    #: A shared block app uses a table that only its owners reach (ADR-0093).
    STORE_UNREACHABLE = "store.unreachable"
    #: A column reads like personal data but is neither marked nor declared (usability review).
    STORE_PERSONAL_UNDECLARED = "store.personal_undeclared"
    # block apps (app.screens.json)
    SCREENS_INVALID = "screens.invalid"
    SCREENS_DISPLAY_PERMISSION = "screens.display_permission"
    SCREENS_DISPLAY_EMPTY = "screens.display_empty"
    # JavaScript
    JS_EVAL = "js.eval"
    JS_FUNCTION_CONSTRUCTOR = "js.function_constructor"
    JS_DYNAMIC_IMPORT = "js.dynamic_import"
    JS_DOCUMENT_DOMAIN = "js.document_domain"
    JS_SERVICE_WORKER = "js.service_worker"
    JS_STRING_TIMER = "js.string_timer"
    JS_NETWORK_API = "js.network_api"
    JS_BROWSER_STORAGE = "js.browser_storage"
    JS_WASM = "js.wasm"
    JS_WINDOW_OPEN = "js.window_open"
    JS_REALM_ACCESS = "js.realm_access"
    JS_DYNAMIC_GLOBAL = "js.dynamic_global"
    JS_OBFUSCATION = "js.obfuscation"
    JS_PRINT = "js.print"
    JS_NAVIGATION = "js.navigation"
    JS_INNER_HTML = "js.inner_html"
    # HTML
    HTML_INLINE_SCRIPT = "html.inline_script"
    HTML_INLINE_HANDLER = "html.inline_handler"
    HTML_JAVASCRIPT_URL = "html.javascript_url"
    HTML_FORM_EXTERNAL_ACTION = "html.form_external_action"
    HTML_PASSWORD_INPUT = "html.password_input"  # noqa: S105 - identifier, not a credential
    HTML_LOGIN_FORM = "html.login_form"
    HTML_META_REFRESH = "html.meta_refresh"
    HTML_BASE_TAG = "html.base_tag"
    HTML_EMBEDDED_FRAME = "html.embedded_frame"
    HTML_LINK_TARGET = "html.link_target"
    # URLs and blobs
    URL_EXTERNAL = "url.external"
    URL_EXTERNAL_LINK = "url.external_link"
    BLOB_BASE64 = "blob.base64"
    BLOB_BASE64_LARGE = "blob.base64_large"
    # secrets
    SECRET_PATTERN = "secret.pattern"  # noqa: S105 - identifier, not a credential
    SECRET_ASSIGNMENT = "secret.assignment"  # noqa: S105 - identifier, not a credential
    SECRET_HIGH_ENTROPY = "secret.high_entropy"  # noqa: S105 - identifier, not a credential
    SECRET_URL_CREDENTIALS = "secret.url_credentials"  # noqa: S105 - identifier, not a credential
    SECRET_SENSITIVE_FILE = "secret.sensitive_file"  # noqa: S105 - identifier, not a credential
    # personal data in fixtures
    FIXTURE_EMAIL = "fixture.email"
    FIXTURE_IBAN = "fixture.iban"
    FIXTURE_PHONE = "fixture.phone"
    FIXTURE_BIRTHDATE = "fixture.birthdate"
    # dependencies and licenses
    DEPENDENCY_NO_LOCKFILE = "dependency.no_lockfile"
    DEPENDENCY_LOCKFILE_INVALID = "dependency.lockfile_invalid"
    DEPENDENCY_NOT_ALLOWLISTED = "dependency.not_allowlisted"
    DEPENDENCY_UNTRUSTED_SOURCE = "dependency.untrusted_source"
    DEPENDENCY_MISSING_INTEGRITY = "dependency.missing_integrity"
    DEPENDENCY_ALLOWLIST_NOT_CONFIGURED = "dependency.allowlist_not_configured"
    DEPENDENCY_VETTED_LIBRARY = "dependency.vetted_library"
    DEPENDENCY_VETTED_HASH_MISMATCH = "dependency.vetted_hash_mismatch"
    LICENSE_FORBIDDEN = "license.forbidden"
    LICENSE_REVIEW = "license.review"
    LICENSE_UNKNOWN = "license.unknown"
    # bundle import (M5)
    IMPORT_MANIFEST_GENERATED = "import.manifest_generated"
    IMPORT_SINGLE_HTML = "import.single_html"
    IMPORT_DROPPED = "import.dropped"

    @property
    def message_key(self) -> str:
        """Key into :mod:`papaia_studio_core.messages`."""
        return f"check.{self.value}"


@dataclass(frozen=True, slots=True)
class Finding:
    """One finding.

    ``detail`` is optional, author-facing context such as an external host
    or a dependency name. It never contains secret values or personal data
    found in fixtures; those are only located by file and line.
    """

    severity: Severity
    code: CheckCode
    file: str | None = None
    line: int | None = None
    detail: str | None = None

    @property
    def message_key(self) -> str:
        """Key of the plain-language message for this finding."""
        return self.code.message_key

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form (used by CLI, builder and control plane)."""
        return {
            "severity": self.severity.value,
            "code": self.code.value,
            "file": self.file,
            "line": self.line,
            "message_key": self.message_key,
            "detail": self.detail,
        }


def _sort_key(finding: Finding) -> tuple[int, str, int, str, str]:
    return (
        -finding.severity.rank,
        finding.file or "",
        finding.line or 0,
        finding.code.value,
        finding.detail or "",
    )


@dataclass(frozen=True, slots=True)
class CheckReport:
    """Result of the check pipeline. ``blocked`` prevents promotion."""

    findings: tuple[Finding, ...]
    sbom: Mapping[str, Any] | None = None
    risk: RiskAssessment | None = None
    diff: CapabilityDiff | None = None
    bundle_digest: str | None = None

    @classmethod
    def build(cls, findings: Iterable[Finding], **kwargs: Any) -> CheckReport:
        """De-duplicate and sort findings (block first, then by location)."""
        return cls(tuple(sorted(set(findings), key=_sort_key)), **kwargs)

    @property
    def blocked(self) -> bool:
        """True when any finding blocks promotion."""
        return any(f.severity is Severity.BLOCK for f in self.findings)

    def by_severity(self, severity: Severity) -> tuple[Finding, ...]:
        """Findings of one severity."""
        return tuple(f for f in self.findings if f.severity is severity)

    def codes(self) -> frozenset[CheckCode]:
        """All codes present."""
        return frozenset(f.code for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable summary (SBOM is included when generated)."""
        return {
            "blocked": self.blocked,
            "bundle_digest": self.bundle_digest,
            "counts": {s.value: len(self.by_severity(s)) for s in Severity},
            "risk_tier": self.risk.tier.value if self.risk is not None else None,
            "review_required": self.diff.requires_review if self.diff is not None else None,
            "findings": [f.to_dict() for f in self.findings],
            "sbom": dict(self.sbom) if self.sbom is not None else None,
        }
