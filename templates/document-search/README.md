# Template: document-search

Full-text search over a document archive connector with a detail view.

| | |
|---|---|
| Permissions | `tool:paperless/search_documents:read`, `tool:paperless/get_document:read` |
| Risk tier as shipped | from the connector tools' data class; G with `internal` tools, K while the class is unknown |
| SDK calls | `user.me`, `data.call`, `ui.navigate`, `ui.setTitle` |

## Connector contract

The template expects:

- `search_documents({query, page_size})` → `{total, results: [{id, title, correspondent, created, tags, snippet}]}`
- `get_document({id})` → `{id, title, correspondent, created, tags, content}`

Results are treated as untrusted: `toMeta()` in `app.js` takes only these
fields and coerces them to strings. If your connector returns another shape,
change `toMeta()` and the two call sites; nothing else depends on it.

To restrict what the app can search, add argument constraints to the
permission (ADR-0009), for example a fixed tag:

```yaml
constraints:
  tag: { in: [purchasing] }
```

The check pipeline blocks constraint keys that are not arguments of the
pinned tool schema.

## Deep links

Each search calls `studio.ui.navigate("/search?q=…")`, so the shell's
address bar holds a shareable link. When the user moves through browser
history, the shell sends a `navigate` event and the app reruns that search.
