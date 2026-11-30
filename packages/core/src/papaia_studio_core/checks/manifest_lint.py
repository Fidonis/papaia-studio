"""Semantic manifest lint (spec section 12: schema, over-broad scopes, missing
purpose/retention), plus the governance rules that need the preset, the
catalog or the bundle contents and therefore cannot live in the models.
"""

from __future__ import annotations

from papaia_studio_core.catalog import AuthMode, CatalogView
from papaia_studio_core.checks.bundle import Bundle
from papaia_studio_core.checks.findings import CheckCode, Finding, Severity
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import (
    MANIFEST_FILENAME,
    Access,
    LlmPermission,
    Manifest,
    ManifestError,
    MediaPermission,
    Reach,
    ToolPermission,
    load_manifest,
)
from papaia_studio_core.policy import route_llm
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import RiskAssessment, RiskTier, WorksCouncilRoute, classify
from papaia_studio_core.scopes import Scope, ScopeKind, format_scope, scopes_from_manifest

__all__ = [
    "ASSISTANT_SUMMARY_MAX_CLASS",
    "OVERBROAD_TOOL_COUNT",
    "lint_manifest",
    "parse_bundle_manifest",
]

#: More tools than this in one permission entry is flagged as over-broad.
OVERBROAD_TOOL_COUNT = 10


def parse_bundle_manifest(
    bundle: Bundle, path: str = MANIFEST_FILENAME
) -> tuple[Manifest | None, list[Finding]]:
    """Load the manifest from the bundle; problems become located findings."""
    text = bundle.text(path)
    if text is None:
        return None, [Finding(Severity.BLOCK, CheckCode.MANIFEST_MISSING, path)]
    try:
        return load_manifest(text), []
    except ManifestError as exc:
        return None, [
            Finding(
                Severity.BLOCK,
                CheckCode.MANIFEST_INVALID,
                path,
                issue.line,
                f"{'.'.join(str(p) for p in issue.loc) or '<root>'}: {issue.message}",
            )
            for issue in exc.issues
        ]


def lint_manifest(  # noqa: PLR0912 - one branch per lint rule
    manifest: Manifest,
    bundle: Bundle,
    preset: Preset,
    *,
    catalog: CatalogView | None = None,
    author: Principal | None = None,
    path: str = MANIFEST_FILENAME,
) -> tuple[list[Finding], RiskAssessment]:
    """Lint a parsed manifest. Returns findings and the risk assessment.

    Without a catalog every tool and view is of unknown class (treated as
    the highest), which errs towards requiring purpose and review.
    Without an author, an anonymous principal without groups is assumed.
    """
    effective_catalog = catalog or CatalogView()
    effective_author = author or Principal(sub="anonymous", tenant="lint")
    risk = classify(manifest, effective_catalog, effective_author, preset=preset)
    findings: list[Finding] = [
        Finding(Severity.INFO, CheckCode.RISK_TIER, path, None, risk.tier.value)
    ]

    def add(severity: Severity, code: CheckCode, detail: str | None = None) -> None:
        findings.append(Finding(severity, code, path, None, detail))

    if risk.tier >= RiskTier.T and manifest.metadata.purpose is None:
        add(Severity.BLOCK, CheckCode.MANIFEST_PURPOSE_MISSING)
    if manifest.holds_personal_data and manifest.metadata.retention_days is None:
        add(Severity.BLOCK, CheckCode.MANIFEST_RETENTION_MISSING)
    visibility = manifest.spec.visibility
    if visibility.reach is Reach.TESTGROUP and len(visibility.users) > preset.testgroup_max:
        add(Severity.BLOCK, CheckCode.MANIFEST_TESTGROUP_TOO_LARGE, str(preset.testgroup_max))
    if risk.works_council is WorksCouncilRoute.FORBIDDEN:
        add(
            Severity.BLOCK, CheckCode.MANIFEST_PURPOSE_FORBIDDEN, manifest.metadata.purpose_category
        )
    if preset.tier_blocked(risk.tier):
        # Profiles adapt the review effort; a profile without the people for
        # critical reviews (``small``) blocks critical apps instead (M9).
        add(Severity.BLOCK, CheckCode.RISK_TIER_BLOCKED, risk.tier.value)
    findings.extend(_device_findings(manifest, preset, path))
    findings.extend(_assistant_findings(manifest, effective_catalog, preset, path))

    for permission in manifest.permissions_of(ToolPermission):
        if len(permission.tools) > OVERBROAD_TOOL_COUNT:
            add(Severity.WARN, CheckCode.MANIFEST_OVERBROAD_TOOLS, permission.connector)
        if permission.access is Access.DELETE and not permission.constraints:
            add(Severity.WARN, CheckCode.MANIFEST_DELETE_UNCONSTRAINED, permission.connector)
        elif permission.access is Access.WRITE and not permission.constraints:
            add(Severity.INFO, CheckCode.MANIFEST_WRITE_UNCONSTRAINED, permission.connector)

    if manifest.spec.entry not in bundle:
        add(Severity.BLOCK, CheckCode.MANIFEST_ENTRY_MISSING, manifest.spec.entry)
    for prompt in manifest.spec.llm.system_prompts:
        if prompt not in bundle:
            add(Severity.BLOCK, CheckCode.MANIFEST_PROMPT_MISSING, prompt)
    for table in manifest.spec.tests.expectations:
        if table not in bundle:
            add(Severity.WARN, CheckCode.MANIFEST_EXPECTATIONS_MISSING, table)
    if manifest.metadata.report_relevant and not manifest.spec.tests.expectations:
        add(Severity.WARN, CheckCode.MANIFEST_REPORT_RELEVANT_WITHOUT_TESTS)

    if catalog is not None:
        findings.extend(_catalog_findings(manifest, catalog, preset, path, risk))
    return findings, risk


def _device_findings(manifest: Manifest, preset: Preset, path: str) -> list[Finding]:
    """Media and offline declarations (S6, C2, ADR-0042)."""
    findings: list[Finding] = []
    for permission in manifest.permissions_of(MediaPermission):
        if permission.class_ is None:
            findings.append(Finding(Severity.BLOCK, CheckCode.MANIFEST_MEDIA_CLASS_MISSING, path))
    if manifest.spec.offline is not None:
        tables = {t.name: t for t in manifest.spec.store.tables}
        for name in manifest.spec.offline.tables:
            table = tables.get(name)
            if table is not None and table.effective_class > preset.offline_max_class:
                findings.append(
                    Finding(
                        Severity.BLOCK, CheckCode.MANIFEST_OFFLINE_CLASS_TOO_HIGH, path, None, name
                    )
                )
    return findings


#: Highest class a column of a group summary may have (ADR-0072): the summary
#: also reaches members of a group room who may not see the rows.
ASSISTANT_SUMMARY_MAX_CLASS = DataClass.INTERNAL


def _assistant_findings(
    manifest: Manifest, catalog: CatalogView, preset: Preset, path: str
) -> list[Finding]:
    """Queries offered to assistants (ADR-0072).

    The class of an answer is decided at check time, not only at runtime: a
    query above the preset's ``assistant_max_class`` cannot be released.
    Without a catalog a view query is of unknown, i.e. the highest, class.
    """
    findings: list[Finding] = []
    for query in manifest.assistant_queries:
        data_class = catalog.assistant_query_class(query.name, manifest)
        if data_class > preset.assistant_max_class:
            findings.append(
                Finding(
                    Severity.BLOCK,
                    CheckCode.MANIFEST_ASSISTANT_CLASS_TOO_HIGH,
                    path,
                    None,
                    f"{query.name}: {data_class.value}",
                )
            )
        elif data_class >= DataClass.PERSONAL:
            code = CheckCode.MANIFEST_ASSISTANT_PERSONAL_DATA
            findings.append(Finding(Severity.WARN, code, path, None, query.name))
        if not query.examples.de and not query.examples.en:
            code = CheckCode.MANIFEST_ASSISTANT_NO_EXAMPLES
            findings.append(Finding(Severity.WARN, code, path, None, query.name))
        summary = query.group_summary
        for column in summary.columns if summary is not None else ():
            column_class = (
                data_class
                if query.source.view is not None
                else manifest.summary_column_class(query, column) or DataClass.highest()
            )
            if column_class > ASSISTANT_SUMMARY_MAX_CLASS:
                code = CheckCode.MANIFEST_ASSISTANT_SUMMARY_CLASS
                detail = f"{query.name}.{column}: {column_class.value}"
                findings.append(Finding(Severity.BLOCK, code, path, None, detail))
    return findings


def _catalog_findings(
    manifest: Manifest, catalog: CatalogView, preset: Preset, path: str, risk: RiskAssessment
) -> list[Finding]:
    findings: list[Finding] = []
    for scope in sorted(scopes_from_manifest(manifest)):
        detail = format_scope(scope)
        if scope.kind is ScopeKind.TOOL:
            entry = catalog.tool(scope)
            if entry is None:
                findings.append(
                    Finding(Severity.WARN, CheckCode.MANIFEST_UNKNOWN_RESOURCE, path, None, detail)
                )
                continue
            if entry.data_class is DataClass.EMPLOYEE and preset.employee_data_views_only:
                findings.append(
                    Finding(
                        Severity.BLOCK,
                        CheckCode.MANIFEST_EMPLOYEE_DATA_NOT_AGGREGATED,
                        path,
                        None,
                        detail,
                    )
                )
            connector = catalog.connector_for(scope)
            if (
                connector is not None
                and connector.auth_mode is AuthMode.LEGACY_PASSTHROUGH
                and entry.data_class >= DataClass.PERSONAL
            ):
                findings.append(
                    Finding(
                        Severity.BLOCK,
                        CheckCode.MANIFEST_LEGACY_PASSTHROUGH_FORBIDDEN,
                        path,
                        None,
                        detail,
                    )
                )
        elif scope.kind is ScopeKind.VIEW:
            view = catalog.views.get(scope.resource)
            if view is None:
                findings.append(
                    Finding(Severity.WARN, CheckCode.MANIFEST_UNKNOWN_RESOURCE, path, None, detail)
                )
            elif view.data_class is DataClass.EMPLOYEE and not view.aggregating:
                findings.append(
                    Finding(
                        Severity.BLOCK,
                        CheckCode.MANIFEST_EMPLOYEE_DATA_NOT_AGGREGATED,
                        path,
                        None,
                        detail,
                    )
                )
    findings.extend(_constraint_key_findings(manifest, catalog, path))
    for permission in manifest.permissions_of(LlmPermission):
        data_class = risk.data_class if permission.with_data else DataClass.PUBLIC
        for alias in permission.models:
            model = catalog.llm_models.get(alias)
            route = route_llm([model] if model is not None else [], data_class, preset)
            if route.model is None:
                findings.append(
                    Finding(
                        Severity.WARN, CheckCode.MANIFEST_LLM_ROUTE_UNAVAILABLE, path, None, alias
                    )
                )
    return findings


def _constraint_key_findings(manifest: Manifest, catalog: CatalogView, path: str) -> list[Finding]:
    """Constraint keys must name arguments of the pinned tool schema.

    Otherwise a typo silently constrains nothing (ADR-0009). Tools whose
    schema is unknown to the catalog are skipped.
    """
    findings: list[Finding] = []
    for tool_permission in manifest.permissions_of(ToolPermission):
        for tool_name in tool_permission.tools:
            entry = catalog.tool(
                Scope.tool(tool_permission.connector, tool_name, tool_permission.access)
            )
            if entry is None or entry.input_properties is None:
                continue
            findings.extend(
                Finding(
                    Severity.BLOCK,
                    CheckCode.MANIFEST_CONSTRAINT_UNKNOWN_ARGUMENT,
                    path,
                    None,
                    f"{tool_permission.connector}/{tool_name}: {key}",
                )
                for key in tool_permission.constraints
                if key.split(".", 1)[0] not in entry.input_properties
            )
    return findings
