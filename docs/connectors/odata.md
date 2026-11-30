# OData data views

Many business systems expose their objects as OData v2 or v4 services, for example Microsoft
Dynamics 365 or Business Central. Release 0.2 reads them through the REST data-view source with
`dialect: odata`. This is read-only; writing to a source system is a later topic
([approved-actions.md](../architecture/approved-actions.md)).

> The configuration snippets show the fields of the data catalog in YAML form. The authoritative
> schema is the control-plane API (`DataSourceIn`, `ViewIn` in `services/control-plane/openapi.json`)
> and the console's source form; check field names there before applying a file.

## What the gateway does

For a view on a `rest` source with `dialect: odata` (OData v2 and v4 entity sets):

- `$select` from the view's column list, `$filter` built from the view parameters with OData literal
  escaping (strings quoted and single quotes doubled, dates and numbers typed), `$top` = `max_rows
  + 1`, `$format=json`;
- follows `__next` (v2) or `@odata.nextLink` (v4) until the row cap, never beyond, and only on the
  same origin below the base path;
- refuses any view definition that would use a write verb (`POST`, `PUT`, `PATCH`, `MERGE`,
  `DELETE`), `$batch`, `$value` or a function import;
- maps v2 (`d.results`) and v4 (`value`) result shapes to the platform's table shape.

## Identity: technical user or the person

| `identity` | The source sees | Use when |
|---|---|---|
| `service` | A technical user of the source | Aggregated, low-class data (for example stock levels per warehouse). The view is capped by `service_view_max_class` and shows "Runs with platform rights". |
| `user_token` | The person, through a token exchanged by the gateway | The service accepts OIDC/OAuth tokens of your identity provider (directly or through an API management layer). The source's own permissions then apply per person. |

```yaml
kind: DataSource
name: erp-sales
spec:
  kind: rest
  dialect: odata
  base_url: https://erp.example.internal/odata/v4/sales/
  identity: user_token
  token_exchange:
    token_endpoint: https://idp.example.com/realms/papaia/protocol/openid-connect/token
    audience: erp-odata
    client_id: papaia-studio-gateway
    client_secret_ref: env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET
---
kind: View
name: my-open-sales-orders
spec:
  source: erp-sales
  class: confidential
  entity_set: SalesOrders
  columns: [OrderNumber, Customer, NetAmount, Currency, RequestedDeliveryDate]
  filters:
    - {column: Status, param: status}
  params:
    status: {type: string, enum: [Open, Released]}
```

The token endpoint must be on the operator's allowlist, and a new source needs a second
administrator's approval ([catalog-changes.md](../operations/catalog-changes.md)).

If the service does not accept tokens of your identity provider, use an API management or
integration layer in front of it that accepts the exchanged token (`user_token`), or `service` mode
with a technical user restricted to the needed entity sets, aggregating views and the preset cap;
document the choice in the records of processing.

## Limits

- Read-only, entity sets only; no function imports, no batch requests.
- Report-relevant key figures stay in the BI system; the platform is for operational tools
  (positioning of the workshops: "not a third BI tool").
- Tested against recorded v2 and v4 response shapes, not against a live OData service.
