# FLOW-P02: one deputy period for the suite from `PAPAIA_DEPUTY_MAX_DAYS`

| | |
|---|---|
| Target | `papaia-flow` |
| Status | draft, not filed; the Studio side is implemented (ADR-0074) |
| IDs | Studio ADR-0074, migration `0021_deputy_period_configurable` |
| Dependencies | none; the variable is set by the platform (`.env` of the core) or left unset |
| Patch | follows when the Flow maintainers agree |

## Problem

Studio and Flow both let people name a deputy for a period (holidays, absence). Until now both
used a fixed limit (Studio 90 days). The product owner decided that the longest deputy period is
a **customer setting**, not a product constant: parental leave can last up to three years, and a
customer with a works agreement may want a shorter limit. When Studio and Flow disagree, a person
can name a deputy in one module that the other refuses, or a deputy acts longer in one module
than in the other.

## Proposal

1. Flow reads the suite-wide variable `PAPAIA_DEPUTY_MAX_DAYS`: whole days, default `90`, allowed
   `1` to `1095`. A value outside the bounds or not a whole number stops the start with a clear
   message (no silent clamping).
2. Flow may offer its own override variable (as Studio does with
   `PAPAIA_STUDIO_CP_DEPUTY_MAX_DAYS`), whose default is the suite variable. Operators are told
   in the documentation to leave the overrides unset so that both modules are always equal.
3. The limit is checked when a deputy entry is **created**. Entries recorded under a longer limit
   keep their end and are never shortened retroactively. A database constraint with a fixed
   number must not duplicate the setting (Studio dropped its check constraint for this reason).
4. The configured limit is readable for the user interface (Studio: `deputy_max_days` in
   `GET /api/v1/me`), so the date picker shows the real bound and the error text names it.
5. The refusal keeps the existing error code; the message names the configured number of days.

## Acceptance criteria (tests)

- Without the variable the limit is 90 days.
- With `PAPAIA_DEPUTY_MAX_DAYS=1095` a period of 1095 days is accepted, 1096 days refused.
- With `PAPAIA_DEPUTY_MAX_DAYS=0` or `1096` or `abc` the service does not start.
- An entry created under a longer limit keeps its end after the limit is lowered.
- Studio and Flow started with the same environment accept and refuse exactly the same periods.

## Security impact

None on the security model: who may be a deputy and what a deputy may decide do not change. A
longer period means a deputy can act longer; it is the customer's decision and is visible in the
deputy list and the governance trail of both modules.
