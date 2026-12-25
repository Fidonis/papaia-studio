# Works council guide (Germany)

This guide explains how papaia Studio relates to co-determination under the German Works Constitution
Act (BetrVG) and equivalent staff-council law (BPersVG and state laws), and how the bundled
framework agreement template is meant to be used. It is not legal advice.

## Why co-determination applies

papaia Studio is a technical facility. Even though it does not aim at monitoring, it processes usage
data and therefore is *objectively suitable* to monitor behaviour or performance — the threshold
for co-determination under § 87(1) no. 6 BetrVG. Further relevant provisions:

| Provision | Topic | Where papaia Studio helps |
|---|---|---|
| § 87(1) no. 6 BetrVG | Technical facilities suitable for monitoring | No content logging, pseudonymous access logs, aggregates from k ≥ 5, break-glass with notification |
| § 87(1) no. 1 BetrVG | Order of the establishment / conduct rules | Acceptable-use rules for building apps |
| § 90 BetrVG | Information on planning of technical facilities | Read role with registry and roadmap |
| § 80(2), (3) BetrVG | Information; external experts | Works-council read role; open documentation and code |
| §§ 96–98 BetrVG | Vocational training; § 98 implementation of training | Qualification levels, training on working time, access for all |
| § 77 BetrVG | Works agreements | Framework agreement template |

## Design commitments that the agreement can rely on

These are enforced technically (see [security-model.md](../security/security-model.md)):

1. **No content logging.** The access log stores app, scope, decision, size and an argument hash —
   no payloads, no arguments.
2. **Pseudonymous access logs** with a separate key; re-identification only via break-glass with
   automatic notification of the works council and the DPO and review within 72 h.
3. **Aggregated usage only**: owners and managers see usage figures only from k ≥ 5 users.
4. **Employee data only as server-side aggregates** (k ≥ 5) — never row by row in the browser.
5. **Hard-blocked purposes** independent of any category: ranking or scoring of employees,
   LLM-based evaluation of employees, emotion inference.
6. **Qualification data minimal**: level, date, source, module version, validity. No scores.
7. **No telemetry** to the software supplier.

## What cannot be promised

*(Resolves RF-05 and RF-13.)* The agreement must not rely on promises the software cannot keep.
The following are residual risks and belong in the agreement as such:

- A **root administrator** of the host can technically read memory, keys and the database. This is
  limited organisationally (logging of admin access, four eyes, optional external KMS), not
  technically excluded.
- **Reverse proxy and infrastructure logs.** papaia Studio's own servers write no per-request access
  logs, and the bundled Caddy configuration drops client addresses and request headers from its
  log. A reverse proxy, load balancer or firewall run by the operator usually logs client IP
  addresses per request. These logs are outside papaia Studio's control; the agreement should name
  them, their retention and who may read them.
- **Access-log retention** in release 0.1 is configured in the operator's SIEM or log store, not
  in papaia Studio (ADR-0019).
- **Small groups**: even pseudonymous or aggregated data can identify people in very small teams.
  papaia Studio hides figures below k, but context knowledge remains.
- **Screen capture and copying** of what an app displays cannot be prevented.
- **Detection of evaluation logic in app code** is not possible once data is in the browser —
  which is why employee data reaches apps only as aggregates.

## Voice input

Voice input exists only when the operator has set up a speech model (`PAPAIA_STUDIO_SPEECH_MODEL`)
**and** an app has been reviewed with the permission `media:speech`. A microphone at the workplace
deserves its own talk before it is switched on.

| Question | Answer |
|---|---|
| Can an app listen in secret? | No. The platform records, not the app, only after the person presses a button, with a visible state, for at most 60 seconds. There is no wake word and no recording in the background |
| Who receives the recording? | The speech recognition the operator has set up, and nobody else. If it is run by a provider, the recording leaves the organisation's own systems |
| What is kept? | papaia Studio stores neither recording nor text. The decision log records under a pseudonym that speech input was used. Text a person saves in an app is data of that app |
| Is anyone recognised or evaluated? | papaia Studio recognises no speaker and derives no mood, attention or performance. It cannot rule out that a speech recognition of a provider does; the agreement with the provider has to |
| Does anyone have to speak? | No. Every command also works by typing |
| Can commands trigger something? | They open pages, filter, refresh, read aloud and fill in fields. None saves, sends or deletes |

Points for the agreement: which speech recognition, where it runs and what it keeps; in which areas
the microphone may be used; that speaking stays voluntary and typing is never treated as worse; that
people nearby are told and not recorded. Outside papaia Studio's control: what else can be heard in
the room, and what the provider does with a recording. In Germany recording the spoken word of
others without permission can be an offence (§ 201 StGB).

The purpose category of an app does not change because it uses voice. If the council wants to decide
on every such app, agree that apps with `media:speech` are labelled as a purpose category in
`case_by_case`; the platform does not derive this from the permission.

## Category model instead of per-app approval

The works council cannot review every app individually. The agreement defines categories
(WC-01/02):

| Category | Procedure | Examples |
|---|---|---|
| `allowed` | Information feed with objection period (calendar days, at least 7, default 14); deemed consent after expiry; objection with blocking effect | Forms, checklists, calculators without employee data, document search |
| `case_by_case` | Active approval by the works council before release | Apps with aggregated employee data, shift planning, apps used organisation-wide |
| `forbidden` | Hard block; cannot be approved | Ranking/scoring of employees; LLM evaluation of employees; emotion inference; covert monitoring |

The category is derived from the app's purpose category (`metadata.purpose_category`) against the
preset's lists; data classes and reach decide the review tier. In release 0.2 the works council
cannot change an app's category directly in the feed: it raises an objection with the reason
"should be case by case", and the owner changes the purpose category in a new release (which
creates a new feed item).

## Information feed and objection period (release 0.2)

*(Implements WC-02 and WC-05; contract §4 M8, [ADR-0040](../adr/0040-works-council-feed-and-objection-workflow.md).)*
*Works council* in the menu (group *Review*) of the console, for the roles `works_council` (may object) and
`works_council_reader` (read only).

| Purpose category of the release | What happens |
|---|---|
| In `allowed` | A feed item is published when the release is requested, with a deadline of `objection_period_days` **calendar days** (end of day, tenant time zone). |
| In `case_by_case` | A feed item "awaiting decision"; the release's review requires the `works_council` approver role. |
| In `forbidden` | The check `manifest.purpose_forbidden` blocks the release; there is no feed item. |
| Not touching any list | No feed item |

Each feed item shows the app, team, purpose, data classes, reach and audience size, the sources (as
display names), whether only aggregated data with at least k people is used, and the days left.

**Two modes** (preset `works_council.feed_mode`):

| Mode | Before the deadline | On objection |
|---|---|---|
| `hold_until_deadline` (default) | The release is **held**: it does not go live even when all reviews are done (`works_council_pending`). | The release stays held (`works_council_objection`). |
| `live_during_period` | The release may go live at once. | The live app is **frozen** (reason `works_council_objection`). |

**Deadline passes without objection:** the item becomes "deemed consented", and a held release
whose review is finished goes live automatically (trail `wc.deemed_consent`).

**The review is a step of its own.** Where the review of a version also needs the role `works_council` (in the
preset `codetermined`: every release of tier K, so every release with employee data), neither silence nor a
recorded agreement replaces that approval. The item says so and links to the open review.

**A version that was rejected, returned or withdrawn** leaves the open items. Silence on it is no consent, and
a later version does not inherit one.

**Objection** (with a reason, before the deadline): the item becomes "objected"; only two actions
lift the hold or freeze, both by the works council:

- **Withdraw my objection**: a member withdraws only their own objection. **Withdraw all
  objections by works-council resolution**: the body withdraws every standing objection, with the
  reference of the resolution, which the trail records. When no objection is left, the item goes
  back to "open" before the deadline, or to "deemed consented" after it.
- **Record agreement**: with a reference to the agreement or minutes (for example "Minutes
  2026-11-20, item 4"); the item becomes "agreed".

Objections after the deadline are refused (`objection_period_over`). The app owners read with the version
(*My apps* → app → *Versions*) until when it waits, that an objection was raised and the reason, never by
whom.

**New releases** of the same app create a new item only when the change touches the classes
`employee` or `personal`, the reach, or the purpose category; otherwise the previous consent
carries over and the item records where it came from.

**What an item shows:** the app, its stated purpose of processing, the purpose category, kinds
of data, reach, the number of people who may use the app ("users of the app", not the people
whose data is evaluated), the smallest group of people the figures cover (k), each data source
with its stated purpose, the deadline, and whether the version is held or may already be live.

**Switching the works council off** in the profile does not settle running items: they keep their
period and keep holding releases until the works council decides, and the feed stays in the menu
of works-council members until none is left.

**Notifications** to the works council: item published, deadline in two days, deemed consent;
to the owners: objection raised (`GET /api/v1/notifications`). What the owners need stands with the version.

**Mail reminder** ([ADR-0056](../adr/0056-works-council-mail-digest-through-the-gateway.md)): when
the operator switches it on (`PAPAIA_STUDIO_WC_DIGEST_ENABLED`, Helm
`mail.worksCouncilDigest.enabled`), members with `works_council` or `works_council_reader` receive

- a weekly overview (from Monday 07:00 UTC by default; daily on request) of what is open, objected
  or waiting for a decision and how many items were decided, and
- an immediate mail when a new item with an objection deadline is published (can be switched off).

A mail names the app, the purpose category, the status and the deadline, the number of users of
the app only when it is at least the minimum group size (otherwise "fewer than k"), and a link
to the feed; no names, no addresses, no reasons of objections, no data of employees. It goes to the
verified address of the member's sign-in, only inside the organisation's mail domains
(`internal_mail_domains`), and only after the member has opened the feed once. Each member
switches it off, chooses weekly or daily and the language under "Mail reminder" in the feed.
Every change and every sent mail is recorded in the trail (`wc.digest_settings_changed`,
`wc.digest_sent`, without the address). Several replicas never send a mail twice; the gateway
delivers through the same relay and TLS settings as app mail.

**Preset settings:** `works_council.enabled` (on in `codetermined` and `large`),
`works_council.feed_mode`, `works_council.objection_period_days` (at least 7 when enabled; 14 in
the built-in presets, 21 in `codetermined`). Changes follow the agreed procedure (four eyes in the
platform, plus the agreement's own rules).

### What the feed cannot do

- It cannot judge whether a purpose label is honest. The purpose category is chosen by the app
  owner and checked in review; a wrongly labelled app reaches the feed only as what it claims to be.
  Sampling reviews (`review_sample_rate`) and the works council's read role are the controls.
- It does not cover apps that run outside the platform (legacy tools); those appear in the
  legacy-tool register only to the people responsible (amnesty promise).
- Holding a release does not stop a private app its owner uses alone (reach `private` produces no
  feed item, because it affects no one else).
- Deemed consent is a procedural rule of the agreement. The platform implements it as configured;
  whether it is lawful for a given app is a question for the parties, not for the software.

## Works-council roles in papaia Studio

| Function | Release |
|---|---|
| Read role: registry, owners, scopes, purposes, versions, approvals, aggregated usage; no content, no personal logs; export for meeting documents (WC-04) | 0.1 |
| Notification on break-glass (LOG-04) | 0.1 |
| Information feed with objection period and objection with blocking effect (WC-02) | 0.2 (shipped) |
| Blocking right with justification and defined unblocking path (withdraw objection, record agreement) (WC-05) | 0.2 (shipped) |
| Agreement version visible next to preset version (WC-01) | 0.1 |

Roles can be renamed (staff council, employee representation in church organisations) or disabled
for organisations without employee representation (WC-06).

## Qualification and § 98 BetrVG

Because qualification gates author rights, the works council co-determines the implementation of
the training: training time counts as working time, modules are accessible and available in the
relevant languages, nobody is excluded, results beyond the level are not stored, expiry never
leads to consequences beyond the change freeze. The template contains a clause for each.

## Reviewer time budget

Reviews are work. The template contains a clause granting reviewers (champions, data owners) a
time budget, so that reviewing is not done on top of a full workload — a precondition for meeting
SLAs without pressure on individuals (A17).

## Using the template

1. Start from [templates/framework-agreement-template.md](templates/framework-agreement-template.md).
2. Fill the annexes from papaia Studio exports (connector catalog, preset, log classes, role list).
3. Have the draft reviewed by counsel for labour law, ideally also by the works council's expert.
4. Configure preset `codetermined` and enter the agreement version.
