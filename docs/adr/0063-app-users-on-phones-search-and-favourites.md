---
status: accepted
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: ADR-0024 (console design system), ADR-0057 (offline queue), ADR-0059 (console look), spec 5.3 (visibility), works-council requirements on usage data
informed: console and control-plane maintainers
---

# App users on phones: touch targets, search, tour, frame bar, favourites, offline and reports

## Context and problem statement

A usability review of the app users' side (people who open apps, not build them) on phones,
tablets and a touch kiosk found that the console was built for a mouse:

* Every control on a phone was under 44 px (`--control-sm` 28 px, `--control-md` 34 px, radios
  16 px). There was no rule for coarse pointers at all.
* The catalog search matched exact substrings: "Bingo" found the app, "Weihnachts Bingo",
  "bingo weihnacht" or "bngo" found nothing. It needed Enter, and the filter list "purpose" showed
  whole sentences in mixed languages; data sources appeared as keys ("invoice-kpis").
* The guided tour started by itself with 14 to 16 steps, also for people who only use apps, and
  also after someone arrived through an app link.
* On a phone the frame bar took 100 of 664 px (15 %) and grew to 252 px when expanded.
* There were no favourites and no "recently used"; with nine apps a phone user scrolled nine
  screens to reach the last one.

Favourites and "recently used" need storage. Kept in the browser they are lost on the next device,
which is the normal case for shift workers who share devices or switch between a terminal and a
phone. Kept on the server they are personal data about how people use apps, and works councils
watch any such data closely.

## Decision

### Touch targets

`--target-touch` (44 px) is a new token. Under `@media (pointer: coarse)` the control tokens
`--control-sm/md/lg` become `--target-touch`, so every button, input and select follows. Controls
sized by padding or fixed boxes (checkbox and radio rows, switches, tabs, menu items, listbox
options, chips, the combobox clear button, copy buttons, sidebar rows) get their own coarse-pointer
rule; for checkboxes and radios the whole row is the target. Fine pointers keep the compact sizes.
The whole catalog card opens the app (stretched title link); its other controls sit above it.

### Search

The control plane searches word by word (`services/search.py`): case, accents and the umlaut
transcriptions (`ae`, `oe`, `ue`) are folded on both sides, non-letters break words, every query
word must occur (also inside a compound word; words of six letters or more may span a hyphen), and
words of four letters or more tolerate one edit (two from eight letters, transpositions count as
one). Name hits rank before other exact hits, tolerant hits come last; the page token carries the
rank. A linear scan is enough: the candidates are the apps the caller may open.

`GET /apps/catalog/suggestion?q=` builds a "did you mean …" from the words of the visible apps'
names and descriptions; it can never reveal a hidden app. The console searches while typing
(300 ms debounce, the history entry is replaced), offers "best matches" as the order of a search,
shows data sources in readable form and drops the purpose filter (the search covers the purpose).

### Tour

People without any builder, reviewer, works-council or administration part get the short tour
(`brief` steps, at most four). Reviewers see their part right after the welcome. A page load that
began on an app (`/a/...`) never starts the tour, also not on the catalog afterwards: the runner
notes the arrival in module state, so it lasts exactly one page load. When the tour ends and
nothing had focus before, focus goes to the page heading (else `#main`), never to `<body>`.

### Frame bar on phones

Up to 40 rem the frame bar is one line of about 48 px: back, app name, the automated-system notice
in short form (its full text for screen readers, LLM-06), offline state, kiosk switch and a details
button. Accountability, approval, data classes, data access and the actions open in a bottom sheet,
a native modal dialog that returns focus to the button. The notice is repeated in full in the sheet.

### Favourites and recently used

One table `personal_apps` (migration 0016) holds both lists (`kind` `favourite` or `recent`).

* **Only the person.** `/me/apps`, `PUT|DELETE /me/favourites/{app_id}` and
  `DELETE /me/recent-apps` act on the caller's own subject; there is no parameter for another
  person, and no report, export, owner view or trail event reads or writes these rows.
* **No usage log.** "Recently used" is the last eight apps opened, ordered by a per-person counter.
  No time, no count; every launch trims the list.
* **No oracle.** Starring an app the caller cannot open answers the same 404 as an unknown id; the
  lists return only apps the caller can open now.
* **Recorded where access is decided.** The launch endpoint notes the use after the launch was
  allowed and the app is not killed, so nothing else can enter the list.
* **Transparent and erasable.** "My data" shows both counts and clears the recent list; the rows go
  with the app (foreign key) and with the person when they leave (`handle_leaver`).

The catalog shows "Favourites" and "Recently used" strips at the top while no search or filter is
set; cards and the frame bar have a star (`aria-pressed`, a stable name, filled when on).

### Offline hints

App bundles stay uncached (ADR-0057), so no app opens offline; the console now says so instead of
failing silently. The service worker precaches a static, script-free, bilingual `/offline.html`
and answers a navigation with it when neither the network nor the cached shell is there. Catalog
cards say "Needs a connection" while the browser is offline, the offline dialog starts with what
does not work, and a kiosk session (no queue) still shows "No connection". The manifest adds PNG
(192, 512), maskable and apple-touch icons.

### After a problem report

The dialog says what happens next: the owners get the report without the reporter's name, a
suspicious report also goes to the security team, the status can be followed under "My reports"
(`/me/reports`), and urgent cases go to the helpdesk with the support code.
`GET /me/problem-reports` finds the caller's reports by their own trail pseudonym, which the report
already stores, so no new link between person and report is kept. It answers category, status,
support code and dates, never the message, at most 50 reports, and names the app only while the
caller can still open it.

## Consequences

* Good: every control reaches 44 px on touch screens without making the desktop console sparse.
* Good: typical searches succeed, and an empty result offers a way forward.
* Good: favourites follow the person to every device, without giving anyone else a view of usage.
* Neutral: the per-person counter is still personal data; it is minimal, visible in "My data" and
  deleted with the person. Turning "recently used" off entirely is not offered yet.
* Bad: the search is a scan per request; a tenant with thousands of visible apps would need an
  index (not expected for internal apps).

## Confirmation

* `apps/console/test/touchTargets.test.ts` checks the coarse-pointer tokens and rules.
* `services/control-plane/tests/test_catalog_search.py` and `test_console_routes.py` cover folding,
  ranking, typos, paging, suggestions and the visibility of suggestions.
* `test_console_routes.py` covers favourites per person, the 404 for hidden apps, the recent list,
  its trimming, "My data" counts and the deletion for leavers.
* `test_console_routes.py` covers "My reports": only the caller's own reports, no message, status
  after resolving, no app name after losing access. `test/features/myReports.test.tsx` and
  `test/device/offlineHints.test.tsx` cover the dialog, the list and the offline hints.
* Console tests cover the live search, the strips, the star, the short tour, the deep-link rule, the
  focus fallback and the frame bar sheet (with axe).
