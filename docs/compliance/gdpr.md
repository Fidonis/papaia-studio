# GDPR guide

How papaia Studio supports compliance with Regulation (EU) 2016/679 (GDPR) and what remains the
responsibility of the operating organisation. This is guidance, not legal advice.

## Roles

| Party | Typical GDPR role | Notes |
|---|---|---|
| Organisation operating papaia Studio | Controller (Art. 4(7)) for all processing in apps and logs | Determines purposes through approved apps |
| App owner / team | Part of the controller organisation; accountable for the app's purpose | Not a separate controller |
| Hosting provider (if any) | Processor (Art. 28) | Requires processor agreement; list of sub-processors |
| LLM backend provider (`eu`, `third_country`) | Processor, or separate controller depending on terms | Register `location`, processor-agreement status and training use in the LLM catalog |
| Connector / source system operator | Usually the same controller; else processor | Recorded in the connector catalog (DAT-01) |
| papaia Studio maintainers | None | papaia Studio sends no telemetry and has no access to deployments (PRIV-11) |

## Built-in support

| GDPR duty | papaia Studio support | Requirement |
|---|---|---|
| Data protection by design and default (Art. 25) | Data classes, aggregation (k ≥ 5), no content logging, uploads private and expiring, LLM routing by class | EGR-01/02, DAT-04, PRIV-08 |
| Purpose limitation (Art. 5(1)(b)) | `metadata.purpose` required from tier T; forbidden purposes blocked | PRIV-01, GOV-21 |
| Storage limitation (Art. 5(1)(e)) | `retention_days` required for personal data in store; enforcement job; access log 90 days (in 0.1 configured in the operator's SIEM, ADR-0019) | PRIV-05 |
| Records of processing (Art. 30) | Export of record entries per app and per template family | PRIV-03 |
| DPIA (Art. 35) | Triggers per mandatory list block publishing until reference or negative assessment | PRIV-04 (0.3) |
| Right of access (Art. 15) | Subject search across app stores and the platform's own lists | PRIV-06 (0.2) |
| Right to erasure (Art. 17) | Subject erasure across app stores and the platform's own lists, deletion journal | PRIV-06, PRIV-07 (0.2) |
| Information (Art. 13/14) | Generated data sheet per app; data-subject view | PRIV-01, PRIV-10 |
| Security (Art. 32) | See [toms-template.md](toms-template.md) | — |
| Breach notification (Art. 33/34) | Incident report "which data did app X read/write in period Y" | LOG-06 |
| Automated decisions (Art. 22) | Write-capable LLM tools only with human confirmation; employee evaluation blocked | LLM-03, GOV-21 |

## Data sheet at publish

When a builder requests publishing, a data sheet is generated from the manifest, the connector
catalog and the declared store schema (PRIV-01). The builder answers only:

1. *What is the app for?* (purpose, plain language)
2. *How long must entries be kept?* (retention)
3. *Who uses it?* (pre-filled from reach)

From class `personal` upwards, the DPO adds legal basis (Art. 6, and Art. 9(2) for `special`),
assignment to an existing processing record, and DPIA status in review.

## Records of processing export

`GET /api/v1/exports/vvt` produces Art. 30(1) entries as CSV, JSON or PDF. Apps forked from the
same template with the same purpose can be grouped into one record ("template family") to keep
the register readable. The export contains, per record: name and contact of controller and DPO
(from configuration), purposes, categories of data subjects and data (from classes and store
columns), recipients (reach, egress targets, LLM backends), third-country transfers (from LLM and
connector catalog), retention, reference to TOMs. See
[records-of-processing-template.md](records-of-processing-template.md).

## DPIA triggers

Publishing is blocked until a DPIA reference or a documented negative assessment is attached when
any of the following applies (based on the German supervisory authorities' list of processing
operations requiring a DPIA; adapt to your jurisdiction):

- class `special` or `professional_secret` in a store or view used at scale,
- evaluation of employees (normally hard-blocked, GOV-21; if an exception is configured, a DPIA is
  always required),
- automated decision-making with legal or similarly significant effect (Art. 22),
- linking of data from several sources into profiles,
- data of children,
- systematic monitoring.

## Access and erasure (Art. 15/17)

Role `privacy_coordinator`, available from 0.2:

1. Open a request with an external reference (ticket number). Searches without reference are
   impossible.
2. Search by identifiers (name, e-mail, personnel number, principal id) across app stores
   (columns flagged `personal: true` and `principal` columns). Identifiers match exactly; only an
   e-mail address matches without regard to case.
   Rows the person **wrote** without being named in them are listed separately, by the author the
   store records with every row. They are part of a copy. **An erasure leaves them in place**, because
   they are records of the app, such as an order; the request says so to both sides. Where such a row
   holds personal details, the people responsible for the app delete it there.
3. Results are shown per app; **export requires an approval**, by a second person while the
   platform four-eyes setting is on ([four-eyes.md](../governance/four-eyes.md)).
4. Erasure deletes or anonymises matching rows; it is recorded in the **deletion journal** with
   request reference, apps, tables and row keys — not the deleted content.
5. Every step is a trail event; the DPO is notified.

The search also covers the lists the platform itself keeps for a person
([ADR-0100](../adr/0100-platform-updates-and-complete-erasure.md)): processes started from apps, requests to
enable a process, favourites and recently used apps.

- These lists hold principal ids only. The identifiers must match the principal id, person id, user name
  or external id of the account exactly. **A display name finds no list**, because two people may share it.
- Studio knows user names (often the e-mail address) and external ids only if your directory sends them by
  SCIM. A sign-in alone gives the principal id and the person id, and both are ids of the identity provider.
  Without SCIM, search with the principal id as well; e-mail address and personnel number then find
  entries in apps only.
- **"Person not recognised"** on the request means that these lists were not covered. Search again with the
  principal id before anybody approves.
- Coordinators see the number of entries per list before they approve. The copy contains the entries; an
  approved erasure deletes exactly those the search found and records each one in the erasure journal.
- **People who may approve** ([ADR-0109](../adr/0109-administrators-decide-who-approves-a-version.md)): the
  approval rules name people, and every version and review keeps the names of those who could have
  approved it. The copy says where the person is named. An erasure replaces account id and name by the
  person's pseudonym of the audit trail, in the rules, in changes of the rules, in versions and in reviews. Which
  approvals were needed and which decisions were made stays; a decision the person gave is a record the
  organisation keeps (below). A rule that named the person lets nobody pass: versions wait, the page
  "Approvals" warns and administrators get a task.
- **Copies of apps** keep who worked on the original only as pseudonyms of the audit trail, without account id or name.
  Separation of duties needs them, also after the original was erased.
- The processes themselves are records of papaia Flow and stay there. Ask for access or erasure in Flow
  separately.
- A request opened before this version names no lists. Open a new one to cover them.

**Reason of a decision.** Whoever rejects a copy, an erasure or a correction gives a reason. If the
person made the request themselves, they read the text in "My data" and in the export of the personal area;
nobody else is shown it. The trail records only that a reason was given. The reason is part of the request
and is deleted with it. Requests closed before this version show no reason.

Why erasure works despite immutable versioning (resolves RF-08): app repositories must not contain
personal data (VER-09). The check pipeline scans fixtures, expectation tables, prompt examples and
commit messages and blocks findings. Personal data lives only in app stores, which are mutable.
Pseudonym mappings in logs are crypto-shredded at end of retention (PRIV-14).

### "My data": self-service for employees (release 0.2)

*(Contract §5 S10.)* Every signed-in person can open **user menu → My data** (`/me/data`) and see,
without a ticket, what the platform holds about them:

| Section | Content |
|---|---|
| Profile | Display name, department, number of groups, platform roles |
| Qualifications | Level, how it was obtained (module, import, attribute), date, valid until |
| Apps | Apps the person owns or co-owns, with the role; number of legacy tools registered by them |
| Data in apps | Per app and table: the **number** of rows that name the person or that they wrote (the same subject search the privacy coordinator uses, limited to the person's own identifiers: principal id, and the user name where it is an e-mail address; counts only, no content) |
| Works-council mail reminder | Only for holders of a works-council role with a subscription (M8, ADR-0056): masked address of the sign-in (stored sealed), on/off, overview cadence, immediate announcements, language, stored since, last mail, number of composed mails still waiting and of periods already served (those rows keep no address or text) |
| Requests | The person's own access, correction and erasure requests with their status and, once decided, the reason the privacy coordinator gave |
| What is not stored about you | No access log with your identity (logs are pseudonymised), no content of your work in apps, no keystrokes, no screen time |

Two buttons create requests: **Request a copy** (Art. 15) and **Request erasure** (Art. 17). Both
need a fresh sign-in. The request lands with the privacy coordinator, with the name of the person and
their note,
and is completed with the same four-eyes flow as above (search, approval of export or
erasure, deletion journal). The copy also contains the profile, qualifications and the apps the person
is responsible for. The person sees the status change; the copy is handed over by the
privacy coordinator through the organisation's usual secure channel. A finished request stays on the page
as the record for the file: what was covered, when it was completed and who confirmed it.

Limits to explain in the privacy notice:

- Erasure covers app stores and platform records the organisation may delete. Records it must keep
  (audit trail within its retention, approvals the person gave as a reviewer) are restricted, not
  deleted; the coordinator's answer says so.
- Data that apps send to other systems (connectors, mail, workflows) is in those systems; the
  request covers the platform only. The data sheet of each app lists where its data goes.
- Rows that refer to a person only by free text (a name typed into a comment field) are found only
  if the column is flagged `personal: true`.

API: `GET /api/v1/me/data`, `GET` and `POST /api/v1/me/data/requests`.

## Retention

| Data | Default | Configurable |
|---|---|---|
| App store rows | `retention_days` from manifest (required for personal data) | Per app |
| Uploads (private) | 30 days | Preset |
| Voice recordings and their text | Not stored; only processed while the recording is recognised. Retention at the speech backend: its operator | No |
| Access log (detailed) | 90 days, then aggregated (0.1: in the operator's SIEM, ADR-0019) | Preset / agreement |
| Security events | Per framework agreement | Yes |
| Governance trail | Long; actors pseudonymous; mapping key destroyed after retention | Yes |
| Builder transcripts (full text) | 30–90 days | Preset |
| Backups | Operator policy; document expiry so deleted data disappears within a known period | Operator |

## Deletion journal and backups

Backups may contain data that was erased after the backup was taken. The deletion journal is
re-applied automatically after every restore (PRIV-07), before the platform accepts traffic. The
journal itself contains no personal content. Document backup expiry in the TOMs so that data
subjects can be told when erased data leaves backups.

## Employee data

Employee data (`employee` class) reaches apps only through aggregating views with k ≥ 5 (WC-03).
National rules on employee data apply (in Germany Art. 88 GDPR together with § 26 BDSG, whose
applicability is affected by CJEU judgment C-34/21; consult counsel). Co-determination: see
[works-council.md](works-council.md).

## Uploads

Uploads are the most likely path for shadow copies (resolves RF-02, ADR-0007):

- private to the uploader, expiring (default 30 days), quota-limited,
- column detection warns about names, e-mail addresses, IBANs, dates of birth; Art. 9 patterns
  block,
- never shareable directly; a data owner can turn a file into a classified *view from file*.

## Reading documents

Off until a backend of the model catalog is marked `images: true` ([documents.md](../guides/documents.md),
[ADR-0103](../adr/0103-documents-read-by-a-model-and-checked-by-rules.md)). With it:

- The whole page goes to the model, with every name, signature and note on it, also those no field asks for.
  The class of the app's table has to cover that; it decides which backend may read the page.
- What the backend logs or stores is decided by its operator. Check this before switching on, and conclude a
  processor agreement when it is not your own (Art. 28).
- Every page is stored as a photo of the app, with its retention, erasure and access. Pages of a document
  that was read and then discarded stay until then: set `metadata.retention_days`.

## Voice input

Off until the operator sets `PAPAIA_STUDIO_SPEECH_MODEL` ([voice.md](../guides/voice.md),
[ADR-0090](../adr/0090-voice-commands-and-dictation.md)). With it:

- A voice recording is personal data of the person speaking, and of anyone heard in the background.
  papaia Studio uses it only to obtain the text, does not identify speakers, and so does not process
  it as biometric data for identification (Art. 9(1)). The content can still belong to a special
  category, for example when someone dictates a diagnosis; the class of the permission has to
  cover that.
- papaia Studio keeps the recording only until it has been recognised and logs neither recording nor
  text. **The backend is a separate matter:** what it logs or stores is decided by its operator.
  Check this before switching on, and conclude a processor agreement when it is not your own
  (Art. 28).
- The class of the permission decides which backend may receive the recording, as for language
  models. A third-country backend needs a transfer mechanism (Chapter V).
- Inform people before the first use (Art. 13): purpose, operator of the recognition, retention
  there, and that typing is always possible. The dialog does not replace this notice.
- Access and erasure (Art. 15, 17): there is no recording to hand out or erase in papaia Studio;
  text saved in an app is covered by the subject search like other entries.
- Assess whether a DPIA is needed. The microphone at the workplace, new technology and employees as
  data subjects speak for writing the assessment down even when the result is "not needed".

## LLM backends

Register for each backend: `location` (`local` / `eu` / `third_country`), `max_class`, processor
agreement, training use, retention of prompts by the provider. The gateway routes by the highest
class in the request context (EGR-02). Third-country transfers require a transfer mechanism under
Chapter V GDPR; in the default preset only `public` data may go there.
