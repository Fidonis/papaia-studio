---
status: accepted
date: 2026-12-30
decision-makers: papaia Studio maintainers
consulted: ADR-0023, ADR-0057, ADR-0117
informed: administrators, app owners
---

# Every app has a storage budget for its entries and its photos and files

## Context and problem statement

Apps keep entries in their store and, since ADR-0117, files beside them. Nothing bounded how much
one app keeps. A careless or broken app, an import gone wrong or a form people use for uploads
nobody planned for can fill the database of the whole installation and slow every other app.
Administrators already set monthly LLM token budgets per app and team (ADR-0023); they need the
same lever for storage.

## Decision drivers

- One lever per app, with a default for all apps, set where administrators already set budgets.
- Enforced in the gateway, at the write, with a clear message for the person and nothing half saved.
- What an app keeps is counted where it is, so retention, erasure and deletes count without extra
  bookkeeping.
- No change for installations that never touch the setting, and no new start-up risk.

## Considered options

1. Two new kinds in the existing quota table (`store_rows`, `file_bytes`), sent to the gateway in
   the policy bundle like LLM budgets, counted in the database and checked at insert and upload.
2. PostgreSQL quotas per schema (tablespace sizes, row-level triggers).
3. Counting writes in the gateway (a counter per app).

## Decision outcome

Chosen option 1. It reuses the quota table, the quotas page and the bundle. Option 2 bounds bytes on
disk, not what an administrator can read and compare, and needs database privileges the gateway
does not have. Option 3 drifts from the truth whenever rows go another way (retention, erasure,
restore).

### Limits

- `store_rows`: entries the app keeps in all its tables for the organisation.
- `file_bytes`: bytes of its photos and files.
- Ids `store_rows:default_app`, `store_rows:app:<app id>` and the same for `file_bytes`, on
  `PUT /api/v1/quotas/{id}` (platform administrators; trail event `quota.changed` with the kind).
- Without a row the platform default applies: 1,000,000 entries and 1 GiB per app. Removing a
  default returns to it; removing an app's limit returns the app to the default
  (`DELETE /api/v1/quotas/{id}`, the button "Reset to default" on the quotas page; removing a
  limit that is not set is no error). Storage budgets are never unlimited; a large number serves
  the same purpose.
- The route is direct like the LLM budgets, not four-eyes: a budget limits volume and cost, not
  what data goes where. Lowering a limit never deletes anything; it only stops new writes.

### Enforcement

- The policy bundle carries storage limits only where they differ from the platform default
  (`app_store_rows`, `app_file_bytes`, `store_rows`, `file_bytes` in `budgets`). An installation
  that never sets one sends the same bundle as before.
- `store.insert` without a key refuses rows above the limit with `quota_exceeded` and the reason
  `storage_quota_exceeded` before anybody is asked to confirm anything. A keyed insert (offline
  replay, a process start) above the limit may be the resend of a stored entry: it still gets the
  ids of its first delivery, and a new one is refused without rows or a receipt. Because the gateway
  only knows which it is at the write, a keyed insert that hands over to a process asks the person
  to confirm first and is refused afterwards.
- Photo and file uploads are refused the same way before anything is stored.
- The gateway counts what an app keeps in the database (rows of the app's tables for the
  organisation, sum of attachment sizes) and keeps the count for 60 seconds. Between two counts,
  each write reserves its rows or bytes on that count right before it runs and gives them back
  when it stores nothing (refused, duplicate, refused or infected file). Deleting entries makes
  room at once on every replica: the next write counts again.
- Amended 31 December 2026 (security review 2026-12-30): with PostgreSQL the count lives in
  `gateway.app_storage` (gateway migration 10), shared by every replica, and a reservation is one
  conditional `UPDATE … SET rows = rows + n WHERE rows + n <= limit`. Replicas writing at once
  therefore cannot pass a limit together. This is not option 3: the shared count is re-based on
  the measured count every 60 seconds and after deletes, so retention, erasure and restore are
  picked up as before. A count taken while other writes are reserved but not yet committed misses
  those rows; the overshoot is bounded by the writes in flight at the moment of a count (at most
  one request's rows or one file per concurrent request), not by what is written in a minute.
  Without a database (one process) the count is kept in memory with the same reservations.
- The shell keeps an offline entry refused for the budget in its queue (until it expires after 72
  hours) instead of dropping it.

### Use

With its usage report, and within a minute of a write or delete of an organisation's apps, the
gateway sends the absolute numbers per app to `PUT /internal/v1/tenants/{tenant}/storage-usage`
(table `app_storage_usage`, alembic 0041); an older control plane answers 404, which the gateway
ignores. The quotas page lists the defaults and every app with a limit of its own or reported use:
use, the limit that applies, whether it comes from the default; file budgets in megabytes, below
one megabyte in kilobytes.

### Consequences

- Good: one app can no longer fill the installation's database; administrators see what each app
  keeps.
- Good: no change for installations that leave the defaults; nothing to migrate.
- Bad: an app that already keeps more than its limit takes no new entries until entries are deleted
  or the limit is raised; the message says so.
- Bad: counting rows costs one `count(*)` per table of the app per minute when it writes; for very
  large tables this is noticeable. A write costs up to three single-row updates of
  `gateway.app_storage` (the early check before a confirmation and the reservation).
- Bad: the bundle names storage limits once an administrator sets one; a gateway older than the
  control plane then refuses the bundle. Upgrade the gateway with or before the control plane, as
  the shipped Compose, Helm and add-on deployments do.
- Neutral: a file replaced in an entry keeps counting until retention removes it (ADR-0117).

### Confirmation

`services/gateway/tests/test_storage_budget.py` covers the bundle defaults, the meter, the row
limit with a keyed resend and a refused new key, deleting to make room, photos and files against
the file budget, two replicas with their own connection pools writing at once against one limit
(and the overshoot without a shared count) and the usage report; the control plane test covers ids, defaults, the bundle and
the usage route; the console test covers the quotas page.
