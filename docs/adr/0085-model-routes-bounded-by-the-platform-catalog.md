---
status: accepted
date: 2026-11-25
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia core maintainers (model gateway, platform catalog), operations
informed: operators through deploy/papaia-addon/README.md, docs/guides/de and the CHANGELOG
---

# Model routes are bounded by the class of their alias in the platform catalog

## Context and problem statement

Studio decided which data class may reach a language model from its own LLM catalog alone
(control-plane table `llm_models`, one `max_class` per backend). In the papaia stack every model
call goes through the platform's model gateway, and the core now publishes the class each alias
is cleared for in the platform catalog (`platform/services.json`, block `models`, `max_class` per
alias, `internal` unless the operator decides otherwise). The platform decision is that modules
take the class of a route only from there (`Fidonis/papaia` ADR 0031, no. 2).

On a default installation the catalog lists `papaia-chat` at `internal` while Studio's seed said
`confidential`: an app could call `llm.chat` with data of a `confidential` source, the policy
allowed it, and the prompt reached the model (STU-04-A3 violated).

## Decision drivers

- No Studio request reaches a model route with data above the catalog class of its alias.
- Fail closed: a value that cannot be read with certainty never falls back to Studio's own one.
- One decision point: the core policy decides on the bounded backend, so router and policy
  cannot disagree.
- No new client, network path, volume or setting; the catalog is read only.

## Considered options

1. Bound in the gateway, per call, with the kit's reader of the catalog the gateway already
   mounts (`PAPAIA_STUDIO_PLATFORM_CATALOG`).
2. Bound in the control plane when it builds the policy bundle.
3. Overwrite Studio's LLM catalog from the platform catalog.

## Decision outcome

Option 1.

- Effective class of a backend = min(backend class, catalog class of the route it calls). The
  route is the platform alias the backend sends as `model`, because that is what reaches the
  model gateway; in the add-on Studio's aliases carry the same names.
- The gateway reads the catalog with the kit's `ServicesReader` (at most every 30 s), so a
  lowered class applies within one read interval and without a restart. The reader keeps the
  last valid version when the file turns invalid; for a route class that would fail open, so any
  reader error closes every route until the file is valid again.
- A route is closed when the catalog is missing or invalid against the kit schema, the `models`
  block is missing or empty, the block does not list the route, the entry has no `max_class`, or
  the class is not exactly a name of the scale (`Confidential`, `""`, `bogus`). A closed route
  takes no request at all, not even public data. An alias listed twice counts with the lower
  class. The core's `route_llm` skips closed entries, so the policy refuses with
  `class_policy`.
- `llm.chat`, the builder alias and the explanation of a decision use the same bound.
- Each `llm.chat` refused with `class_policy` while a catalog is configured writes one
  `papaia.audit/1` row of the calling side: `catalog_id` `studio.llm`, operation `chat`, effect
  `send`, `object_ref` `model_alias`/`<alias>`, `data_class` the request class, `error_code`
  `class_policy.<catalog class>.<backend class>` of the backend that came closest (`none` for a
  closed route). The schema's `detail` takes only its fixed keys and `object_ref.id` allows no
  underscore, so the two classes travel in the code, which allows `_` and `.`. Never content.
- The control plane accepts a seeded or imported backend class above the catalog class and shows
  the alias in 'Verwaltung' as bounded by the platform (`platform_bound`, `platform_max_class` on
  `GET /api/v1/llm-models`), or as blocked when its route is closed. The seed of `papaia-chat`
  and `llm-catalog.yaml` claim `internal`, the default class of the catalog.
- Stand-alone (no catalog configured) there is no platform: Studio's own catalog decides alone.

### Consequences

- Raising a route above `internal` is an operator decision in the platform; Studio cannot do it.
- A broken catalog stops every model call of Studio until it is valid again. That is the
  intended failure mode; the reason is in the gateway log of the kit's reader and in
  'Verwaltung'.
- Strict parsing of the backend class, the request class sent to the model gateway and the
  mapping of its refusal codes: ADR-0086.

### Confirmation

`services/gateway/tests/test_model_route_bound.py` (STU-04-A3 end to end with a canary, every
fail-closed case, refresh after one read interval), `packages/core/tests/test_model_routes.py`
against the platform's golden catalog, `services/control-plane/tests/test_llm_platform_bound.py`.

## Pros and cons of the other options

- Option 2 needs the bundle to be rebuilt and fetched on every catalog change and keeps two
  readers of the same file in sync; a stale bundle would keep a higher class.
- Option 3 writes protection-relevant entries without the four-eyes rule of ADR-0035 and still
  needs a fail-closed path for a broken catalog.
