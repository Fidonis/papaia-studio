# Model gateway refusals

Answers of the platform's model gateway when its class guard refuses a request, one file
per code: `class_exceeded` (403), `invalid_data_class` (400) and `route_class_unknown` (503).
Each file holds the status, the response headers and the JSON body.

- Source: `Fidonis/papaia` at `550e789` (feat(model-gateway): refuse a request whose data
  class is above the class of its route): the class guard of the model gateway (`papaia_hooks.py`)
  (status, code, fixed text, headers) and `docs/model-gateway.md`, section "Refusal above
  the route class" (envelope of the pinned LiteLLM `v1.108.3`: `error.code` is the HTTP
  status, the code of the hook is in `error.provider_specific_fields.error.code`, the
  headers `x-papaia-error-code` and `x-papaia-correlation-id` are kept).
- Studio reads the code from `x-papaia-error-code`, else from the body field above, else
  from `error.code` (the literal form of the decision). It never reads `error.message`.

Replace the files with answers of a newer gateway release and update the commit above.
