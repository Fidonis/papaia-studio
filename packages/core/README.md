# papaia-studio-core

Pure governance library for papaia Studio: manifest model, scopes, data classes, qualification, presets,
risk tiers, effective-rights evaluation, capability diff, separation of duties, the static check
pipeline, the governance trail hash chain and pseudonymisation.

Import package: `papaia_studio_core`. Python 3.12+. Dependencies: `pydantic` 2 and `PyYAML`.
See the [specification](../../docs/architecture/spec.md) and
[ADR-0011](../../docs/adr/0011-core-domain-model-refinements.md) for refinements of the spec.

## Design rules

- **No I/O, no clock, no randomness.** Every function receives what it needs (catalog view, preset,
  `now`, release digest). The control plane, gateway, CLI and builder MCP server all call the same
  code, so "check locally" equals "check on the server".
- **Fail closed.** Unknown data classes, unknown resources and malformed scopes map to the most
  sensitive interpretation or to a deny.
- **Immutable values.** Models are frozen pydantic models or frozen dataclasses.
- **No resource names in messages.** Denials and findings carry stable codes; user-facing text comes
  from `papaia_studio_core.messages` (English and German) and never interpolates resource names.

## Public API

Names listed here are stable within a minor version. Each module also defines `__all__`; names
starting with `_` are internal.

| Module | Stable names |
|---|---|
| `papaia_studio_core.classes` | `DataClass` (ordered by sensitivity; ordering against other types raises `TypeError`), `parse_data_class` (unknown → highest), `max_class` |
| `papaia_studio_core.manifest` | `load_manifest`, `manifest_from_mapping`, `Manifest`, `Metadata`, `Spec`, `Visibility`, `Reach`, `Access`, `Criticality`, `ToolPermission`, `ViewPermission`, `LlmPermission`, `StorePermission`, `ExportPermission`, `EgressPermission`, `Permission`, `ArgumentConstraint`, `ParamBinding`, `StoreSpec`, `StoreTable`, `StoreColumn`, `ColumnType`, `ExportFormat`, `EgressChannel`, `LlmSpec`, `TestsSpec`, `ManifestError`, `ManifestIssue`, `manifest_json_schema`, `render_manifest_json_schema`, `API_VERSION`, `MANIFEST_FILENAME`, `MANIFEST_SCHEMA_ID` |
| `papaia_studio_core.scopes` | `Scope`, `ScopeKind`, `ScopeError`, `parse_scope`, `format_scope`, `parse_scopes`, `format_scopes`, `scopes_from_manifest`, `LLM_DATA_QUALIFIER` |
| `papaia_studio_core.catalog` | `CatalogView`, `ConnectorEntry`, `ToolEntry`, `ViewEntry`, `LlmModelEntry`, `AuthMode`, `LlmLocation` |
| `papaia_studio_core.principal` | `Principal`, `AccountType` |
| `papaia_studio_core.qualification` | `QualificationLevel`, `Evidence`, `EvidenceSource`, `QualificationStatus`, `QualificationState`, `qualification_status`, `AuthorAction`, `AuthorActionKind`, `AuthorContext`, `required_level`, `class_permitted`, `authorize_author_action`, `add_months`, `ATTR_SPECIAL_CATEGORIES`, `ATTR_PROFESSIONAL_SECRET`, `QUIZ_MAX_LEVEL`, `DEFAULT_GRACE_DAYS`, `DEFAULT_REMINDER_DAYS` |
| `papaia_studio_core.presets` | `Preset`, `load_preset`, `parse_preset`, `list_builtin_presets`, `PresetError`, `ExportRule`, `ReviewOverride`, `QualificationPolicy`, `PostReview`, `WorksCouncilPolicy`, `BUILTIN_PRESETS`, `DEFAULT_PRESET`, `MANDATORY_FORBIDDEN_PURPOSES`, `SPEC_K_MIN` |
| `papaia_studio_core.risk` | `classify`, `RiskTier`, `RiskAssessment`, `RiskTrigger`, `TriggerCode`, `ApproverRole`, `ReviewRequirement`, `WorksCouncilRoute`, `DEFAULT_REVIEW_MATRIX`, `class_tier`, `scope_tier`, `max_tier` |
| `papaia_studio_core.decision` | `Decision`, `ReasonCode`, `Obligation`, `ObligationKind` |
| `papaia_studio_core.policy` | `evaluate`, `ReleaseContext`, `CallRequest`, `KillSwitch`, `KillSwitchSet`, `KillLevel`, `route_llm`, `LlmRoute`, `check_constraint`, `evaluate_constraints`, `ConstraintResult` |
| `papaia_studio_core.diff` | `capability_diff`, `CapabilityDiff`, `Change`, `ChangeKind`, `ChangeOp`, `ReleaseSnapshot`, `promotion_decision`, `PromotionDecision` |
| `papaia_studio_core.sod` | `check_separation_of_duties`, `SodContext`, `SodResult`, `SodViolation`, `CommitRef`, `distinct_approvers` |
| `papaia_studio_core.checks` | `run_checks`, `CheckConfig`, `CheckReport`, `Finding`, `CheckCode`, `Severity`, `Bundle`, `SizeLimits`, `BlobLimits`, `snapshot_from_bundle`, `DependencyAllowlist`, `LicensePolicy`, `LicenseStatus`, `LockedPackage`, `parse_lockfile`, `evaluate_license`, `generate_sbom` |
| `papaia_studio_core.messages` | `message`, `message_keys`, `MESSAGES`, `SUPPORTED_LOCALES`, `DEFAULT_LOCALE` |
| `papaia_studio_core.trail` | `canonical_json`, `compute_event_hash`, `chain_events`, `verify_chain`, `ChainedEvent`, `ChainVerification`, `CanonicalJsonError`, `GENESIS_HASH` |
| `papaia_studio_core.pseudonym` | `pseudonymize`, `argument_hash`, `Pseudonymizer`, `MIN_KEY_BYTES` |

The submodules of `papaia_studio_core.checks` (`bundle`, `patterns`, `secrets`, `personal_data`,
`dependencies`, `manifest_lint`, `jslex`) are importable for tests and tooling but are not part of
the stable API.

## Usage

### Load and validate a manifest

```python
from papaia_studio_core.manifest import ManifestError, load_manifest

try:
    manifest = load_manifest(path.read_text(encoding="utf-8"))
except ManifestError as exc:
    for issue in exc.issues:  # loc, message, type, line
        print(issue.line, issue.message)
```

YAML is parsed with aliases and duplicate keys rejected; the size is limited
(`MAX_MANIFEST_BYTES`). Unknown fields are errors.

### Evaluate a gateway call (spec §5.3)

```python
from papaia_studio_core.policy import CallRequest, ReleaseContext, evaluate
from papaia_studio_core.scopes import parse_scope

decision = evaluate(
    principal,
    release,
    catalog,
    CallRequest(parse_scope("tool:paperless/search_documents:read")),
    preset,
    now=now,
    kill_switches=kill_switches,
)
if not decision.permit:
    reason = decision.deny  # ReasonCode, e.g. ReasonCode.USER_FORBIDDEN
```

Rule order: tenant mismatch, kill switch, undeclared scope, unapproved scope (then schema drift),
user rights, author ceiling for unreviewed releases, class policy (with obligations such as
`route_llm_local_only` or `aggregate_min_k`), argument constraints, rate limit. The first failing
rule decides.

### Classify risk and compute the capability diff

```python
from papaia_studio_core.diff import ReleaseSnapshot, capability_diff, promotion_decision
from papaia_studio_core.risk import classify

assessment = classify(manifest, catalog, author, preset=preset)
diff = capability_diff(previous_snapshot, ReleaseSnapshot(manifest=manifest), catalog=catalog)
promotion = promotion_decision(diff, preset, release_digest=digest, report_relevant=False)
```

### Run the check pipeline

```python
from papaia_studio_core.checks import Bundle, CheckConfig, run_checks

report = run_checks(Bundle.from_directory(app_dir), CheckConfig(catalog=catalog, author=author))
report.blocked  # True if any finding has severity "block"
report.to_dict()  # codes, severities, locations, risk tier, SBOM summary
```

Checks: bundle size and paths, manifest schema and lint rules, dangerous JavaScript (`eval`,
`new Function`, dynamic import, service workers, `window.open`), external URLs in JS/CSS/HTML,
password inputs and external form actions, large encoded blobs, secrets, personal data in fixtures,
dependency allowlist, lockfile integrity and source, SPDX licence policy, and a CycloneDX 1.5 SBOM.
The accessibility (axe) check runs in the CLI, which has a browser.

### Trail and pseudonyms

```python
from papaia_studio_core.trail import chain_events, verify_chain
from papaia_studio_core.pseudonym import Pseudonymizer

chain = chain_events(events, prev_hash=anchor)
assert verify_chain(chain, prev_hash=anchor).ok
pseudonym = Pseudonymizer(key, key_id="2026-11").pseudonym(tenant, sub)
```

## Built-in presets

YAML files in `src/papaia_studio_core/presets/`: `midsize` (default), `small`, `association`,
`codetermined`, `strict`, `public_sector`. `parse_preset` enforces the floors no preset can lower
(see [docs/governance/presets.md](../../docs/governance/presets.md)).

## JSON Schema

`src/papaia_studio_core/schema/manifest.v1.json` is generated from the pydantic model:

```sh
uv run --package papaia-studio-core python -m papaia_studio_core.gen_schema          # check for drift
uv run --package papaia-studio-core python -m papaia_studio_core.gen_schema --write  # regenerate
```

A test fails when the committed schema differs from the model.

## Development

```sh
uv run --package papaia-studio-core pytest packages/core/tests --cov=papaia_studio_core
uv run --package papaia-studio-core ruff check packages/core
uv run --package papaia-studio-core mypy packages/core/src packages/core/tests
```

## Licence

MIT. Copyright Fidonis GmbH and contributors.
