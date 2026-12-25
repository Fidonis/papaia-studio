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
| Categories of personal data | Principal cache (subject id, display name, groups snapshot, last seen); qualification level, date, source, module version, validity; pseudonymised access logs; pseudonymised governance trail; builder transcripts (short retention); with voice input switched on: voice recordings while they are turned into text, not stored by papaia Studio |
| Recipients | Platform administrators; DPO; ISO (break-glass); works council (aggregated, read-only); [hosting provider]; [operator of the speech recognition, if voice input is switched on] |
| Third-country transfers | [none / details] |
| Retention | Access log 90 days detailed then aggregated; trail [ ] years with mapping key destruction; transcripts [30–90] days; qualification per validity + [ ]; voice recordings: not kept by papaia Studio, at the speech recognition [ ] (**manual**) |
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
| Document reading (**manual**) | Permission `media:photo` of the app and its class; `llm` scope and the backend marked `images` behind it | Delivery notes with names of contacts; local model; picture and text kept with the entry |
| Speech processing (**manual**) | Permission `media:speech` of the app and its class; backend of the model in `PAPAIA_STUDIO_SPEECH_MODEL`. The export names the use of speech, not the backend | Dictation of notes; local speech model; recording not kept |
| Third-country transfers | Connector and LLM catalog; the backend of the speech model has to be added by hand | None |
| Retention | `metadata.retention_days` | 365 days |
| DPIA | DPIA reference or negative assessment (0.3) | Not required (assessment [date]) |
| TOMs | Platform TOMs + app specifics | Reference |
| Review | Tier, approvers (pseudonymised), date | H, data owner, [date] |

## Voice input

Skip this section while `PAPAIA_STUDIO_SPEECH_MODEL` is not set. With it, add to entry 1 or keep an
entry of its own. Fields marked **manual** cannot be read from papaia Studio.

| Field | Content |
|---|---|
| Purpose | Operating apps by voice and dictating into form fields |
| Data subjects | Employees who speak; people who can be heard in the background |
| Data | Voice recording of at most 60 seconds per use; the text recognised from it, which can contain anything a person says. No recognition of the speaker, no evaluation of mood or attention |
| Recipients | Operator of the speech recognition (**manual**: name, processor agreement, location) |
| Retention | Recording: only until it has been recognised, never stored by papaia Studio. Text: not stored by itself; stored when a person saves it in an app, then as the app's data. At the speech recognition: **manual** |
| Logs | Decision log: that `media.listen` was called, by which pseudonym, with which result; no recording, no text |
| Legal basis | **manual**; at work consent is rarely a suitable basis on its own |

The export (`GET /api/v1/exports/vvt`) lists every app that takes speech, whatever its data class,
with the voice recording as a category of data. It does not know which backend recognises the
speech: that is a setting of the gateway. The recipient and, unless another model already transfers
data to a third country, the third-country transfer are therefore marked as fields to be completed
by the DPO.

## Template families

Apps forked from the same template, with the same purpose and the same data categories, may be
grouped into one entry listing the individual apps. The export does this automatically when
template id, purpose category and class set are identical.

## Formats

CSV and JSON for import into a privacy management tool; PDF for documentation. Column names are
stable and documented in the control-plane OpenAPI description.
