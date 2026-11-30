---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: maintainers of papaia, papaia-manager and papaia-addons
informed: operators of the Compose and Helm deployments, template and connector authors
---

# Product name papaia-studio

## Context and problem statement

The platform ships in two ways: as an add-on of the papaia platform
(`deploy/papaia-addon`) and as a standalone deployment (Compose and Helm).
Until now it was developed under the former working title. Before the first
public release, every identifier that leaves the repository (packages,
images, the CLI, environment variables, the manifest format) needs a final
name, because changing these later breaks installations, templates and
scripts of operators.

## Decision drivers

- One name for the add-on and the standalone product, so documentation,
  images and manifests do not diverge.
- Fit into the existing Fidonis repository family: `papaia`,
  `papaia-manager`, `papaia-addons`, `papaia-knowledge-map`.
- Identifiers that are unique on package registries and container registries
  and readable in logs.
- Rename once, before the first public release, so no migration path is
  needed.

## Considered options

- Keep the former working title.
- `papaia-studio` (display name "papaia Studio").

## Decision outcome

Chosen option: `papaia-studio`, because the product is a papaia add-on in
its primary deployment and the name places it next to the other `papaia-*`
repositories. The display name in documentation and the console is
"papaia Studio" (lower-case "papaia", as in the rest of the family).

### Identifiers

| Kind | Identifier |
|---|---|
| Repository | `Fidonis/papaia-studio` |
| Python distributions | `papaia-studio-core`, `papaia-studio-cli`, `papaia-studio-builder-mcp`, `papaia-studio-gateway`, `papaia-studio-control-plane`, `papaia-studio-app-host`, `papaia-studio-demo-connector` |
| Python import prefix | `papaia_studio_` (for example `papaia_studio_gateway`, `papaia_studio_cli`) |
| npm scope | `@papaia-studio/` (`@papaia-studio/sdk`, `@papaia-studio/console`, `@papaia-studio/e2e`); the workspace root is `papaia-studio-monorepo` |
| CLI command | `papaia-studio` |
| Environment prefix | `PAPAIA_STUDIO_` (for example `PAPAIA_STUDIO_PUBLIC_URL`, `PAPAIA_STUDIO_E2E_BASE_URL`) |
| App manifest | `papaia-studio.yaml` in the app root, `apiVersion: papaia-studio/v1` |
| Container images | `ghcr.io/fidonis/papaia-studio-<component>` for `gateway`, `control-plane`, `app-host`, `console`, `builder-mcp` and `demo-connector`; the Compose proxy is built locally as `papaia-studio-proxy` |
| Helm chart | `papaia-studio` (`deploy/helm/papaia-studio`) |
| papaia add-on | `name: papaia-studio` in `deploy/papaia-addon/papaia-app.yaml` |
| Compose project and development realm | `papaia-studio` |
| Internal principal header | `X-Papaia-Studio-Principal` (gateway to control plane) |

### What keeps its short prefix

The prefix `ty_` is not part of the rename and stays as it is:

- the gateway's token and principal claims (`ty_app`, `ty_ver`, `ty_scope`,
  `ty_channel`, `ty_class_ceiling`, `ty_tenant`, `ty_roles`, `ty_groups`,
  `ty_qual`, `ty_dept` and the further attribute claims, ADR-0002, ADR-0013,
  ADR-0021), including the claim names the development realm's mappers emit;
- the browser cookies `__Host-ty_session` and `__Host-ty_csrf`;
- the per-row label columns of the app stores, which never carried the prefix:
  they are `_label` and `_readers` (ADR-0020, corrected in ADR-0023).

These names are a short internal namespace, not a product name. Connectors
validate the claims, identity providers are configured with the attribute
claims, and app store tables already carry the label columns. Keeping them
avoids a coordinated change across connectors, identity provider
configuration and stored data, and keeps them compatible with all ADRs and
deployments that reference them.

### Consequences

- Good, because the add-on and the standalone product carry the same name in
  images, charts, manifests and documentation.
- Good, because the name is consistent with the rest of the papaia family.
- Neutral, because the `ty_` prefix in claims, cookies and label columns no
  longer matches the product name; it is documented here as intentional.
- Bad, because local checkouts, volumes and environment files from before the
  rename must be recreated or renamed by hand (environment variables now
  start with `PAPAIA_STUDIO_`). There was no public release before, so no
  migration tooling is provided.
