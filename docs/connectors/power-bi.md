# Power BI semantic models as a data source

Organisations that already maintain key figures in Power BI should not rebuild them. Release 0.2
lets a data view run a DAX query against a published Power BI semantic model (dataset) **as the
signed-in person** (contract §6 C9), so the model's row-level security applies unchanged.

> The configuration snippets show the fields of the data catalog in YAML form. The authoritative
> schema is the control-plane API (`DataSourceIn`, `ViewIn` in `services/control-plane/openapi.json`)
> and the console's source form; check field names there before applying a file.

## How it works

- Data source `kind: powerbi` with `identity: user_token`. The gateway obtains a token for the
  Power BI API audience on behalf of the person (Entra on-behalf-of, or token exchange in a
  Keycloak federated with Entra) and calls `executeQueries` of one dataset.
- The view holds one DAX query. Parameters are typed (number, date or an enumerated string) and
  inserted as escaped DAX literals; app input never becomes DAX code.
- Rows come from `results[0].tables[0].rows`; the row cap of the view applies.
- Base URL `https://api.powerbi.com` (setting `PAPAIA_STUDIO_POWERBI_BASE_URL`, for sovereign
  clouds and tests).

```yaml
kind: DataSource
name: finance-model
spec:
  kind: powerbi
  identity: user_token
  dataset_id: 00000000-0000-0000-0000-000000000000
  token_exchange:
    mode: entra_obo
    token_endpoint: https://login.microsoftonline.com/<tenant-id>/oauth2/v2.0/token
    scope: https://analysis.windows.net/powerbi/api/.default
    client_id: <app registration of the gateway>
    client_secret_ref: env:PAPAIA_STUDIO_SECRET_POWERBI_CLIENT
---
kind: View
name: revenue-by-month
spec:
  source: finance-model
  class: confidential
  aggregating: true
  k_min: 5
  dax: |
    EVALUATE
    SUMMARIZECOLUMNS('Date'[Month], FILTER('Region', 'Region'[Name] = @region), "Revenue", [Net Revenue])
  params:
    region: {type: string, enum: [North, South, West]}
```

## Tenant settings needed in Power BI

The Power BI administrator enables, for a security group that contains the people who will use
the apps:

- "Dataset Execute Queries REST API" (tenant setting under Integration settings);
- "Allow service principals to use Power BI APIs" is **not** needed, because calls run as the
  person, not as a service principal.

The people need at least Build permission on the dataset. The gateway's app registration needs the
delegated permission `Dataset.Read.All` for the Power BI service, with admin consent.

## Row-level security

Because the person's own token is used, the model's row-level security roles apply exactly as in
Power BI reports. The platform adds its own checks on top (app permission, view class, `k_min`),
never instead. Models with object-level security that hide columns from a person make the query
fail for that person; design views on columns everyone in the audience may see.

## Limits

- `executeQueries` has service limits (rows and values per query, requests per minute per user);
  keep views small and aggregating.
- The platform shows operational figures inside a tool; reports and dashboards stay in Power BI.
- Tested against a mock of the API, not against a live tenant.
