# Platform catalog fixture

`core-gateway.services.json` is the golden catalog file of the papaia core for a stack
with the model gateway (`papaia.platform-services/1`, block `models` with the data class
of every alias), copied unchanged.

- Source: `Fidonis/papaia`, `tools/tests/golden/catalog/core-gateway.services.json`
- Commit: `0964ed50be82a88ed65604cb0c38d56f4a76cf86`
  (feat(model-gateway): give every model route a data class and publish it in the catalog)

Tests derive their cases from it (a lowered class, an empty or missing `models` block,
an unknown class); the file itself stays as the core renders it. Replace it only with a
newer golden file of the core and update the commit above.
