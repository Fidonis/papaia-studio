# Catalog seed directory (standalone stack)

Mounted read-only into the control plane as `PAPAIA_STUDIO_CP_CATALOG_SEED_DIR`
(ADR-0035, `PAPAIA_STUDIO_CATALOG_SEED_HOST_DIR` in `.env`). At start-up every
document here whose entry does not exist yet is created without a second
administrator; existing entries are never changed from here.

Layout: `<tenant>/<collection>/<name>.yaml`, where `<collection>` is one of
`connectors`, `data-sources`, `views` or `llm-models` and the document body has
the same fields as the matching API route (for example `PUT
/api/v1/connectors/<name>`). Tools are not seeded: pin them after the first
start in the console or with `papaia-studio admin apply`.

```
catalog-seed/
  default/
    connectors/
      documents.yaml
```

The development stack leaves this directory empty: the end-to-end suites
register their connectors through the API. The rights-proof overlay mounts
`rights-proof/catalog/` instead.
