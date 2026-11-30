# Model framework works agreement: internal app platform (papaia Studio)

> **Template — requires legal review.** This is a starting point for negotiations between employer
> and works council in Germany. It is not legal advice and has not been reviewed for your
> organisation. Have it reviewed by counsel for labour law and, where applicable, by the works
> council's expert (§ 80(3) BetrVG) before signing. Staff councils and church employee
> representations must adapt references to the applicable law. Text in `[brackets]` must be
> completed; *italic notes* explain the purpose of a clause and should be removed.

---

**Framework works agreement on the introduction and operation of the internal app platform
"[platform name]"**

between [employer], represented by [ ] (hereinafter "Employer")

and the [works council / general works council] of [ ], represented by its chair
(hereinafter "Works Council")

## § 1 Subject and scope

(1) This agreement governs the introduction, operation, use and further development of the app
platform "[platform name]" based on the software papaia Studio (hereinafter "Platform"), on which
employees build, share and use small internal applications ("Apps").

(2) It applies to all employees within the meaning of § 5(1) BetrVG at [establishments].

(3) It applies to all Apps operated on the Platform and to the Platform's logs. Individual Apps do
not require a separate agreement if they fall into a category under § 5 that is `allowed`.

*Note: a framework agreement plus category model avoids negotiating each app (resolves the
bottleneck conflict).*

## § 2 Definitions

- **App**: an application operated on the Platform, including its versions.
- **Data class**: classification of data per Annex 2.
- **Governance trail**: log of administrative and governance events.
- **Access log**: log of data accesses by Apps, pseudonymised.
- **Break-glass**: exceptional re-identification of pseudonymised log entries per § 9.
- **Aggregating view**: data source that returns only aggregated values for groups of at least
  [5] persons.

## § 3 Purposes

(1) The Platform serves to provide, inventory and securely operate internal applications, to
replace uncontrolled tools, and to ensure information security and data protection.

(2) Permitted purposes of processing usage and log data are exclusively:
  a) ensuring operation, availability and security of the Platform,
  b) investigating security incidents per § 9,
  c) fulfilling legal obligations (in particular GDPR, NIS2 implementation law),
  d) aggregated evaluation of usage per App (no person reference) to improve and decommission Apps.

## § 4 Prohibited purposes

(1) Usage, log and qualification data shall not be used for monitoring the behaviour or
performance of employees, nor for labour-law measures, except in the case of § 9(5).

(2) The following App purposes are prohibited and technically blocked on the Platform:
  a) ranking, scoring or comparison of employees,
  b) evaluation of employees by LLMs or comparable automated systems,
  c) inference of emotions of employees,
  d) covert monitoring of employees,
  e) [further purposes].

(3) Employee data shall be processed by Apps only through aggregating views with a minimum group
size of [5] persons, unless the Works Council has approved an exception under § 5(3) in individual
cases.

## § 5 Category model

(1) Apps are assigned to categories based on data classes, purpose and reach (Annex 3):
  a) **allowed**: the Works Council is informed via the Platform's information feed when a release is
  requested. It may object within [14] calendar days (at least 7) with a stated reason; without
  objection, consent is deemed given at the end of the last day. An objection blocks the release,
  or freezes an App already in use, until the Works Council withdraws the objection or the parties
  record an agreement in the Platform.
  b) **case by case**: release requires prior consent of the Works Council.
  c) **forbidden**: per § 4(2), cannot be released.

(2) The Works Council may request that an App be re-categorised by raising an objection with that
reason; the App owner then changes the purpose category in a new release.

(3) Mode of the information feed (choose one):
  - [ ] **Hold until the deadline**: releases in category *allowed* go live only after the objection
    period has passed or an agreement has been recorded.
  - [ ] **Live during the period**: releases may go live at once; an objection freezes the App
    until it is resolved.

(4) A new release of an App already consented to creates a new information-feed item only if it
changes the data classes *employee* or *personal*, the reach, or the purpose category. Otherwise the
previous consent continues to apply; the Platform records this.

(5) The Platform informs the Works Council of new items, of deadlines two days before they expire
and of deemed consent. App owners are told that an objection was raised, not by whom.

(6) The Platform cannot verify that a stated purpose is truthful. The Employer ensures through
review and sampling (Annex 3) that purpose categories are assigned correctly; a deliberately wrong
assignment is treated as a breach of this agreement.

(7) Exceptions require a supplementary agreement.

## § 6 Logging

(1) The Platform keeps the following logs (Annex 4):
  a) governance trail: governance events with pseudonymised actors,
  b) access log: App, release, scope, decision, size, duration, argument hash; **no content, no
  arguments**; user identifiers pseudonymised with a separate key,
  c) security events: per Annex 4.

(2) Read accesses are logged aggregated per App, tool and minute. Write accesses, denials, egress
and LLM requests with data are logged individually.

(3) App owners and supervisors receive usage figures only aggregated for groups of at least [5]
persons. Below this threshold no figures are displayed.

(4) The Platform transmits no usage data to the software supplier.

## § 7 Retention

| Log | Retention |
|---|---|
| Access log, detailed | [90] days, then aggregated without person reference |
| Security events | [ ] months |
| Governance trail | [ ] years; key for actor mapping destroyed after [ ] years |
| Builder transcripts (full text) | [30–90] days |

## § 8 Access to logs and rights of the Works Council

(1) Access to logs is restricted to the roles in Annex 5. Every access is itself logged.

(2) The Works Council receives a read role with access to the App registry, owners, scopes,
purposes, versions, approvals and aggregated usage, without content and without personal logs.

(3) The Works Council may block an App with justification by raising an objection in the
information feed (§ 5). The block is lifted only when the Works Council withdraws the objection or
an agreement is recorded with its reference (minutes, supplementary agreement). Further details of
the unblocking procedure are defined in Annex 3.

## § 9 Break-glass

(1) Re-identification of pseudonymised log entries is permitted only for the investigation of a
specific security incident or to fulfil a legal obligation.

(2) It is performed by the information security officer with a written justification, limited to
the pseudonyms and time window concerned.

(3) The Works Council and the DPO are notified automatically and immediately; they review the
justification within 72 hours.

(4) The re-identification is logged in the governance trail.

(5) Findings may be used for labour-law measures only in the case of [a criminal offence or serious
breach of duty] and only after involvement of the Works Council.

(6) Anomaly detection operates primarily per App and tool. Per pseudonym only absolute thresholds
per Annex 6 are used; no comparison between employees.

## § 10 Qualification

(1) Building and sharing Apps requires qualification levels per Annex 7. Using Apps requires no
qualification.

(2) The implementation of qualification measures is subject to § 98 BetrVG. Training takes place
during working time. All employees have access; modules are offered in [languages] and are
accessible.

(3) Only the level, date of achievement, source, module version and validity are stored. Scores,
attempts and durations are not stored.

(4) Expiry of a qualification leads only to a freeze of changes to Apps; Apps keep running.
Reminders go to the employee only. Supervisors are not informed.

## § 11 Reviewer time budget

Employees acting as reviewers (champions, data owners) receive a time budget of [ ] hours per
[month] for reviews. Reviews are working time. Delays in reviews are escalated to the organisation,
not to the individual reviewer.

## § 12 Residual risks

The parties acknowledge the following risks that cannot be excluded technically:
  a) administrators with system access to the host can technically access data and keys; this is
  limited by the organisational measures in Annex 8 (logging, four-eyes principle,
  [external key management]),
  b) in very small groups, aggregated or pseudonymised data can allow conclusions about individuals,
  c) screen content can be photographed or copied.

*Note: stating residual risks prevents the agreement from depending on promises the software cannot
keep (resolves RF-13).*

## § 13 Changes and further development

(1) Changes to log content, retention, minimum group size, categories or presets require the
consent of the Works Council. The Platform displays the agreed version of this agreement.

(2) New major Platform versions are presented to the Works Council before introduction (§ 90
BetrVG).

## § 14 Final provisions

(1) This agreement enters into force on [date]. It may be terminated with [3] months' notice. The
provisions continue to apply until a new agreement is concluded.

(2) Should individual provisions be invalid, the remaining provisions remain unaffected.

[Place, date, signatures]

---

## Annexes (to be completed from Platform exports)

1. System description (architecture overview, components, hosting)
2. Data classes and their meaning
3. Category assignment rules; unblocking procedure
4. Log classes, fields, retention (from [security-model.md](../../security/security-model.md#logging-classes))
5. Roles with access to logs and governance functions
6. Anomaly detection rules (absolute thresholds)
7. Qualification levels and modules (from [qualification-model.md](../../governance/qualification-model.md))
8. Technical and organisational measures (from [toms-template.md](../toms-template.md))
9. Connector catalog and LLM backends (export)
