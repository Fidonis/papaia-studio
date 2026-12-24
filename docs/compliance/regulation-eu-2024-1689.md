# Regulation (EU) 2024/1689

How papaia Studio relates to Regulation (EU) 2024/1689 laying down harmonised rules on systems based on
machine learning and similar techniques (the EU regulation on such systems), and how deployments
can use papaia Studio's controls as evidence. This is guidance, not legal advice. *(Resolves RF-06.)*

## Scope considerations

papaia Studio itself is a platform for internal applications. It becomes relevant under the regulation
in three ways:

1. **People building apps with LLM assistance** (console builder, builder MCP clients) and **people
   using LLM features** — this triggers the literacy obligation of deployers (Art. 4).
2. **Assistant apps** (apps with an `llm` permission) interact directly with natural persons —
   transparency obligations (Art. 50).
3. **Apps in the employment context** could become high-risk systems (Annex III point 4) or even
   prohibited practices (Art. 5). papaia Studio blocks these purposes.

Generated *code* is not content subject to Art. 50; the provenance record of generated changes
(BLD-06) serves audit purposes, not Art. 50.

## Application dates

| Provision | Applies from |
|---|---|
| Art. 4 (literacy), Art. 5 (prohibited practices) | 2 February 2025 |
| Art. 50 (transparency) | 2 August 2026 |
| High-risk obligations for Annex III systems | 2 August 2026 under the original text; postponement has been proposed at EU level — verify the current status |

## Art. 4: literacy obligation → qualification gate as evidence

Deployers must take measures to ensure, to their best extent, a sufficient level of literacy of
staff dealing with the operation and use of such systems on their behalf, taking into account
their knowledge, experience, education and the context of use.

papaia Studio's qualification model ([qualification-model.md](../governance/qualification-model.md))
provides:

| Evidence element | papaia Studio feature |
|---|---|
| Role-specific measures | Levels Q1–Q4 unlock author actions by risk; modules per level |
| Context of use | Modules cover prompt injection, data classes and LLM routing, limits of LLM output, confused deputy, expectation tests |
| Enforcement | Author actions are blocked server-side without the required level (QUA-03) |
| Currency | Validity and delta modules after policy changes or incidents (QUA-05) |
| Point-in-time proof | "Who was allowed to do what on date X, with which qualification" export (QUA-10) |
| Minimal data | Only level, date, source, module version, validity (QUA-04) |

Using a *released* app requires no qualification. Organisations should cover end users of
assistant apps through general awareness measures; the curriculum includes an optional Q0
awareness unit for this purpose ([curriculum.md](../training/curriculum.md)).

## Art. 50(1): transparency for assistant apps

Systems intended to interact directly with natural persons must be designed so that the persons
concerned are informed that they are interacting with such a system, unless obvious.

papaia Studio provides (LLM-06): every app with an `llm` permission displays a notice in the
non-overlayable frame bar ("This app uses an automated language model. Answers can be wrong."),
which app code cannot remove. Organisations that build an assistant app and put it into service
under their own name are typically the provider of that system; the notice helps them meet the
obligation. Review checklists ask whether outputs are presented as generated.

Art. 50(4) (disclosure of generated text published to inform the public) is normally not relevant
for internal apps; if an app publishes texts externally, the owner must add disclosure.

## Speech recognition

Turning speech into text for commands and dictation
([ADR-0090](../adr/0090-voice-commands-and-dictation.md)) is itself done by a model. In papaia
Studio it identifies nobody, assigns people to no category and infers no emotion, so it is not used
for the biometric purposes of Annex III point 1 or Art. 5(1)(f), as long as the speech backend adds
no such function. The command is chosen by a fixed comparison of words, not by a model. Operators
should record this assessment for the model they use and repeat it when the model changes.

## Annex III point 4 and Art. 5: employment context → hard-blocked purposes

Annex III point 4 lists as high-risk, among others, systems intended for recruitment and selection,
for decisions affecting terms of work relationships, promotion and termination, for allocating
tasks based on individual behaviour or personal traits, and for monitoring and evaluating the
performance and behaviour of persons in work relationships. Art. 5(1)(f) prohibits inferring
emotions of natural persons in the workplace (except for medical or safety reasons).

If an organisation builds such an app on papaia Studio, it would itself become the **provider of a
high-risk system** (and under Art. 25 a deployer can become a provider by changing the intended
purpose of a system), with conformity assessment, risk management, data governance, logging,
human oversight and registration obligations — far beyond what a small internal tool can carry.

papaia Studio therefore **hard-blocks** these purposes (GOV-21), independently of works-council
categories:

| Blocked purpose | Basis |
|---|---|
| `employee_ranking`, `employee_scoring` | Annex III 4(b); works-council protection |
| `llm_employee_evaluation` | Annex III 4(b) |
| `emotion_inference` | Art. 5(1)(f) |
| `recruitment_screening` | Annex III 4(a) |

Enforcement layers:

1. Purpose question in the builder and on publish (BLD-03, BLD-08) — a UX guardrail.
2. Review: reviewers check purpose against the blocked list (review checklist).
3. Data: employee data reaches apps only as aggregates (WC-03), which prevents per-person
   evaluation technically; LLM calls with `employee` data and per-person context are denied by
   policy.

Residual: an author could misdeclare the purpose of an app that processes no employee data in
papaia Studio but is used to evaluate people with data typed in by users. This is covered by review,
recertification and the framework agreement (residual risk R2).

## Art. 26: deployer obligations

For the rare case that an organisation deliberately deploys a third-party high-risk system
connected to papaia Studio (for example through a connector), the deployer obligations of Art. 26
apply, including informing workers' representatives before putting it into service at the
workplace (Art. 26(7)). papaia Studio's connector catalog records such systems; the review tier is K.

## Summary of controls

| Obligation | Control | Requirement |
|---|---|---|
| Literacy (Art. 4) | Qualification gate, curriculum, point-in-time evidence | QUA-01..10 |
| Transparency (Art. 50(1)) | Frame-bar notice for assistant apps | LLM-06 |
| Prohibited practices (Art. 5) | Hard-blocked purposes | GOV-21 |
| High-risk employment uses (Annex III 4) | Hard-blocked purposes; aggregated employee data only | GOV-21, WC-03 |
| Human oversight for consequential actions | Write tools only with confirmation | LLM-03 |
| Record keeping | Governance trail, provenance of releases | LOG-01, BLD-06 |
