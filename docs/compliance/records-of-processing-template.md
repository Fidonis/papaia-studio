# Records of processing (template)

> **Template.** Art. 30(1) GDPR requires the controller to keep records of processing activities.
> papaia Studio generates entries per app or template family (`GET /api/v1/exports/vvt`, PRIV-03); this
> template shows the structure and which fields papaia Studio fills automatically. Fields marked
> **manual** are completed by the DPO in review.

There are two kinds of entries:

1. **The platform itself** (one entry): operation of papaia Studio, its logs and qualification data.
2. **Apps** (one entry per app or per template family with the same purpose).

## Entry 1: Platform operation

| Field (Art. 30(1)) | Content |
|---|---|
| Controller, representative, DPO | [from configuration] |
| Name of processing | Operation of the internal app platform |
| Purposes | Provision and secure operation of internal apps; inventory; information security; fulfilment of legal obligations |
| Legal basis (**manual**) | [e.g. Art. 6(1)(c), (f) GDPR; § 26 BDSG where applicable; framework works agreement] |
| Categories of data subjects | Employees, guests with platform access |
| Categories of personal data | Principal cache (subject id, display name, groups snapshot, last seen); qualification level, date, source, module version, validity; pseudonymised access logs; pseudonymised governance trail; builder transcripts (short retention) |
| Recipients | Platform administrators; DPO; ISO (break-glass); works council (aggregated, read-only); [hosting provider] |
| Third-country transfers | [none / details] |
| Retention | Access log 90 days detailed then aggregated; trail [ ] years with mapping key destruction; transcripts [30–90] days; qualification per validity + [ ] |
| TOMs | Reference to [toms-template.md](toms-template.md) |

## Entry per app (generated)

| Field | Source | Example |
|---|---|---|
| Name of processing | `metadata.name` | Purchase requests |
| App id / version | Registry | `purchase-requests` / release digest |
| Owner, deputy, team | Owner model | [pseudonymised in export unless configured] |
| Purposes | `metadata.purpose` | Internal purchase approvals |
| Legal basis (**manual**) | DPO review | Art. 6(1)(b), (f) GDPR |
| Categories of data subjects | Store columns with `personal: true`, view metadata | Employees (requesters), supplier contacts |
| Categories of data | Data classes of scopes and store tables | `personal`, `partner_contact` |
| Sources | Connectors / views in scopes | View `open-orders` (ERP) |
| Recipients | Reach, egress targets, export scopes | Department purchasing (≈ 40 users); export xlsx |
| LLM processing | `llm` scopes and routing | Local model only |
| Third-country transfers | Connector and LLM catalog | None |
| Retention | `metadata.retention_days` | 365 days |
| DPIA | DPIA reference or negative assessment (0.3) | Not required (assessment [date]) |
| TOMs | Platform TOMs + app specifics | Reference |
| Review | Tier, approvers (pseudonymised), date | H, data owner, [date] |

## Template families

Apps forked from the same template, with the same purpose and the same data categories, may be
grouped into one entry listing the individual apps. The export does this automatically when
template id, purpose category and class set are identical.

## Formats

CSV and JSON for import into a privacy management tool; PDF for documentation. Column names are
stable and documented in the control-plane OpenAPI description.
