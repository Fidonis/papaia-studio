---
status: accepted
date: 2027-01-01
decision-makers: papaia Studio maintainers
consulted: ADR-0077, ADR-0092, ADR-0104, ADR-0113; papaia Flow ADR 0234, ADR 0235, ADR 0236
informed: app authors, administrators of papaia Flow
---

# Workflows that use an app, requests for workflows and the waiting step come from Flow

## Context and problem statement

Three gaps between Studio and papaia Flow showed in the usability rounds of release 0.4:

1. The list of workflows of an app (ADR-0113) knows from the release which workflows the app
   starts. For the other direction, a step the app serves (ADR-0077) or a run that assigns the
   app's entries (`assign_entry` of `studio.api`), it could only say "set in papaia Flow".
2. An entry handed over to a workflow showed "waiting for a decision", whatever the run waited for.
3. "Request a workflow" for a workflow that does not exist yet ended in a text to copy, which
   reached the people who build workflows by mail or chat and was not tracked.

papaia Flow 0.4 answers all three for the signed-in person (Flow ADR 0234, 0235, 0236). Studio 0.4
must still work with Flow 0.3, which has none of these routes.

## Decision drivers

* Flow decides who may see a workflow or a request; Studio shows Flow's answer and keeps no copy.
* No error page, no new setting: without the routes Studio behaves as before.
* One call from the overview, a bounded number of calls to Flow.
* Flow's texts reach people only where they are meant for them, as plain text.

## Decision outcome

**Workflows that use an app.** The console sends `POST /gw/v1/flow/app-uses` with up to 50 apps
(`id`, `slug` and whether the release has a link `task` or `assign`). The gateway asks Flow's relay
as the person, at most four calls at a time and 15 seconds in all:
`GET /api/v1/studio-apps/{ref}/workflows` for the id and for the slug of each app that serves a
step, and `GET /api/v1/catalog-operations/studio.api/assign_entry/workflows` once for all apps with
entries to assign. A step of the operation counts for an app when it fixes the app by id or slug,
or when the app comes from the run (`app: null`) and the app has entries to assign; the console
says "the app is known only while it runs" then. It is a `POST` only because it names the apps;
it reads and changes nothing. The answer has a `state` (`ready`, `absent`, `stopped`, `unavailable`,
`unsupported`) and always status 200. The list of an app and the overview name the workflows with
their titles, linked to Flow's console; every other state keeps "set in papaia Flow".

**Requests for workflows.** `GET /gw/v1/flow/workflow-requests` lists the person's own requests
(Flow's `GET /api/v1/me/workflow-requests`): title, description, state (`open`, `accepted`,
`declined`, `done`), the reason or note of the people who decided, and for a done request the
workflow, where the person may see it. `POST /gw/v1/flow/workflow-requests` sends a request
(title of one line, description of at most 4000 characters, the app if the dialog was opened from
one) to Flow's `POST /api/v1/workflow-requests` with the origin `Studio / <app>` (or `Studio`) and
`Idempotency-Key: studio-request-<sha256 of session and attempt>`: the console names each attempt
with a new UUID, so a repeat of the same attempt files one request. Flow's refusals become Studio's
reasons `flow_request_invalid`, `flow_request_limit` (20 undecided requests per person) and
`flow_requests_unsupported`. The dialog "Request a workflow" offers "Send request" when the list
answered `ready`, and the overview shows "My requests"; otherwise, or when the send meets a Flow
without the route, the text to copy stays.

**The waiting step.** `parse_run` reads `waiting_step` of `GET /api/v1/runs/{run}` while a run
waits. Title (one line, control characters removed, at most 120 characters) and kind (`approval`,
`form`, `signal`, `timer`, `retry`, `other`) travel to the app as `waiting_step` of `flow.run`,
`flow.runs`, `flow.entries` and the hand-over of a confirmation; the step's id stays in the
gateway. The blocks say "Waiting for: <step>" ("Wartet auf: <Schritt>"), for a retry "Trying again
shortly: <step>". A missing or malformed field is no step and never makes a run unreadable.

**Older Flow.** The relay of Flow 0.3 answers a route it does not forward with `404`
(`FLOW-RELAY-NOT-FORWARDED`) or `405`. The reference and request routes of Flow 0.4 never answer
`404` for "nothing found" (an empty list instead), so `404`, `405` and `501` there mean
`unsupported`. A Flow refusing the person's token is `unavailable`, never an ended console session.

### Flow's texts

Until now no text of Flow reached a person through Studio. Three kinds do now, each written for
that person: the title of a workflow and of its waiting step (part of the workflow's version, the
same the person reads in Flow's run tree), and the reason or note the people who build workflows
give to a request. They are read as plain text, bounded, with control characters and direction
marks removed, and rendered as text, never markup. Refusal texts of Flow stay out, as before.

### Limits

* Flow compares a step's `studio_app.app_ref` exactly. A step that names `<id>:<n>` or
  `<slug>:<n>` (lowest release number, ADR-0077) is not found by id or slug and is not listed.
* The overview asks about the first 50 apps with such links; the rest keep the earlier words.
* Flow shows the version the library shows (active, else newest) and at most 200 workflows per
  answer; the console says when there are more.
* The title of a waiting step adds nothing to the frame label: it is metadata of the workflow's
  version, not a value of the run. Notes keep raising the label (ADR-0113).

### Consequences

* Good: the direction "workflow uses app" is visible with the person's own rights, and requests
  for workflows reach Flow's inbox with their state visible in Studio.
* Good: nothing changes for Flow 0.3; no setting, no migration, no change in the control plane.
* Neutral: the new gateway routes are console routes like those of ADR-0092 (session, no shared
  terminal, CSRF for the two `POST`, the same per-person bucket). They are no routes of the control
  plane, so the step-up table of the shell (`channels.STEP_UP_RULES`) is not concerned; a request
  goes live nowhere, the people who build workflows decide in Flow.
* Neutral: the suite stand-in offers the new routes; `SUITE_FLOW_VERSION=0.3` switches them off to
  try the earlier way.

## Rejected options

* **Asking Flow from the control plane.** It has no token of the person; Flow's answer depends on
  the person's rights.
* **One call per app from the browser.** The overview would spend the person's bucket and Flow's
  capacity on dozens of calls.
* **Keeping the copied text beside the real request.** Two ways for the same thing; the copied
  text stays only where Flow takes no request.
