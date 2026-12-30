# Handover from papaia Data

*German version: [de/uebergabe-aus-data.md](de/uebergabe-aus-data.md).*

papaia Data hands one confirmed analysis version to Studio as a reference,
never as a copy of data (S-15, D-04). Studio turns it into a private draft in
the simple builder with one building block per proposed chart.

## Contract

- Schema: `papaia.data-handover/1`. Data's file is authoritative; Studio keeps
  a byte copy in `packages/core/src/papaia_studio_core/schema/data-handover-1.json`
  and pins its digest (SHA-256 over the RFC 8785 canonical form) in
  `data-handover-1.digest`. A copy that does not match the pin is refused at
  start of use; `make check-handover` checks it.
- The object holds identifiers, versions, chart proposals, data class, review
  status, the way back and a title. Result rows, query text and credentials
  are refused by the schema and again by Studio (`forbidden_field`).

## Flow

1. Data's interface sends `POST /api/v1/handover` with the person's token,
   exchanged for the audience `papaia-studio` by its interface client
   (`azp = papaia-data-ui`). Studio refuses a missing token (401), a service
   identity (`client_id`, 403), a foreign or second audience (401), another
   client (403) and a lifetime above 300 seconds. A schema error, unknown
   contract version or data field answers `422 invalid_input` with
   `STUDIO-HANDOVER-001`; nothing is stored.
2. A valid handover is stored once per person and idempotency key. The answer
   is `201 {draft_id, draft_url}`; the same handover again answers `200` with
   the same body. `draft_url` is
   `{public_url}/handover/{id}?from=data:analysis:<id>~<version>`.
3. The landing page (`/handover/{id}`) asks the gateway to check the handover
   (`POST /gw/v1/handovers/{id}:open`). Only the person it was sent for gets an
   answer. The gateway exchanges the person's session token for `papaia-data`
   and asks Data `GET /api/v1/analyses/{id}/versions/{version}`.
   - Data refuses (403/404): `STUDIO-DATA-003` with "Zurück zu Data"; no draft.
   - Data cannot be reached: `STUDIO-DATA-001` with "Erneut versuchen"; the
     handover stays.
   - Data confirms: the console creates the private draft with the reserved
     id (`POST /api/v1/handovers/{id}:draft`) and opens `/build/{id}?from=`.
     The control plane accepts the draft only when its `app.screens.json` binds
     exactly the metric versions of the handover.
4. The builder shows "Aus Data übernommen: <Datensatz>, Version <n>,
   <k> Kennzahlen" with "Zurück zu Data". A building block bound to a metric shows the
   binding read-only with "In Data ändern"; order, titles and chart types stay
   editable.

## Build right

Data checks Studio's build right before it offers "Dashboard in Studio bauen".
Studio checks it again (the right to create a private app under the active
preset, S-15 Nr. 2):

- `POST /api/v1/handover` from a person without build right answers
  `403 forbidden_or_not_found` with `code: STUDIO-BUILD-001` before the object
  is read; nothing is stored. Data shows its own message.
- The landing page called directly by such a person shows `STUDIO-BUILD-001`
  ("Sie dürfen in Studio noch keine Apps bauen. Es wurde nichts gespeichert.")
  with "Baurecht anfragen" and, when `PAPAIA_STUDIO_DATA_CONSOLE_URL` is set,
  "Zurück zu Data" to the analysis version named in `from=`.
- "Baurecht anfragen": Data's interface sends `POST /api/v1/build-requests`
  with the person's token (same audience and `azp` rules as the handover,
  empty body); the console uses `POST /gw/v1/build-requests` with its session.
  The answer is `202 {"state": "requested"}`, or `"not_needed"` when the
  person can build already. One request is kept per person and day; every
  person with the role `platform_admin` (mapped from the realm role
  `studio-admin` by the role mapping) sees it
  under "Meine Aufgaben" as "Baurecht für <Name>" with the link "Rollen
  vergeben (in Manager)" (`PAPAIA_STUDIO_CP_MANAGER_ROLES_URL`). The task
  item stays the shared format `papaia.task-item/1`: it names the Manager in
  `open_in` (`{"module": "manager", "target": "roles", "id": "studio"}`) and
  carries no URL; the console reads the role page from
  `GET /api/v1/build-requests/manager` (administrators only). Studio never
  assigns roles; the request closes once the person's next handover passes the
  check.

Charts become building blocks as follows: `kachel` and a chart without a dimension ->
key figure, `balken` -> bar chart, `linie` -> line chart, `tabelle` -> table.

## Dashboard runtime

A released app reads every building block bound to a Data metric with the identity of
the person who views it (S-16). The app calls `studio.data.metric` with the
binding from its `app.screens.json`; the gateway answers only a selection the
current release binds (metric id and version, dimensions, filters), otherwise
`undeclared`. It exchanges the viewer's session token for `papaia-data` (at
most 300 seconds) and asks `POST /api/v1/metrics/{id}/versions/{version}/query`.
Every viewer is one query with their own subject, so each person sees the
numbers of their own rights. Values are not stored and not cached by the
gateway; in the browser they live only in the app's frame.

Each bound building block shows "Stand: <Datum, Uhrzeit>" from Data's answer, the data
class and, for an unreviewed metric, the badge "ungeprüft" with its
explanation. "So wurde gerechnet" opens Data's evidence page. "Aktualisieren"
reads all building blocks again; the automatic refresh (off, 1, 5 or 15 minutes) is
chosen per open dashboard and works without reloading the page.

Data answers one figure per group and names the aggregate of the metric. The building block combines
groups only where that is right (ADR-0095):

| Aggregate of the metric | Several groups in one figure (key figure, category, "Sonstige") |
|---|---|
| `sum`, `count` | added up |
| `min`, `max` | the smallest, the largest |
| `avg`, `count_distinct`, one Studio does not know | no figure, but "Dieser Wert lässt sich nicht aus Gruppen zusammenrechnen. Bitte in Data ohne diese Aufteilung abfragen." |

A single group is shown as Data sent it. An aggregate set in the building block that contradicts the
metric counts like one that cannot be combined. Pie, ring and stacked bars are drawn only for sums and
counts; their table shows the groups. The unit comes from Data unless the building block names one.

The bound version stays in force. When Data has a newer version, only the
app's owners see "Neue Version verfügbar" with "Ansehen"; others get the
bound version without the notice. Failures replace the figures of the building block:

| Data answers | Building block shows |
|---|---|
| version withdrawn (409) | `STUDIO-DATA-002`, no values |
| no right (403/404) | `STUDIO-DATA-003`, no values |
| does not take the selection (422), for example too many groups | `STUDIO-DATA-005`: "Data kann diese Auswertung so nicht liefern …", without "Erneut versuchen" |
| not reachable, error, unreadable answer | `STUDIO-DATA-001` with "Erneut versuchen", no old values |

Reading Data raises the app frame's label to the data class of the answer.
An export from an app that binds Data metrics is refused with
`STUDIO-DATA-004` above `PAPAIA_STUDIO_DATA_EXPORT_CLASS_MAX`, which must be
set to the same value as `DATA_EXPORT_CLASS_MAX` in papaia Data.

## Record

Every change writes one governance-trail event with the correlation id:
`data_handover.received`, `data_handover.checked`, `data_handover.refused`,
`data_handover.drafted`, and for build requests `build_request.created` and
`build_request.closed` (subject id and day only, no name). Events carry the analysis id and version, never the
way back, a token or content. Refused tokens raise the security event
`data_handover_refused` with a stable code.

## Configuration

See `PAPAIA_STUDIO_DATA_HANDOVER_*` and `PAPAIA_STUDIO_DATA_*` in
[configuration.md](../operations/configuration.md). The handover is off by
default; the dashboard runtime reads Data once `PAPAIA_STUDIO_DATA_URL` and the
exchange settings are set.
