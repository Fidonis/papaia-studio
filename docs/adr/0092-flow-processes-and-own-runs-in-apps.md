---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0035 (four eyes), ADR-0071 (apps start Flow workflows), ADR-0077 (Flow steps and runs), ADR-0091 (links from the platform catalog)
informed: papaia-flow maintainers, authors of apps with requests, administrators, data protection officers
---

# Processes of papaia Flow in the builder, and own runs in apps

## Context and problem statement

An author who wants a request form has to know the technical name of a workflow, its input fields
and an administrator who writes two configuration documents. A colleague who sent a request sees a
run number and nothing afterwards. Flow already answers both questions for the signed-in person:
which workflows they may start, with input schemas, and the state of a run. Studio did not ask, and
where it asked it read other shapes than Flow sends: an approved or rejected request showed as
"completed".

## Decision drivers

- Flow decides who may start what. Studio must not open a way around it or tell more than Flow does.
- Every workflow an app may start stays a decision of two administrators.
- Studio keeps as little as possible about requests of people; state and content are Flow's.
- A refusal says what the person can do, without a text of another system.
- Without Flow every page works and says so quietly.

## Considered options

1. Read the list from Flow as the person; administrators enable single workflows; Studio keeps
   which runs a person started and reads their state from Flow.
2. Let apps start every workflow the person may start.
3. Ask Flow for all runs of the person and filter them by the origin label.
4. Copy the state of runs into Studio.

## Decision outcome

Option 1.

- **Processes.** `GET /gw/v1/flow/processes` lists what Flow names to this person, joined with the
  approved start targets. The input schema becomes fields a form can offer; what does not fit is
  named, so the author sees it before colleagues do. Secret fields are never offered.
- **Enabling is a request.** An author with the build right asks for a process of their own list.
  The title comes from Flow, so nobody can file a request under a misleading name. There is one open
  request per workflow. Platform and connector administrators see it; it is a task for platform
  administrators, because only they may propose and approve the target. It closes when a start target is
  in force, when it is declined with a reason for the person who asked, or after 90 days without an
  answer. The building block shows the last answer. Studio enables nothing by itself.
- **A target needs no address.** `url` and `connector` may be left out, both or neither. The gateway
  then uses the platform's Flow. An address comes from the platform catalog or from documents with
  four eyes, never from an app.
- **The channel `flow` is open when the platform offers Flow**, also with sending switched off.
  Webhooks and mail stay governed by their switches, and an explicit off closes Flow too.
- **Own runs.** After a start the gateway stores run id, app, target, person and time. `flow.runs`
  answers them with the state Flow gives this person now. If storing fails, the start still counts.
- **A run state has the class of its target.** `flow.run` and `flow.runs` raise the frame to the target's
  `max_class`, at least `internal` and at most `personal`. Raising to `personal` in every case would stop
  the request form beside the list for each target that takes `internal` data only.
- **The delegation is granted in a new tab.** When Flow wants one, the shell shows a link to Flow's page
  from the catalog (`GET /gw/v1/flow/delegation`): the app frame cannot open windows, and leaving the tab
  would lose the entries.
- **One table for refusals** turns Flow's codes into Studio's reasons, with rules per field but
  without values, foreign names or texts.
- **A call key names its document.** Apps number their calls from one after every load. The frame is
  part of the idempotency key, so a request after a reload is a new one.

### Privacy

- Stored per run: run id, app, target, person, time. Not stored: input, title, state, decision,
  names. Kept 90 days, part of the person's export, erasable on its own. The run itself is Flow's
  record and is not touched.
- Nobody but the person reads the list: no administrator route exists.
- An enabling request stores the person by subject. The builder learns that a request is open, not
  who made it; the person who asked learns the answer. An open request ends after 90 days, a closed one
  is deleted 90 days later; the person's export and summary list both. The governance trail keeps the
  event with a pseudonym, never the reason.

### Consequences

- Good, because a request form needs one document of two administrators and no technical knowledge.
- Good, because states and decisions are always Flow's current ones.
- Bad, because a list of 20 runs is up to 20 reads in Flow; four run at the same time, and an
  unreachable Flow is asked no further.
- Bad, because runs started before this release or while the control plane was down are not listed.
- Neutral, because Flow has one title per workflow; Studio shows it in both languages.

### Confirmation

Gateway tests with Flow's real shapes: app id and slug, foreign apps, decision forms, votes, every
code with its reason and no text of Flow in answer, log or records, field errors, correlation id
equal to the audit row, targets without address with and without Flow, the four routes, own runs.
Control-plane tests: one open request, build right, closing by target or decline, own runs only,
90 days, erasure, and migrations 0033 and 0034 on a filled database. SDK tests for the new shapes.

## Pros and cons of the options

### Option 2

- Good, because nobody has to enable anything.
- Bad, because a changed app could start any workflow of everyone who opens it.

### Option 3

- Good, because Studio stores nothing.
- Bad, because Flow's relay offers no list of runs, and a label is not an identity.

### Option 4

- Good, because the list is one query.
- Bad, because a copied decision can be outdated, and personal data exists twice.
