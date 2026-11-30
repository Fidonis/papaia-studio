# ISO/IEC 27001 and NIS2 mapping

How papaia Studio features support controls of ISO/IEC 27001:2022 Annex A and the risk-management
measures of Art. 21(2) Directive (EU) 2022/2555 (NIS2). papaia Studio supports controls; it does not
make an organisation compliant. "Operator" marks the parts the organisation must provide.

## ISO/IEC 27001:2022 Annex A

| Control | Title | papaia Studio support | Requirements | Operator |
|---|---|---|---|---|
| 5.1 | Policies for information security | Preset and policy-as-code make app rules explicit and versioned | GOV-03, GOV-18 | Overall policy |
| 5.2 | Roles and responsibilities | Owner model; reviewer roles; fine-grained admin roles | GOV-06, GOV-11, IAM-10 | Role assignment |
| 5.3 | Segregation of duties | Author ≠ approver ≠ requester enforced by subject id | GOV-05 | — |
| 5.9 | Inventory of information and other associated assets | App registry, legacy-tool register, CMDB export | MIG-01, OPS-13, STA-06 | Asset process |
| 5.10 | Acceptable use | Hard-blocked purposes; framework agreement | GOV-21, WC-01 | Acceptable-use policy |
| 5.12 | Classification of information | Eight data classes on tools, views, collections | EGR-01 | Classification scheme |
| 5.13 | Labelling of information | Class shown in frame bar, exports carry class on cover sheet | RUN-07, EGR-06 | — |
| 5.14 | Information transfer | Egress channels as classified scopes; platform exporter | EGR-03..06 | — |
| 5.15 | Access control | Effective-rights intersection in gateway | IAM-05 | IdP policies |
| 5.16 | Identity management | OIDC only, no local accounts | IAM-08 | IdP |
| 5.17 | Authentication information | No credentials in apps; no IdP token in browser | IAM-01, DAT-03 | MFA at IdP |
| 5.18 | Access rights | Recertification of apps, approvals expire; leaver handling | GOV-12, GOV-13 | IdP access reviews |
| 5.19–5.22 | Supplier relationships | Connector and LLM catalog with processor-agreement and location fields | DAT-01, EGR-02 | Supplier management |
| 5.23 | Cloud services | LLM backend `location`, `max_class` | EGR-02 | — |
| 5.24–5.28 | Incident management, evidence | Kill switch, incident report per app, hash-chained trail, SIEM export | OPS-01, LOG-01, LOG-06, LOG-07 | Incident process |
| 5.29 | Information security during disruption | Fail-closed gateway; criticality; emergency export | GOV-19, OPS-12 | BCM |
| 5.30 | ICT readiness for business continuity | Criticality field feeds BIA; HA guidance | GOV-19, OPS-07 | BIA, HA |
| 5.31 | Legal and regulatory requirements | Compliance kit (GDPR, works council, Regulation (EU) 2024/1689) | STA-05 | Legal register |
| 5.33 | Protection of records | Immutable releases; trail; report-relevant apps | VER-03, GOV-16 | Retention policy |
| 5.34 | Privacy and protection of PII | Data sheet, records export, subject rights, retention | PRIV-* | DPO |
| 6.3 | Awareness, education and training | Qualification gate with curriculum | QUA-* | Training programme |
| 6.5 | Responsibilities after termination | Leaver handover, freeze | GOV-12 | HR process |
| 8.2 | Privileged access rights | Admin roles separated; deny-list keeps them out of app tokens | IAM-04, IAM-10 | Host access |
| 8.3 | Information access restriction | Scopes, constraints, views, k-minimum | IAM-06, DAT-03, DAT-04 | — |
| 8.4 | Access to source code | Internal Git per app; access by owner/reviewer | VER-01 | — |
| 8.5 | Secure authentication | BFF session, CSRF, device code | IAM-01 | IdP MFA |
| 8.8 | Management of technical vulnerabilities | SBOM, dependency scan, CVD | MFR-01, MFR-02, DX-02 | Patch process |
| 8.9 | Configuration management | Configuration as code | OPS-06 | — |
| 8.10 | Information deletion | Retention enforcement, erasure, deletion journal | PRIV-05..07 | Backup expiry |
| 8.11 | Data masking | Pseudonymised logs; aggregated views | LOG-02, DAT-04 | — |
| 8.12 | Data leakage prevention | CSP, sandbox, export by class, LLM routing; residual risks documented | RUN-04, EGR-* | DLP for other channels |
| 8.13 | Information backup | Backup and restore tooling and runbook | OPS-04 | Schedule, tests |
| 8.15 | Logging | Governance trail, access log, security events | LOG-01..03 | SIEM |
| 8.16 | Monitoring activities | Metrics, anomaly thresholds, SIEM export | OPS-05, LOG-05 | Monitoring |
| 8.19 | Installation of software on operational systems | Only reviewed, signed releases served | VER-03, VER-04 | — |
| 8.20–8.22 | Network security, segregation | Separate app domain; NetworkPolicies; no app network | RUN-01, RUN-04 | Network zones |
| 8.24 | Use of cryptography | TLS, ES256, AES-GCM, HMAC; key separation and rotation | — | KMS |
| 8.25 | Secure development life cycle | Check pipeline, capability diff, review | GOV-04, DX-02 | — |
| 8.26 | Application security requirements | Manifest permissions, review matrix | GOV-01 | — |
| 8.27 | Secure system architecture | Gateway enforcement, sandbox, STS | spec | — |
| 8.28 | Secure coding | Forbidden patterns, secret scan, dependency allowlist | DX-02 | — |
| 8.29 | Security testing | Expectation tests, e2e sandbox tests | GOV-17 | Pentest |
| 8.31 | Separation of environments | Draft separate from live; demo connector for previews | VER-07, GOV-09 | Staging |
| 8.32 | Change management | Immutable versions, diff-driven review, rollback | GOV-04, VER-05 | — |
| 8.33 | Test information | Fixtures synthetic; no personal data in repos | VER-09 | — |

## NIS2 Art. 21(2)

| Measure | papaia Studio support |
|---|---|
| (a) Risk analysis and security policies | Risk tiers per app; threat model; presets as documented policy |
| (b) Incident handling | Kill switch ≤ 2 s; incident report per app and period; SIEM export; runbook |
| (c) Business continuity, backup, crisis management | Criticality, emergency export, backup/restore runbook, deletion journal |
| (d) Supply chain security | Connector catalog with supplier data; tool pinning; SBOM; signed images; CVD |
| (e) Security in acquisition, development and maintenance, including vulnerability handling | Check pipeline, capability diff, review, dependency mirror, vulnerability process |
| (f) Assessing effectiveness | Metrics: recertification rate, review lead time, owner coverage (MIG-09) |
| (g) Basic cyber hygiene and training | Qualification gate and curriculum |
| (h) Cryptography | Key separation and rotation; TLS |
| (i) HR security, access control, asset management | Leaver handling, effective rights, inventory |
| (j) Multi-factor authentication | Delegated to the IdP (Operator) |

## NIS2 Art. 23 reporting

Early warning within 24 h, incident notification within 72 h, final report within one month. The
incident report (LOG-06) and the trail support the content of these reports; see
[incident-response.md](../operations/incident-response.md).
