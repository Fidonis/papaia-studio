# papaia-studio-builder-mcp

MCP server that lets chat clients draft and check papaia Studio apps without
publishing rights (spec §11). Import package: `papaia_studio_builder_mcp`, command:
`papaia-studio-builder-mcp`. Server contract:
[ADR-0013](../../docs/adr/0013-cli-and-builder-client-contract.md) and
[ADR-0022](../../docs/adr/0022-cli-and-builder-contract-alignment.md); data ceiling:
[ADR-0008](../../docs/adr/0008-builder-clients-data-ceiling.md).

## Tools

| Tool | Effect |
|---|---|
| `list_templates` | Names and descriptions of the starter templates. |
| `get_manifest_schema` | JSON Schema of `papaia-studio.yaml`. |
| `create_draft` | New app from a template (draft `main`); refuses existing slugs. |
| `read_file` | One file of a draft, filtered by the data ceiling. |
| `apply_patch` | Unified diff, validated and applied locally, committed with the draft head as parent. Returns the check summary. |
| `run_check` | Check pipeline on the draft head; findings without code excerpts or SBOM. |
| `request_publish` | Returns the console link (`/builder/<app_id>?draft=<name>&action=request-publish`) where a person requests review. **Never publishes.** |
| `list_my_apps` | The person's favourite or recently used apps: title, id and link; at most ten. |
| `list_my_tasks` | Number of the person's open tasks in Studio and the first titles; no subject, folder or reference. |
| `describe_access` | The apps the person owns, by address, with the rights `read` and `write`, and the time of the answer; no titles, no content. |
| `check_access` | For up to 100 apps (`{type: app, id: <slug>}`) whether the person holds `read`, `write` or `delete`, in the asked order; `delete` is never allowed. |

The server also offers `find_apps` (existing apps with a similar purpose that the
person may open) and `get_build_rules` (build rules and vetted libraries). The last two
tools of the table are the standard operations of the kit's exposes contract: the add-on
declares the server as the `exposes` entry `studio.builder` (kind `mcp`, audience
`papaia-studio-builder-mcp`, every tool an operation), so the knowledge map's key tool
`find_apps` is an operation of Studio's own surface, as core 1.10.0 requires (ADR-0044).

`request_publish` only issues `GET` requests; the server has no code path to a
promote, release or review endpoint (enforced by tests that inspect every
outgoing request and the module source).

## Patches

Only text changes in unified diff format: create (`--- /dev/null`), modify,
delete (`+++ /dev/null`). At most 256 KiB, 50 files and 200 hunks per file.
Context must match exactly (hunks may move, there is no fuzz). Renames, mode
changes, binary patches, absolute paths, `..`, backslashes, hidden segments
(`.git`, `.env`) and empty segments are rejected before anything is read. The
result must stay within the bundle size limits of `papaia_studio_core`; a changed
manifest must still validate.

## Data ceiling

External builder clients see at most class `internal`, whatever the token
claims. `read_file` returns:

* code and assets as they are (binary and files over 1 MiB are not returned);
* nothing for files with secret findings or personal data in fixtures (only
  line numbers of the findings);
* mock-format fixtures with every entry above the ceiling removed: tools and
  views by their catalog class, store tables by their manifest class, LLM
  responses by the app's highest class; unknown entries count as the highest
  class. The removed keys are listed in `withheld`;
* other fixture files only if the whole app is within the ceiling.

## Authentication

The gateway is the OAuth authorization server. The server publishes RFC 9728
metadata at `/.well-known/oauth-protected-resource/<path>` and answers `401`
with a `resource_metadata` hint. Each bearer token is checked by RFC 7662
introspection (confidential client) and accepted only when it is active,
unexpired, issued by the gateway, has this server's resource URL in `aud`, and
carries `sub`, `client_id`, the `ty_class_ceiling` claim of the registered
builder client and `ty_channel: builder` (a command-line token is refused). Calls to the control plane use a token obtained by RFC 8693
token exchange (audience `papaia-studio-api`), so the user's permissions and
qualification apply; exchanged tokens are cached briefly in memory.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PAPAIA_STUDIO_PUBLIC_URL` | required | Public origin; its gateway is the authorization server. |
| `PAPAIA_STUDIO_BUILDER_RESOURCE_URL` | `<public>/builder/mcp` | Resource identifier (token audience). |
| `PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN` | — | Internal origin of the gateway (`http://papaia-studio-gateway:8080` in the papaia add-on). Calls to the Studio URL connect there with path and `Host` unchanged. Unset: the Studio URL is called. |
| `PAPAIA_STUDIO_API_URL` | public URL | Control-plane base URL (`/api/v1` is appended). |
| `PAPAIA_STUDIO_BUILDER_CLIENT_ID` | `papaia-studio-builder-mcp` | Client for introspection and exchange. |
| `PAPAIA_STUDIO_BUILDER_CLIENT_SECRET` / `_FILE` | required | Its secret. |
| `PAPAIA_STUDIO_BUILDER_API_AUDIENCE` | `papaia-studio-api` | Audience for the token exchange. |
| `PAPAIA_STUDIO_BUILDER_HOST` / `_PORT` | `127.0.0.1` / `8090` | Listen address. |
| `PAPAIA_STUDIO_BUILDER_FORWARDED_ALLOW_IPS` | `127.0.0.1` | Proxies trusted for `X-Forwarded-*`. |
| `PAPAIA_STUDIO_TEMPLATES_DIR` | packaged | Template directory. |

Incomplete configuration exits with code 2 before listening. The MCP endpoint is
`/mcp` (streamable HTTP, stateless, JSON responses); `/healthz` is unauthenticated
and returns only `{"status": "ok"}`. The container image (`Dockerfile`) runs as
UID 10001 with a read-only root filesystem.

## Development

```sh
UV_PROJECT_ENVIRONMENT=/tmp/papaia-studio-venv-builder uv run pytest packages/builder-mcp
uv run ruff check packages/builder-mcp && uv run mypy packages/builder-mcp/src packages/builder-mcp/tests
```
