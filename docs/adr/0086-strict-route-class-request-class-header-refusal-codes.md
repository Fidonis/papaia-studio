---
status: accepted
date: 2026-11-25
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia core maintainers (model gateway)
informed: operators through deploy/papaia-addon/README.md, docs/guides/de and the CHANGELOG
---

# A route ceiling is read strictly, every model request names its class, refusals are read by code

## Context and problem statement

ADR-0085 bounds every backend by the class of its route in the platform catalog. Three gaps
remained:

1. Studio read the class of its own backends with `parse_data_class`, which turns an unknown
   value into the highest class (`bogus` and `""` became `professional_secret`). That is right
   for the class of data and fail-open for a route ceiling. The typed route checks strictly, but
   the gateway, the stored catalog and the catalog view of config-as-code did not.
2. The platform's model gateway now refuses a request above the class of its route
   (`Fidonis/papaia` ADR 0031, second line behind the module's own check). It takes the class of
   a request from the header `x-papaia-data-class`; without it, from the class the module
   declared for the alias (`confidential` for `papaia-chat`). Studio sent no header, so every
   `papaia-chat` request was refused on an `internal` route, a public one too.
3. Every non-200 answer became "backend unavailable"; the code of a refusal was not read.

## Decision drivers

- Unknown means refuse, never the highest class.
- The class sent to the gateway is computed by Studio, never taken from the app.
- A refusal is recognised by its code, never by the status alone or the words of the message.
- No new client, scope, role, network, volume or setting.

## Decision outcome

- `papaia_studio_core.classes.strict_data_class` accepts exactly the lower-case names of the
  scale and gives `None` for anything else (`bogus`, `""`, `Confidential`, whitespace, other
  types, a missing value). Every reader of a route ceiling uses it: the platform catalog
  (`model_routes`), the gateway's backends (`backend_entry`), the control plane's stored
  catalog (`llm_model_entry`, `route_bound`) and the catalog view of config-as-code
  (`papaia_studio_cli.configdocs`). `None` closes the backend: the core's `route_llm` skips it
  and the policy refuses with `class_policy`, stand-alone as well. Seed, config-as-code and the
  typed route refuse such a value already when it is written. `parse_data_class` stays for the
  class of data.
- The audit row of a refusal by Studio's own check names an unknown backend class `unknown`:
  `error_code` `class_policy.<catalog class>.unknown`.
- Every model request carries `x-papaia-data-class`: for `llm.chat` the frame label of the
  call (the joined class of everything the app has read in it, which only rises), for the
  builder its context class `internal`. The parameters of `llm.chat` take no class.
- The code of a refused answer is read from the header `x-papaia-error-code`; without the
  header from `error.provider_specific_fields.error.code` (where the pinned gateway keeps it),
  then from `error.code` (the decision's literal form). Only an exact known code counts:
  - `class_exceeded` -> the data-class refusal of Studio's own check (`data_class`, message key
    `policy.class_policy`, reason codes `class_policy`, `class_exceeded`);
  - `invalid_data_class` -> invalid input (`invalid_params`);
  - `route_class_unknown` -> backend unavailable (`unavailable`, retry after 5 s).
  Any other answer keeps the mapping it had (`unavailable`). The builder does not retry a
  refused request in another answer format.
- Each of the three refusals writes one `papaia.audit/1` row of the calling side, like a refusal
  by Studio's own check: `studio.llm`, `chat`, `send`, `model_alias`/`<alias>`, the request
  class, `result` `denied`, `error_code` the gateway's code. Never content.

### Consequences

- A stored backend class off the scale (written before the typed check, or by hand) now stops
  that alias until it is corrected; 'Verwaltung' shows the alias as blocked.
- With the gateway's second line, Studio's model calls on a route below `confidential` work for
  data up to the route class instead of being refused as a whole.

### Confirmation

`services/gateway/tests/test_model_gateway_class.py` (strict backend class stand-alone and in
the stack, the header of every request, a public call on an `internal` route answered by the
gateway, each refusal code, statuses without a code, the builder) with the gateway's answers in
`services/gateway/tests/fixtures/model-gateway-refusals`; `packages/core/tests/test_strict_route_class.py`;
`packages/cli/tests/test_llm_route_class.py`; `services/control-plane/tests/test_llm_route_class_strict.py`.
