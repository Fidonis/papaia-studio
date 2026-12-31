# papaia Studio documentation

This directory holds the complete documentation set for papaia Studio: the binding technical
specification, architecture decisions, requirements, the security and compliance kit, operating
manuals, role-specific guides and training material.

All documents are written in English. End-user and builder guides are also available in German
(`guides/de/`), because the first deployments are in German-speaking organisations and plain
language in the reader's own language is a requirement (UX-01).

## Where to start

| You are | Read first |
|---|---|
| Evaluating papaia Studio | [positioning.md](positioning.md), [roadmap.md](roadmap.md), [requirements/stakeholders.md](requirements/stakeholders.md) |
| CISO / information security officer | [security/threat-model.md](security/threat-model.md), [security/security-model.md](security/security-model.md), [compliance/iso27001-nis2-mapping.md](compliance/iso27001-nis2-mapping.md) |
| Data protection officer | [compliance/gdpr.md](compliance/gdpr.md), [compliance/toms-template.md](compliance/toms-template.md), [compliance/records-of-processing-template.md](compliance/records-of-processing-template.md) |
| Works council / staff council | [compliance/works-council.md](compliance/works-council.md), [compliance/templates/framework-agreement-template.md](compliance/templates/framework-agreement-template.md) |
| Operator / platform team | [operations/installation.md](operations/installation.md), [operations/configuration.md](operations/configuration.md), [operations/incident-response.md](operations/incident-response.md), [operations/rights-proof-acceptance.md](operations/rights-proof-acceptance.md), [operations/release.md](operations/release.md) |
| Administrator choosing the rule set | [governance/size-profiles.md](governance/size-profiles.md), [guides/admin.md](guides/admin.md) ([Deutsch: Plattformquellen](guides/de/verwaltung-quellen.md), [Ausgehende Ziele](guides/de/ausgehende-ziele.md)), [Sicherheitsprofil kritis](guides/de/sicherheitsprofil.md), [App catalogs](guides/app-catalogs.md) ([Deutsch](guides/de/app-kataloge.md)) |
| Penetration tester | [security/pentest/README.md](security/pentest/README.md) |
| App user | [guides/end-user.md](guides/end-user.md) ([Deutsch](guides/de/anwender.md)) |
| Builder (no-code / low-code) | [guides/builder.md](guides/builder.md) ([Deutsch](guides/de/app-bau.md)), [guides/outbound-mail-and-workflows.md](guides/outbound-mail-and-workflows.md), [guides/studio-and-flow.md](guides/studio-and-flow.md) ([Deutsch](guides/de/studio-und-flow.md)), [guides/data-handover.md](guides/data-handover.md) ([Deutsch](guides/de/uebergabe-aus-data.md)) |
| Developer | [guides/developer.md](guides/developer.md), [architecture/spec.md](architecture/spec.md) |
| Reviewer | [guides/reviewer.md](guides/reviewer.md) ([Deutsch](guides/de/pruefen.md)), [governance/review-matrix.md](governance/review-matrix.md) |
| Auditor | [governance/lifecycle.md](governance/lifecycle.md), [security/security-model.md](security/security-model.md#logging-classes) |

## Map

```
docs/
├── README.md                       this file
├── positioning.md                  problem, comparison, non-goals
├── roadmap.md                      releases 0.1 → 2.x
├── architecture/spec.md            BINDING technical specification
├── adr/                            architecture decision records (MADR)
├── requirements/
│   ├── catalog.md                  requirements with stable IDs, priority, sources, release
│   ├── stakeholders.md             personas, concerns, dealbreakers, conflict resolution
│   └── review-resolution.md        design review findings RF-01…RF-15 and where they are resolved
├── architecture/backlog-0.2-contract.md  binding scope of release 0.2
├── architecture/approved-actions.md     design note: write actions to systems of record (not built)
├── security/
│   ├── threat-model.md             STRIDE per component and trust boundary, attacks, residual risks
│   ├── security-model.md           effective rights, tokens, CSP/sandbox, logging, keys, break-glass
│   └── pentest/                    penetration-test package and red-team checklist
├── governance/
│   ├── qualification-model.md      Q0–Q4, evidence, expiry
│   ├── review-matrix.md            risk tiers G/T/H/K, reviewers, SLAs, separation of duties
│   ├── lifecycle.md                owners, leavers, recertification, inactivity, criticality, kill switch
│   ├── presets.md                  governance presets and what they change
│   ├── size-profiles.md            the four organisation profiles
│   └── knowledge-map.md            responsibility split and class mapping with the knowledge map
├── contracts/                      suite contracts: platform services catalogue, Studio and Flow
├── upstream/                       draft change proposals for other suite repositories
├── connectors/
│   ├── context-assertion.md        app context assertion for MCP servers
│   ├── data-views-identity.md      whose identity reaches the source
│   ├── data-views-mssql.md  odata.md  power-bi.md
├── compliance/
│   ├── gdpr.md                     roles, Art. 30, DPIA, Art. 15/17, retention, deletion journal
│   ├── works-council.md            co-determination guide (Germany)
│   ├── templates/framework-agreement-template.md
│   ├── toms-template.md            technical and organisational measures (Art. 32 GDPR)
│   ├── records-of-processing-template.md
│   ├── regulation-eu-2024-1689.md  literacy, transparency, employment context
│   ├── cra-and-product-liability.md
│   └── iso27001-nis2-mapping.md
├── operations/
│   ├── installation.md  configuration.md  backup-restore.md  upgrades.md
│   ├── monitoring.md    incident-response.md  helpdesk.md
│   ├── rights-proof-acceptance.md  catalog-changes.md  deprovisioning.md
│   └── high-availability.md  release.md
├── guides/
│   ├── end-user.md  builder.md  developer.md  reviewer.md  admin.md
│   ├── builder-chat-clients.md  kiosk.md  offline.md  outbound-mail-and-workflows.md
│   ├── entra-id.md  entra-keycloak-federation.md  datev-csv-pattern.md
│   ├── examples/n8n-verify-papaia-studio.json
│   └── de/  anwender.md  app-bau.md  ausgehende-ziele.md  uebergabe-aus-data.md
└── training/
    └── curriculum.md               Q1–Q4 micro-modules (CC-BY-4.0)
```

## Conventions

- **Requirement IDs** (`IAM-05`, `PRIV-06`, …) are stable. They are never renumbered; a dropped
  requirement keeps its ID with status *withdrawn*. Every other document cites them.
- **Review findings** from the design review are cited as `RF-nn`; see
  [requirements/review-resolution.md](requirements/review-resolution.md).
- **Spec references** are written `spec §n`. Where a document and the spec disagree, the spec wins
  until an ADR changes it.
- **Templates** (framework agreement, TOMs, records of processing) are starting points. They are
  not legal advice and must be reviewed by qualified counsel before use.
- **Normative words**: MUST, SHOULD and MAY are used as in RFC 2119 in requirements and
  security documents.
- **Regulations** are cited by their official number, for example Regulation (EU) 2016/679
  (GDPR), Regulation (EU) 2024/1689, Regulation (EU) 2024/2847 (Cyber Resilience Act),
  Directive (EU) 2022/2555 (NIS2) and Directive (EU) 2024/2853 (product liability).

## Licences

Documentation is part of the repository and licensed under MIT like the code, except
`training/`, which is additionally offered under CC-BY-4.0 so that organisations can adapt and
redistribute the learning content in their own learning systems.
