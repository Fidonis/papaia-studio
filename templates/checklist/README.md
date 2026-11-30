# Template: checklist

A grouped checklist with progress, kept in the app store and shared by
everyone the app is visible to. Suits onboarding, month-end closing and other
recurring procedures.

| | |
|---|---|
| Permissions | `store:items` |
| Store | table `items` (class `internal`, no personal columns) |
| Risk tier as shipped | G, private reach (T once shared with a team) |
| SDK calls | `user.me`, `store.query/insert/update/delete`, `ui.setTitle` |

## Behaviour

- Ticking a step updates the row immediately and rolls back if the store
  refuses (for example after a kill switch).
- Steps are grouped by the free-text `section`; existing sections are offered
  as suggestions.
- Deleting asks for confirmation (`window.confirm`, allowed by the sandbox).
- Loading is paged and bounded (10 pages of 1,000 rows).

## Adapting

To keep one checklist per run (for example per new employee), add a `run`
column and filter with `where: { run: … }`. Keep names of people out of the
table unless you also set `retention_days` and mark the column `personal`.
