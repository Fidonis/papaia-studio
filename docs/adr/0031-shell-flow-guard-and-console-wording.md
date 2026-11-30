---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3, §7, §9; ADR-0010, ADR-0020, ADR-0025, ADR-0027, ADR-0028; internal red-team and UX reviews 2026-11 (RT-6, SR-04, UX-11, UX-12, UX-15, UX-16)
informed: maintainers of the console, SDK and gateway
---

# Shell-side flow guard for links and the clipboard, and console wording rules

## Context and problem statement

The gateway labels every frame with the classes of the data it served and
checks every gateway sink against that label (ADR-0020). Two channels never
reach the gateway: external links (`ui.openLink`) and the clipboard
(`ui.copy`). Both are handled by the shell alone.

- An allowlisted host was opened with its full path and query, and with
  `allow_unlisted` the bare origin of an app-chosen host was offered. Both
  can carry data: the path and query directly, the host name through
  sub-domain labels of up to about 250 characters (which also leak through
  DNS). Wildcard allowlist entries (`*.example.com`) have the same problem.
- `ui.copy` wrote any app text to the system clipboard, without a label check
  and without a user gesture.

Separately, the UX review found that compliance and business screens showed
raw codes (`release.promoted`, `tool:demo/get_document:read`), 64-character
pseudonyms broken over two lines, navigation labels that differed from page
headings, and figures without a statement of what they count.

## Decision drivers

- No data may leave through an app; the shell must not be the weak link.
- Fail closed when the shell does not know enough.
- The shell sees every gateway call of an app, but not the result labels.
- Business and compliance readers must understand the screens without
  knowing internal codes; auditors still need the exact values.

## Considered options

1. Ask the gateway for the frame label before each link or copy (a
   `link.check`-style RPC).
2. Keep a conservative upper bound of the frame label in the shell.
3. Remove `ui.openLink` and `ui.copy`.

## Decision outcome

Chosen option: **2 now, 1 as a later refinement**. Option 2 needs no new
server contract and is never less strict than option 1: the bound is at least
the label the gateway holds. Option 3 would remove features that are safe for
apps that read no data.

### The bound

`apps/console/src/features/runner/flowGuard.ts`:

- A frame starts at `public`. The sandboxed document has no storage and no
  network, so before its first gateway call it knows nothing.
- A deep link with inner state (path, query or fragment) starts at the app's
  ceiling, because an earlier frame may have written data into the URL
  through `ui.navigate`.
- Every gateway call, answered or not, raises the bound to the app's ceiling:
  the launch answer's `session_label_ceiling` joined with the class of every
  declared source, and at least `internal` (`user.me` and the app's own store
  hold internal data). The gateway uses the same join as an app's worst case
  (`app_ceiling_label`).

### The sinks

- **Links.** At `public` the tenant decision stands. Above `public`, only
  hosts listed exactly on the allowlist open, and only at their origin
  (path, query and fragment dropped). Hosts matched by a wildcard and
  unlisted hosts are refused, and the refusal is reported as a
  `link_blocked` security event with the host only. The confirmation dialog
  shows the full requested address next to the address that will open.
- **Clipboard.** Refused above `internal`, and refused without a transient
  user activation (`navigator.userActivation.isActive`; browsers without the
  API are refused). Every successful copy is announced in the shell with the
  app's name and the number of characters.

### Console wording rules

- Navigation items use the i18n key of their page title; items that open a
  tab use the tab's label, and the page heading names the tab
  ("Data catalog · Data views"). A unit test enforces the key pattern.
- Audit trail events are shown with labels in German and English, grouped in
  the event filter, which is a select of the known kinds. The technical code
  stays in the tooltip and in the export. A test compares the list with the
  control plane's `TrailEventType`.
- Pseudonyms, checksums and object ids use the shared `ShortId` component:
  one line, full value in the tooltip, copy button.
- Figures state what they count: "Released apps" on the data-flows page,
  "all states · n released" on the overview, "n frozen · m switched off".
  A count withheld below the minimum group size reads "Few" with an
  explanation, never a dash or a false zero.
- Data flows can be grouped by data source (connector, data view, app
  storage) as well as by class, and the sharing destination explains that
  each viewer sees only what their own rights allow.
- Scopes shown to business users are sentences ("Reads data from get
  document (demo)"); the exact scope is kept in the tooltip.

### Consequences

- Good: an app that has read any company data cannot move it out through a
  link or the clipboard, independent of tenant link settings.
- Good: the guard needs no server change and is covered by unit tests and a
  runner wiring test.
- Bad: the bound is coarse. An app that has only read `internal` data but
  declares an HR source is treated as holding HR data, so its links lose
  path and query and its copies are refused. A gateway-side check of the
  real frame label (option 1) would allow more; it is deferred.
- Bad: a deep link with inner state starts at the ceiling, so links from
  such a page lose their path even when the state holds no data.
- Neutral: the catalog has no display names for connectors and tools; the
  console makes resource names readable instead. Display names in the data
  catalog are deferred to the control plane.

### Deferred

- A gateway decision for links and copies against the real frame label
  (`link.check`), and a tenant setting for the highest class that may leave
  through links (`link_max_class`).
- Display names for connectors, tools and views in the data catalog.
- An exfiltration-suite case in `tests/e2e/exfil/` for sub-domain encoding
  through `ui.openLink` against the real app-host (the console unit and
  wiring tests cover the shell decision).
