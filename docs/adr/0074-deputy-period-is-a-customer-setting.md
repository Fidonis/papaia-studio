---
status: accepted
date: 2026-11-20
decision-makers: product owner, papaia Studio maintainers
consulted: papaia Flow maintainers (one deputy period for the suite, FLOW-P02)
informed: operators of the add-on and of the Helm chart; works councils through the admin guide
---

# The deputy period is a customer setting

## Context and problem statement

Reviewers name deputies for holidays or absence (S2, `reviewer_deputies`). Release 0.2 capped a
period at 180 days in a database check; migration `0017_deputy_period_90_days` tightened it to 90
days, "one limit for the suite", with a `NOT VALID` check so that older entries kept their end.
Customers asked for longer periods (parental leave lasts up to three years) and some works
agreements want shorter ones. A fixed number in the API, the model, the database and the console
cannot serve both, and a number that differs between Studio and papaia Flow lets a person name a
deputy in one module that the other refuses.

## Decision drivers

- The customer decides how long a deputy may act; the product only sets sane bounds.
- Studio and Flow must always accept the same periods.
- Entries already recorded are never shortened retroactively.
- One place enforces the limit; the console shows the real bound instead of a copy of it.

## Considered options

1. Keep a fixed limit and raise it (for example to three years).
2. A tenant field in the preset (policy-as-code).
3. A deployment setting shared by the suite, read by Studio and Flow from the same variable.

## Decision outcome

Chosen option: 3. Option 1 takes the decision away from the customer. Option 2 would make the
limit a Studio-only policy that Flow cannot read, so the two modules would drift apart.

1. **Setting.** `PAPAIA_DEPUTY_MAX_DAYS` (suite-wide, whole days, default `90`, bounds `1` to
   `1095`). Studio reads it through `PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS`, which defaults to the suite
   variable; operators leave the override empty. A value outside the bounds stops the control
   plane at start with a validation error, never a silent clamp. Compose and the add-on pass
   `${PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS:-${PAPAIA_DEPUTY_MAX_DAYS:-90}}`; Helm takes
   `global.deputyMaxDays` with the override `controlPlane.deputyMaxDays`.
2. **Enforcement in the API.** `POST /api/v1/me/deputies` refuses a longer period with
   `422 deputy_period_invalid`, naming the configured number of days. The model has no period
   check any more; migration `0021_deputy_period_configurable` drops the `NOT VALID` 90-day check
   of 0017 (downgrade restores it `NOT VALID`). Deputy entries are only inserted and deleted, so a
   lowered limit never touches an existing entry.
3. **Console.** `GET /api/v1/me` carries `deputy_max_days`. The deputy form bounds the end date
   (`min` start, `max` last allowed day), names the limit in the hint and checks it before
   sending; the server's answer stays authoritative.
4. **Flow.** FLOW-P02 proposes that papaia-flow reads the same variable with the same bounds and
   the same "never shorten" rule.

### Consequences

- Good, because a customer can allow parental leave or restrict deputies per works agreement
  without a release, and both modules agree.
- Good, because the limit lives in one place (the API) and the console shows the real value.
- Bad, because the database no longer guards the period on its own: a direct insert bypassing the
  API could store any period. Only the control plane writes this table.
- Bad, because a setting per installation is not per tenant; a multi-tenant installation shares
  one limit. A tenant field can follow if a customer needs it.

### Confirmation

`services/control-plane/tests/test_reviewer_deputies.py` (default 90 days, 1095 days accepted and
1096 refused when configured, a lowered limit keeps recorded entries, `/me` reports the limit),
`test_security_profile.py` (suite variable, override, bounds),
`test_migrations_roundtrip.py` (0021 keeps entries and drops the check; downgrade and upgrade),
console tests for the form bounds, and the deploy tests for Compose, add-on and Helm wiring.
