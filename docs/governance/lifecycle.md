# App lifecycle

Most sprawl does not come from building tools but from leaving them behind: no owner, no version,
no inventory, uncontrolled data flows. papaia Studio's lifecycle therefore continues after release
(spec §6.4).

## States

```
draft ──► in_review ──► released ──┬──► frozen    (read-only; change and publish blocked)
  ▲            │                   ├──► archived  (not runnable; restorable by owner)
  └── rejected ┘                   └──► killed    (stopped by kill switch)
```

- Releases are immutable. A change is always a new draft and a new release.
- `frozen` keeps the app usable read-only: store writes are denied, reads continue. Used for
  leaver handover, missed recertification and expired owner qualification.
- `archived` apps keep their data until retention ends; the owner can restore them (GOV-14).
- `killed` is an emergency state; see [Kill switch](#kill-switch).

## Owner model

From team visibility upwards (GOV-11):

| Element | Rule |
|---|---|
| Team | Container that owns the app (from IdP group) |
| Accountable person | Named natural person, qualified for the app's tier |
| Deputy | Named natural person, qualified for the app's tier |

The platform continuously checks that at least two qualified owners exist for shared apps. If not,
a handover task is created (see below). Private apps have one owner.

## Joiner–mover–leaver

Source: IdP via periodic sync (0.1) or SCIM endpoint (0.2) (GOV-12).

| Event | Effect |
|---|---|
| Deactivation (leaver) | Handover task to the team and deputy; deadline (default 30 days); after deadline: freeze |
| Department change (mover) | Handover task if team ownership no longer fits |
| Qualification expired | App-related handover task to the team without stating the reason |
| Private apps of leavers | Archived after deadline; data deleted per retention |

Notifications are app-related ("App *Shift plan* needs a new owner") and never state why
(works-council requirement).

## Recertification

| Tier | Cycle |
|---|---|
| G, T | Yearly |
| H, K | Half-yearly |

The owner confirms purpose, audience, scopes, retention and criticality. No answer ⇒ reminder,
escalation to the team lead, then freeze. A coverage report (share of apps recertified on time)
is part of the metrics (GOV-13, MIG-09). Approvals also expire with the cycle.

## Inactivity

After 90 days without use, the owner receives a reminder with one-click options (GOV-14):

- *Keep* (resets the timer),
- *Seasonal — check yearly* (for year-end, inventory or event tools),
- *Archive*.

No reaction ⇒ archive after a second reminder.

## Criticality

*(Resolves RF-07.)* From tier T, `metadata.criticality` is mandatory (GOV-19):

| Value | Meaning | Platform behaviour |
|---|---|---|
| `low` | Inconvenient if unavailable for days | — |
| `medium` | Business process slows down; workaround exists | Shown in kill-switch impact preview |
| `high` | Business process stops | Emergency contact required; read-only emergency export of last snapshot (OPS-12); highlighted in kill-switch preview; listed in BIA export |

papaia Studio runs as a single active instance by default. **Processes that cannot tolerate an outage
of the platform belong only on an HA deployment** (see
[installation.md](../operations/installation.md#high-availability)) or not on papaia Studio at all.

## Kill switch

Hierarchy: tenant, app, release, owner, connector, view, scope (spec §6.5, OPS-01).

| Property | Value |
|---|---|
| Effect | Gateway denies with `killed` within ≤ 2 s; app session context revoked; shell shows a plain-language notice. Module code `STUDIO-HALT-001` for an app-wide switch (tenant, app, release, owner), `STUDIO-SOURCE-004` for a switch on a connection (connector, source, view); other connections and app tables keep working |
| Role | `killswitch` |
| Four eyes | Not required to trigger; confirmation within 48 h, otherwise escalation. While the platform four-eyes setting is on, a different person confirms; while it is off, the person who triggered it may ([four-eyes.md](four-eyes.md)) |
| Target | Chosen by name for app, release, owner, connector, source and view; an id can be pasted. `GET /api/v1/killswitches:targets` gives the role `killswitch` names and ids only, and people only while they own an app; the inventory, the account list and the catalog stay closed to it. Confirmed by typing the name; for the whole tenant by typing its identifier |
| Open screens | An open app asks about every 10 s whether it was stopped (tenant, app, release, owner) and shows the notice after at most about 12 s without a call of its own; the gateway refuses its calls within 2 s all the same; see below |
| Impact preview | Number of affected apps and users (aggregated), criticality `high` apps listed by name |
| Lifting | Two calls (KE-15): one requests with a reason (`kill.lift_requested`), a second completes it (`kill.lifted`); the switch stays active until then. While the platform four-eyes setting is on, the requester and the person who triggered the switch cannot complete it, under any of their accounts (`four_eyes_required`, `kill.lift_denied`); while it is off, they may, and `kill.lifted` carries `selbstfreigabe: true` |
| Scope revoke without republish | Kill at `scope` or `view` level keeps the app, removes one capability (DAT-08) |

Runbook: [incident-response.md](../operations/incident-response.md#kill-switch-runbook).

**Open screens.** The question of an open app is part of `GET /gw/v1/halt`, which every visible page
asks anyway, every 9 to 11 s; an open app costs no request more. The gateway answers from memory and
reads the session from the database only every 30 s
([ADR-0111](../adr/0111-an-open-page-is-not-activity.md)). It resolves the release only while a switch on a person is
active. Hidden tabs and devices without a network ask nothing and ask at once when they are back. Only
a plain `true` counts as a stop: a failed question or `null` leaves the app on the screen, and the
display view says that its figures may be out of date. A display opens the app again by itself after
the stop was lifted. A switch on a connection shows with the next call of the app.

## Platform halt

The platform's emergency halt (`papaia-ctl halt set|clear` on the host) stops the whole
installation, Studio included. The add-on mounts the platform's `state/` folder read-only at
`/run/papaia-halt` (`PAPAIA_STUDIO_HALT_DIR`). The gateway looks at `halt.json` before every
write, send and delete (app tables, write and delete tools, mail and webhooks, completing a flow
task), every model call (apps and builder) and every flow start, and refuses with `killed`,
reason `platform_halt` and module code `STUDIO-HALT-002`. Reading, exports for the person and
`task.context` stay possible. The builder counts as writing too: applying a builder proposal
(a commit to the app's draft) and preparing a draft for an assistant (a model call) are refused
the same way; opening an already prepared draft only reads it and stays possible. Platform notices
are not claimed while the halt holds; they go out once after it is lifted. Every signed-in console
surface shows the fixed notice (`GET /gw/v1/halt`, asked about every 10 s): the shell pages, the app
runner, the Flow task page and the kiosk start page. The signed-out kiosk and enrolment pages
cannot read the flag (it needs a session) and offer no app action; the gateway still refuses
there what it refuses everywhere. A file that cannot be read or has another format, and a missing folder, count as an active
halt. Studio's own kill switches stay and are checked in addition.

The same folder holds the write lock of a platform update (`write-lock.json`). While it is active,
writes, sends, deletes and flow starts are refused with `unavailable`, reason `platform_update` and
module code `STUDIO-HALT-003`; reading, signing in, model calls and setting an emergency stop go on,
and the console shows a quiet line instead of the red notice
([ADR-0100](../adr/0100-platform-updates-and-complete-erasure.md)).

## Forks

A fork copies code only — no data, approvals or scopes. It starts as draft, records its origin in
the inventory, and the new owner's qualification is checked (GOV-15).

## Decommissioning

1. Owner archives or the lifecycle archives the app.
2. Export of store data offered to the owner (and to the emergency contact for `high`).
3. Data deleted at end of retention; deletion recorded in the deletion journal.
4. For migrated legacy tools: decommissioning evidence in the legacy-tool register (MIG-07).

## Legacy tools

The legacy-tool register (MIG-01) records tools that are not hosted on papaia Studio — spreadsheets
with macros, desktop databases, low-code apps, external web apps, chat-assistant artefacts — with
owner, location, data class and target date. Owners, recertification and exports work the same as
for hosted apps, so the inventory is useful before any app is hosted (STA-06, resolves RF-01).
