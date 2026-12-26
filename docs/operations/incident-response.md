# Incident response

Runbooks for security and data-protection incidents involving papaia Studio. Integrate them into the
organisation's incident management process; deadlines below are legal maximums, not targets.

## Roles

| Role | Responsibility |
|---|---|
| Incident lead (ISO) | Coordinates, decides on kill switch and break-glass |
| `killswitch` holder | Triggers and lifts kill switches |
| Second confirmer | Confirms a kill within 48 h |
| DPO | Assesses personal-data breach, Art. 33/34 GDPR |
| Management | NIS2 reporting decision and accountability |
| Works council | Notified on break-glass; involved per framework agreement |
| App owner and deputy | Technical knowledge of the app; informed unless they are suspects |
| Helpdesk | First contact, triage with the diagnostics view ([helpdesk.md](helpdesk.md)) |

## Kill-switch runbook

**When:** an app, release, owner account, connector, view or scope is suspected of leaking data,
being abused, or causing damage; or a vulnerability makes it unsafe.

1. **Choose the narrowest level** that stops the harm:

   | Situation | Level |
   |---|---|
   | One release misbehaves; previous is fine | `release` |
   | App is malicious or purpose unclear | `app` |
   | Account of a builder is compromised | `owner` (all apps of that owner) |
   | A connector or source system is compromised or leaking | `connector` |
   | One data view is wrong or over-broad | `view` |
   | One capability must stop, the app may continue | `scope` |
   | Platform-wide emergency | `tenant` |

2. **Check the impact preview**: number of affected apps and users (aggregated) and the list of
   apps with criticality `high`. If critical apps are affected, inform their emergency contacts
   immediately; they can use the read-only emergency export (OPS-12).
3. **Trigger** in the console (Administration → Emergency stop): choose the target by name, state a
   reason and type the name to confirm (for `tenant` the identifier of the organisation). Effective in the gateway within
   ≤ 2 seconds; app sessions for the affected context are revoked; users see a plain-language notice,
   on open screens and displays after at most about 12 seconds.
4. **Verify**: open the app as a test user — expect the notice; *Administration > Emergency stop* lists the stop as active.
5. **Second confirmation** by another `killswitch` holder within 48 hours. Unconfirmed kills are
   escalated; they stay active.
6. **Investigate** (below). Use the incident report "which data did app X read or write in period
   Y" (LOG-06).
7. **Lift** only after the cause is fixed: e.g. roll back to a good release, re-pin connector tools,
   correct the view. Lifting requires a reason and is a trail event.

## Investigation

1. Collect the governance trail for the app (versions, approvals, scope changes, owner changes).
2. Collect access-log aggregates and detail entries (writes, denies, egress, LLM-with-data) for the
   period. They are pseudonymous.
3. If identification of an account is necessary: **break-glass** (role `iso_breakglass`) with
   justification and incident reference, limited to the pseudonyms and time window. The DPO and
   works council are notified automatically and review within 72 hours.
4. Preserve evidence: export trail and logs; record trail anchor values.
5. Determine affected data classes and data subjects from the data sheet and store schema.

## Reporting deadlines

| Regime | Trigger | Deadline | Content support in papaia Studio |
|---|---|---|---|
| GDPR Art. 33 | Personal-data breach likely resulting in a risk | Supervisory authority within **72 hours** of awareness | Data sheet, store schema, incident report, records export |
| GDPR Art. 34 | High risk to data subjects | Data subjects without undue delay | Subject search (0.2) |
| NIS2 Art. 23 (via national law) | Significant incident | **Early warning within 24 hours**; incident notification within **72 hours**; final report within **one month** | Timeline from trail; kill-switch events; incident report |
| Regulation (EU) 2024/2847 | Manufacturer becomes aware of an actively exploited vulnerability in its product | 24 h early warning, 72 h notification, final report 14 days after fix | Relevant for organisations shipping papaia Studio in a product |

For vulnerabilities in papaia Studio itself, report privately to the project
(`SECURITY.md`); the project publishes advisories and supports integrators' deadlines
([cra-and-product-liability.md](../compliance/cra-and-product-liability.md)).

## Response procedures

### Malicious or phishing app

1. Kill at `app` level. 2. Check reach and who opened it (aggregated). 3. If credentials may have
been entered elsewhere: force password resets / session revocation at the IdP for the audience.
4. Check the author's other apps (kill at `owner` level if compromised). 5. Review how it passed
review; adjust sampling or reviewer guidance.

### Compromised builder account

1. Kill at `owner` level. 2. Revoke sessions at the IdP and in papaia Studio (CLI and builder sessions).
3. Review commits in the account's apps since the suspected compromise; roll back releases.
4. Re-review apps whose releases were approved after the compromise.

### Connector compromised or rug-pull

1. Kill at `connector` level. 2. Compare pinned tool schemas with the current server
(`schema_drift` denies are an early indicator). 3. Fix upstream; re-pin; review capability diffs.

### Data leak via LLM backend

1. Kill the `llm:<model>` scope or disable the backend in the LLM catalog. 2. Check routing
decisions in the access log (which classes were sent). 3. Contact the provider under the
processor agreement.

### Gateway or key compromise

1. Kill at `tenant` level. 2. Rotate STS keys (connectors fetch JWKS; old `kid` removed), session
key (forces re-login), internal secrets. 3. Assess pseudonym and trail-mapping keys separately.
4. Rebuild from verified images.
