# Technical and organisational measures (template)

> **Template.** Describes the measures provided by papaia Studio and the measures the operating
> organisation must add (Art. 32 GDPR). Replace `[brackets]`, remove rows that do not apply, and
> have the result reviewed by the DPO and ISO. Measures marked **Operator** are not provided by the
> software.

System: papaia Studio [version], deployed at [location / hosting provider], operated by [organisation].

## 1. Confidentiality

### 1.1 Physical access control
| Measure | Provided by |
|---|---|
| Data centre access control, visitor logging | Operator / hosting provider: [describe] |

### 1.2 System access control
| Measure | Provided by |
|---|---|
| Authentication exclusively via the organisation's OIDC identity provider; MFA enforced there | papaia Studio + Operator (IdP configuration) |
| No local user accounts in papaia Studio beyond a principal cache | papaia Studio |
| Session cookies HttpOnly, Secure, `__Host-` prefix; CSRF protection | papaia Studio |
| CLI and builder access via device-code login, revocable sessions | papaia Studio |
| Host and cluster access only for named administrators, MFA, [jump host / VPN] | Operator |

### 1.3 Data access control
| Measure | Provided by |
|---|---|
| Effective rights = user rights ∩ app permissions ∩ data-class policy ∩ author ceiling, enforced on every call in the gateway | papaia Studio |
| App code runs isolated in a sandboxed iframe without network access, cookies or storage | papaia Studio |
| Downstream tokens audience-bound, ≤ 300 s, administrative roles stripped | papaia Studio |
| Data views: credentials only in connector configuration; read-only; fixed result schema | papaia Studio |
| Employee data only aggregated (k ≥ 5) | papaia Studio |
| Fine-grained administrative roles; four eyes for policy changes and subject-data export | papaia Studio |
| Role assignment and periodic access review in the IdP | Operator |

### 1.4 Separation
| Measure | Provided by |
|---|---|
| `tenant_id` on every row; separate database schema per app store | papaia Studio |
| App content on a separate registrable domain | papaia Studio + Operator (DNS) |
| Network policies: app-host without egress, gateway egress only to connectors | papaia Studio (Helm) / Operator (Compose: firewall) |
| Separate staging environment | Operator |

### 1.5 Pseudonymisation
| Measure | Provided by |
|---|---|
| Access log user ids as HMAC-SHA256 with a separate key | papaia Studio |
| Governance trail actors pseudonymous; mapping encrypted with separate key, destroyed after retention | papaia Studio |
| Re-identification only via break-glass with justification and notification | papaia Studio |
| No per-request access logs in papaia Studio's servers; bundled reverse proxy drops client addresses and request headers from its log | papaia Studio |
| Client addresses in logs of the operator's own reverse proxies, load balancers and firewalls minimised or masked, with defined retention | Operator |
| Access-log retention (90 days detailed, then aggregated) in the SIEM or log store (release 0.1, ADR-0019) | Operator |

### 1.6 Encryption
| Measure | Provided by |
|---|---|
| TLS for all external and internal connections | papaia Studio (configuration) + Operator (certificates) |
| IdP tokens encrypted at rest (AES-256-GCM) | papaia Studio |
| Database and volume encryption at rest | Operator |
| Backup encryption | Operator |

## 2. Integrity

| Measure | Provided by |
|---|---|
| Governance trail append-only, hash-chained, daily anchor exported to SIEM | papaia Studio |
| Immutable, content-addressed releases; approval bound to digest | papaia Studio |
| Signed container images, SBOM per release | papaia Studio |
| Formula/CSV-injection escaping in exports | papaia Studio |
| Change management for the platform itself | Operator |

## 3. Availability and resilience

| Measure | Provided by |
|---|---|
| Kill switch hierarchy, effective within ≤ 2 s | papaia Studio |
| Rate limits, circuit breakers, LLM budgets | papaia Studio |
| Criticality per app; emergency export for `high` | papaia Studio |
| Backups: `pg_dump` + bundle volume; restore runbook; deletion journal re-applied after restore | papaia Studio (tooling) + Operator (execution, schedule: [ ]) |
| Monitoring and alerting | papaia Studio (metrics, health) + Operator (alerting) |
| High availability [yes/no; RTO/RPO] | Operator |

## 4. Procedures for regular testing and evaluation

| Measure | Provided by |
|---|---|
| Recertification of apps (yearly / half-yearly by tier) | papaia Studio |
| Qualification expiry and renewal | papaia Studio |
| Restore test [frequency] | Operator |
| Penetration test [frequency] | Operator |
| Review of this document [yearly] | Operator |

## 5. Administrator access — honest statement

*(Resolves RF-13.)*

Administrators with root access to the host, the container runtime, the cluster or the database
superuser **can technically access** data in the database, keys in memory and configuration. No
software running on a host can exclude its own operator. papaia Studio limits this risk as follows;
the remaining risk is accepted by the controller:

| Measure | Provided by |
|---|---|
| Separate keys for sessions, pseudonyms and trail mapping; optional external KMS | papaia Studio |
| Tampering with the trail detectable via hash chain and external anchor | papaia Studio |
| Platform admin role in papaia Studio grants no access to business data or log re-identification | papaia Studio |
| Named administrators, [number], bound to confidentiality | Operator |
| Logging of host/cluster administrative access to [SIEM], reviewed [monthly] | Operator |
| Four-eyes principle for [database access, key access] | Operator |
| For hosting by a service provider: contractual restriction, sub-processor list, audit rights | Operator |

## 6. Residual risks accepted by the controller

See [threat-model.md](../security/threat-model.md#residual-risks): screen capture and copying,
social engineering inside apps, administrator root access, re-identification in small groups,
browser bugs, misclassification, LLM output errors, IdP compromise, availability of single-instance
deployments.

Approved by: [DPO], [ISO], [date]
