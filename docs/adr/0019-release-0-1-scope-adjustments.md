---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §7, §11, §13, §14; requirements catalog; ADR-0017, ADR-0018; internal security review 2026-11
informed: maintainers of every component, operators of pilot deployments
---

# Release 0.1 scope adjustments after the internal security review

## Context and problem statement

The internal security review of November 2026 (see
[review-2026-11.md](../security/review-2026-11.md)) compared the code with the
requirements catalog. Several requirements are marked MUST with release `0.1`
but are not implemented. The documentation (roadmap, security model, GDPR
mapping, monitoring guide) described them as present. Shipping 0.1 with those
claims would mislead operators, data protection officers and works councils
who rely on the documents.

Which requirements stay in 0.1, which move, and what do operators do in the
meantime?

## Decision drivers

- Documentation must describe what the code does; a compliance kit that
  claims missing controls is worse than one that names the gap.
- No security-relevant control may be silently weakened: every deferred item
  needs a stated interim measure.
- The pilot scope of 0.1 (inventory, kill switch, sandboxed runner, one real
  data path) must remain deliverable.

## Considered options

1. Implement every missing MUST before tagging 0.1.
2. Move the missing MUSTs to 0.2, document interim measures, and correct the
   documents.
3. Tag 0.1 unchanged and fix the documents later.

## Decision outcome

Chosen option: **2**. Option 1 delays the pilot by several months for items
that have adequate operational workarounds; option 3 is ruled out by the first
driver.

### Requirements moved to release 0.2

| ID | Requirement | State in 0.1 | Interim measure for operators |
|---|---|---|---|
| OPS-02 | Maintenance mode | Not implemented. | Use the tenant kill switch (stops all apps within seconds) and a maintenance page at the reverse proxy. |
| DAT-07 (part) | Circuit breakers per backend | Rate limits per user, app, tool and backend are implemented; circuit breakers are not. | Backend time-outs are enforced; use the connector kill switch for a failing backend. |
| VER-03 (part) | Signed releases | Releases are immutable and addressed by content digest (bundle, manifest, provenance); there is no signature. | Restrict write access to the control-plane database; the governance trail records every promotion with its digest. |
| LOG-02 (part) | 90-day retention, then aggregation, of the access log | The gateway emits the pseudonymous access log as events; it keeps no copy. | Retention and aggregation are configured in the operator's SIEM or log store. The works-council template states this. |
| LOG-04 (part) | Break-glass for the access log | Break-glass re-identification exists for governance-trail actors (encrypted mapping). Access-log pseudonyms are a keyed HMAC without a stored mapping. | Re-identification requires the pseudonym key and a candidate list, under the four-eyes procedure of the framework agreement. |
| OPS-05 (part) | Prometheus metrics | JSON logs with a request id and health endpoints are implemented (this review). No `/metrics` endpoint. | Alert on health endpoints and on the JSON logs. |

Every other 0.1 requirement keeps its release. The review also closed one gap
that previously had no owner: the gateway now reports daily per-app usage to
the control plane, so the inactivity and k-anonymous usage features work.

### Contract additions from the review

The fixes add to the interfaces of the specification; none removes a guarantee.

- **Principal assertions** carry the JOSE header `typ: ty-principal+jwt`. The control plane
  accepts no other `typ` and rejects tokens with `act`, `ty_scope`, `ty_app` or `ty_ver`, so a
  downstream STS token can never pass as a principal assertion.
- **Connector audiences** are unique per tenant and may not be the control-plane audience, the
  gateway issuer or a reserved name.
- **Tool weakening** (lower data class, wider access or fewer required groups) is
  stored as `pending_change` and takes effect only after
  `POST /api/v1/connectors/{name}/tools/{tool}:approve-change` by a data owner other than the
  proposer (four eyes, threat model A23).
- **Catalog redaction**: connector URLs and token-exchange configuration, view definitions, LLM
  backends and drift reports are returned only to the roles that manage them; other users see the
  builder view filtered by `required_groups`. Commits and files of an app are visible to owners,
  compliance readers and inventory admins; other users only see the commit of the release they can
  run.
- **Freeze reasons** are stored per app (`freeze_reasons`); recertification and handover lift only
  their own reason, an administrator's unfreeze lifts all.
- **App-host documents** require `Sec-Fetch-Dest: iframe` and carry a CSP `sandbox` directive.
- **App-host credential**: the app-host has its own internal secret or client certificate, which
  opens only `GET /internal/v1/killswitch/releases`.
- **Schema changes**: control-plane migrations `0002_freeze_reasons` and `0003_tool_pending_change`;
  gateway migration 2 (`gateway.app_usage`).

### Waivers

- ~~**Coverage of the control plane.** Spec §14 asks for at least 85 % line and
  branch coverage for core, gateway and control plane. Core and gateway meet
  it and CI now enforces it. The control plane is at 66 %; CI enforces a floor
  of 65 % (`scripts/coverage-floor.sh`) that is raised with every improvement
  and must reach 85 % before 1.0.~~ Closed by ADR-0023: the control plane
  measures 86 % and its floor is 85 %. Part of the earlier gap was a
  measurement error: SQLAlchemy's asyncio layer runs ORM code in greenlets,
  which coverage did not trace until `concurrency = ["greenlet", "thread"]`
  was set in `pyproject.toml`.

### Consequences

- Good: documents and code agree; the gaps are listed in one place.
- Good: CI fails when coverage falls, instead of reporting it only.
- Bad: pilot operators must configure SIEM retention and maintenance pages
  themselves.
- Neutral: ADR-0018 keeps its list of integration gaps; this ADR covers only
  requirement scope.

### Confirmation

The `Release` column of the requirements catalog shows `0.1 / 0.2` for the
partially delivered items and `0.2` for OPS-02. The roadmap, security model,
GDPR mapping and monitoring guide refer to this ADR where they mention a
deferred control.
