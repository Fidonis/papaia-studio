# papaia Studio - standalone Docker Compose stack

Single-host deployment of every papaia Studio component behind a Caddy reverse proxy. It is the
reference for pilots and for local development (`make compose-up`), and the stack the
end-to-end suite runs against.

## Quick start (local)

```bash
deploy/compose/scripts/init-env.sh   # .env from .env.example, random secrets, mode 600
make compose-up                      # builds the images and waits for every healthcheck
```

| URL | What |
|---|---|
| `https://papaia-studio.localhost` | Shell (console), gateway (`/gw`) and control-plane API (`/api`, via the gateway) |
| `https://papaia-studio-apps.localhost` | User-content origin (app bundles) |
| `http://auth.localhost:8180` | Development Keycloak (profile `dev`), admin user from `.env` |

Browsers resolve `*.localhost` to the loopback address without DNS changes. The proxy issues
certificates from its own local CA (`PAPAIA_STUDIO_TLS=internal`); trust it once or accept the
warning:

```bash
docker compose -f deploy/compose/docker-compose.yml cp \
  caddy:/data/caddy/pki/authorities/local/root.crt ./papaia-studio-local-ca.crt
```

### A second stack on the same host

Ports 80 and 443 already taken, or one stack per checkout: `init-env.sh` writes a project name and
free host ports into the new `.env`, and the port into the public URLs that browsers, the sign-in
and the app frames compare.

```bash
deploy/compose/scripts/init-env.sh --project studio-two --image-registry studio-two \
  --https-port 8443 --http-port 8088 --keycloak-port 8181 --mailpit-port 8026
make compose-up
```

| Option | Variable | Effect |
|---|---|---|
| `--project` | `COMPOSE_PROJECT_NAME` | Containers, networks and volumes of its own; `make compose-down` stops only this stack |
| `--image-registry` | `PAPAIA_STUDIO_IMAGE_REGISTRY` | Built images get names of their own and do not replace those of another checkout; only the proxy keeps `papaia-studio-proxy:<version>` for all |
| `--https-port` | `PAPAIA_STUDIO_HTTPS_PORT`, `PAPAIA_STUDIO_PUBLIC_URL`, `PAPAIA_STUDIO_USERCONTENT_URL` | Console `https://papaia-studio.localhost:8443`, apps `https://papaia-studio-apps.localhost:8443` |
| `--http-port` | `PAPAIA_STUDIO_HTTP_PORT` | Redirect to https |
| `--keycloak-port` | `KEYCLOAK_HTTP_PORT`, `PAPAIA_STUDIO_OIDC_ISSUER` | Development Keycloak |
| `--mailpit-port` | `MAILPIT_HTTP_PORT` | Web view of the mail test relay |

With the profile `builder` take 8443: the builder MCP server calls the public URL at the proxy
container, which listens on 8443 inside the stack.
Cookies ignore ports: two stacks under the same host names share one cookie jar, so signing in to
one ends the session of the other in that browser. Use a private window or another browser
profile, or other host names (`PAPAIA_STUDIO_SHELL_HOST`, `PAPAIA_STUDIO_USERCONTENT_HOST` and
the two URLs). The rights-proof, Entra and `mssql` profiles have further ports of their own.

### Synthetic users (profile `dev`)

All users share the password `PAPAIA_STUDIO_DEV_USER_PASSWORD` from `.env`. They are fictitious and
exist only in the development realm ([keycloak/realm-papaia-studio.json](keycloak/realm-papaia-studio.json)).

| User | Qualification | Department | Roles |
|---|---|---|---|
| `q0-user` | Q0 | sales | - |
| `q1-builder` | Q1 | finance | - |
| `q2-builder` | Q2 | purchasing | - |
| `q3-builder` | Q3 | purchasing | - |
| `q3-builder-special` | Q3 + special categories + professional secrets | hr | - |
| `q4-reviewer`, `q4-reviewer-2` | Q4 | purchasing, finance | `reviewer` |
| `data-owner` | Q4 | purchasing | `data_owner` (approving needs Q4, ADR-0017) |
| `dpo` | Q1 | privacy-office | `dpo`, `privacy_coordinator` |
| `works-council` | Q0 | works-council | `works_council` |
| `iso` | Q1 | it | `iso` |
| `killswitch-1`, `killswitch-2` | Q1 | it | `killswitch` |
| `platform-admin-1`, `platform-admin-2` | Q1 | it | `platform_admin` (+ `connector_admin` for the first) |
| `shift-worker-1`, `shift-worker-2` | Q0 | production | - (two people sharing one kiosk device, S9) |

Two holders of `reviewer`, `killswitch` and `platform_admin` exist so that four-eyes and
separation-of-duties flows can be exercised. Claims emitted to the `papaia-studio-gateway` client:
`groups`, `roles` (realm roles), `ty_qual`, `department`, `ty_special_categories`,
`ty_professional_secret`. The user profile makes the qualification attributes admin-editable
only, so users cannot raise their own level through the account console.

### Token exchange (profile `dev`)

The realm has a bearer-only client `mcp-identity-probe` and an audience mapper on the
`papaia-studio-gateway` client. The gateway asks for one audience with `scope=aud-<audience>`; the
end-to-end suite adds the optional client scope `aud-mcp-identity-probe` through the realm's admin
API, because Keycloak leaves out its built-in scopes when a realm file lists any. With it, a
`token_exchange` connector with audience `mcp-identity-probe` gets an RFC 8693 token whose subject is the signed-in person, whose `azp` is the gateway client and
whose audience is that connector only. The gateway authenticates the exchange with its own client
secret: `scripts/init-env.sh` copies it into `PAPAIA_STUDIO_TOKEN_EXCHANGE_CLIENT_SECRET` for the
`dev` profile, and the gateway reads it as the secret reference `env:PAPAIA_STUDIO_SECRET_TOKEN_EXCHANGE`.
`PAPAIA_STUDIO_DEV_PROBE_SECRET` is the service credential of the probe's data views
(`env:PAPAIA_STUDIO_SECRET_DEV_PROBE`). Both exist only for development; production connectors use
their own client and secret references.

### Sessions and logout (profile `dev`)

The gateway client has back-channel logout pointed at
`http://gateway:8080/gw/v1/auth/backchannel-logout` (Keycloak reaches the gateway over the
Compose network; front-channel logout is off, because Keycloak skips the back channel while it is
on), so ending a Keycloak session ends the platform session (M6, ADR-0036). `acr.loa.map` maps
`password` to level 1 and `badge` to level 2 for kiosk sign-in (`PAPAIA_STUDIO_KIOSK_ACR_VALUES`).
`scripts/init-env.sh` also writes `PAPAIA_STUDIO_SCIM_TOKENS` for the `dev` profile; with
an empty value the SCIM endpoint is off. **The proxy publishes it** at `<public URL>/scim/v2/*`
(ADR-0050), protected by that bearer token and a limit per address: use a long random token, and allow
only your directory's addresses at a firewall in front where you can.

The realm is imported when the `keycloak` container starts. After changing
[keycloak/realm-papaia-studio.json](keycloak/realm-papaia-studio.json) recreate it:
`docker compose --env-file .env up -d --force-recreate keycloak`.

## Services

| Service | Image | Networks | Notes |
|---|---|---|---|
| `caddy` | `papaia-studio-proxy` (built from [caddy/](caddy/)) | ingress, shell, usercontent | Publishes 80/443; TLS; two sites |
| `console` | `papaia-studio-console` | shell | Static shell |
| `gateway` | `papaia-studio-gateway` | shell, backend, connectors, egress | Only service with egress |
| `control-plane` | `papaia-studio-control-plane` | backend, killlist | Reads only `PAPAIA_STUDIO_CP_*`; app Git repositories on the `app-git` volume |
| `migrate` | `papaia-studio-control-plane` | backend | One-shot Alembic migration before the control plane starts |
| `app-host` | `papaia-studio-app-host` | usercontent, killlist | Read-only bundle volume, no egress, no route to the gateway; polls the kill list from the control plane (ADR-0012) |
| `demo-connector` | `papaia-studio-demo-connector` | connectors | Reachable from the gateway only |
| `identity-probe` | `papaia-studio-demo-connector` | connectors, egress | Profile `dev` only. Test server for the end-to-end suite: records which identity a downstream system sees (`sub`, `aud`, `azp`, `act`) for `gateway_sts`, `token_exchange` and `service_view`, and answers with per-person rows ([identity-probe/](identity-probe/)). Needs egress only to read the dev IdP's signing keys |
| `builder-mcp` | `papaia-studio-builder-mcp` | shell | Profile `builder`, served at `/builder/mcp` (listens on `/mcp`, port 8090); needs `PAPAIA_STUDIO_BUILDER_CLIENT_SECRET` |
| `suite-double` | `papaia-studio-demo-connector` | connectors, egress | Only with `docker-compose.suite-test.yml` (`make suite-test-up`): a stand-in for papaia Flow that the gateway finds in a platform catalog ([suite-double/](suite-double/)). Test use only |
| `suite-pairing` | `papaia-studio-demo-connector` | egress | One-shot, only with `docker-compose.suite-test.yml`: pairs the gateway with the audience `flow` at the development Keycloak. Test use only |
| `wiki-stub` | `papaia-studio-demo-connector` | connectors | Only with `docker-compose.suite-demo.yml`: a stand-in for a wiki's MCP server. Test use only |
| `postgres-image` | `papaia-studio-postgres` | none | One-shot: builds the image from [services/postgres](../../services/postgres/) and exits |
| `postgres` | `papaia-studio-postgres`, or `POSTGRES_IMAGE` | backend | PostgreSQL 16 as user `70:70`. Roles and schemas from [postgres/initdb](postgres/initdb/) |
| `redis` | `valkey/valkey:8.1.4-alpine` | backend | Profile `redis`; shared rate limits, no persistence |
| `keycloak` | `keycloak:26.7.0` | egress (alias `auth.localhost`) | Profile `dev` only |
| `mailpit` | `axllent/mailpit` (pinned) | connectors, testhost | Profile `dev`: SMTP test relay for mail targets (S12) on `mailpit:1025`; web view on `MAILPIT_HTTP_PORT` (default 8025) |
| `mssql`, `mssql-seed` | `mssql/server:2022` (pinned, amd64) | connectors (+ testhost for `mssql`) | Profile `mssql-test`: test database `papaia_test` with 12 synthetic orders and a read-only login `papaia_reader` (M7), TLS with a test CA from `mssql/make-test-cert.sh`; `make mssql-test-up`. The only service with an added capability (`NET_BIND_SERVICE`, ADR-0054) |

### Catalog seed

`catalog-seed/` (`PAPAIA_STUDIO_CATALOG_SEED_HOST_DIR`) is mounted read-only into the control
plane and the migration job: missing connectors, data sources, views and model aliases in
`<tenant>/<collection>/<name>.yaml` are created at start-up without a second administrator
(ADR-0035). It is empty here; see [catalog-seed/README.md](catalog-seed/README.md).
`./file-sources/` (`PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR`) is the read-only drop folder for
file-backed data views (C3).

### Malware scanner (optional)

[docker-compose.clamav.yml](docker-compose.clamav.yml) adds ClamAV (official image, pinned by digest) and points the
gateway at it (`PAPAIA_STUDIO_CLAMAV_URL`): every file a person picks in an app is scanned before it is stored
(ADR-0117). clamd sits on the internal network `scanner` without a host port, shared with the gateway only: clamd speaks
plain TCP, and this isolation is the control for the link (a clamd elsewhere is reached through a TLS-terminating proxy,
`PAPAIA_STUDIO_CLAMAV_URL=tls://host:port`). freshclam needs outbound access for its signatures. The first
start downloads about 300 MB and takes several minutes; plan about 2 GB of memory for clamd.

```sh
docker compose -f docker-compose.yml -f docker-compose.clamav.yml up -d --wait
```

### Test overlays

| Overlay | Purpose | Start |
|---|---|---|
| [rights-proof/](rights-proof/) | Real papaia MCP servers (Paperless, Qdrant, optional wiki) behind the gateway; the source refuses what a person may not see (M2) | `make rights-proof-up`, then `make rights-proof-test` |
| [docker-compose.entra-mock.yml](docker-compose.entra-mock.yml) | Sign-in against a mock of Entra ID and Graph: subject `oid`, group overage, on-behalf-of (S7; mock in [mock-entra/](mock-entra/)) | `make entra-mock-up`, then `make entra-test` |
| [docker-compose.mail-test.yml](docker-compose.mail-test.yml) | Mailpit with required STARTTLS and a throw-away test CA ([mailpit/make-test-cert.sh](mailpit/make-test-cert.sh)) that the gateway validates; app mail, workflow webhooks to a verifying stub ([workflow-sink/](workflow-sink/), published on `WORKFLOW_SINK_PORT`, default 8444) and the works-council mail reminder switched on (S12, M8, ADR-0056) | `make mail-test-up`, then `make mail-test` |
| [docker-compose.speech-test.yml](docker-compose.speech-test.yml) | Voice input without a speech model (ADR-0090): a stand-in on an internal network ([speech-stub/](speech-stub/)) that recognises nothing and answers every recording with a fixed sentence, "Hilfe" or "Help" (`SPEECH_STUB_TEXT_DE`, `SPEECH_STUB_TEXT_EN`); the catalog seed creates its model alias `speech-test` | `make speech-test-up`, then `make speech-test` |
| [docker-compose.suite-test.yml](docker-compose.suite-test.yml) | Studio beside other modules (ADR-0091): mode `suite`, a platform catalog, a stand-in for papaia Flow and the builder MCP server. A one-shot job pairs the gateway with the audience `flow` at the development Keycloak (`suite-pairing`). `make suite-test-up`, then `make suite-test`. Test only |
| [docker-compose.suite-demo.yml](docker-compose.suite-demo.yml) | Every template's case end to end on top of the suite and speech overlays, see [Suite demo](#suite-demo-every-template-end-to-end) | `make suite-demo-up` |
| [../loadtest/](../loadtest/) | k6 load test and sizing table (C1) | `make loadtest` |

All of them use synthetic people and data only and never belong in front of real users.

### Suite demo: every template end to end

One command starts the suite test stack with every stand-in and seeds it, so that each template of
the builder can be clicked through without a model, a speech model, a wiki or papaia Flow:

```bash
deploy/compose/scripts/init-env.sh    # once; with options for a second stack, see above
make suite-demo-up                    # suite + speech + demo overlay, then `make suite-demo-seed`
make suite-demo-down                  # stop it (add `-v` by hand to drop the volumes)
```

| Stand-in | What it does |
|---|---|
| `suite-double` ([suite-double/neighbours.py](suite-double/neighbours.py)) | papaia Flow: its own `suite-*` workflows and the guide's examples under their names (`driver-orders`, `driver-order-done`, `delivery-note`). Every approval goes to `q4-reviewer` and opens in the app `suite-approval`; whoever started a run reads its notes once it is decided |
| `suite-pairing` ([suite-double/pair.py](suite-double/pair.py)) | Runs once: client `flow`, client scope `aud-flow`, optional on the gateway's client, as the core's pairing would |
| `vision-stub` ([../../tests/document-check/stub.py](../../tests/document-check/stub.py)) | Model alias `vision-stub`: knows the pictures of `tests/document-check/files` (delivery notes, waste papers, laboratory and acceptance reports) and the dictations of `tests/document-check/dictations.json`; it reads nothing. Allowed up to `personal` |
| `speech-stub` | Model alias `speech-test`: answers recordings with the dictations of that file in turn (German: three site notes, then "Hilfe"; English: one note, then "Help") |
| `wiki-stub` ([suite-double/wiki.py](suite-double/wiki.py)) | Connector `wiki`, tool `answer_question` (class `internal`): made-up answers with pages for questions about weighing, doors and gates, dangerous goods and deliveries; an empty answer otherwise |

The seed ([tests/e2e/suite/demo.seed.ts](../../tests/e2e/suite/demo.seed.ts)) pins the wiki's tool,
enables the workflows `driver-orders`, `driver-order-done` and `delivery-note` for the
group `purchasing`, and publishes `suite-approval`. It also sets a clearance level, with a second
administrator's approval: every synthetic user, by their department group, may see `personal` data. Without
it, everybody's clearance is derived from the catalog (`internal` here), and the gateway refuses to
save a voice note, because the entry would be `personal` and its author could not read it back.
Choose `vision-stub` as the model of a template.

| Template | Try it with |
|---|---|
| Check a delivery note (with hand-over) | Photos `01`–`28` of `tests/document-check/files`; the task goes to `q4-reviewer` |
| Check acceptance of mineral waste | `46` own route (good), `47` other landfill with price (warn), `48` no route (bad), `49` mercury missing (undecided) |
| Read laboratory reports | `42`–`45` |
| Voice notes | Dictate or type a text of `dictations.json`; add customers `Musterbau` and `Beispiel Wohnbau` and their sites under "Lists" first |
| Driver orders | A driver of `purchasing` records and confirms; `q4-reviewer` decides in "My tasks", the driver reads the note |
| Help at the terminal | "Wie buche ich eine Wägung?" is answered with pages; any other question can be passed on |

Sign in with the synthetic users above, in a private window when another stack runs under the same
host names. The builder MCP server needs the HTTPS port 8443 (see above); nothing here needs it.

[docker-compose.flow.yml](docker-compose.flow.yml) is not a test overlay: it joins the gateway to
papaia Flow's module network so apps can start Flow workflows ([contract](../../docs/contracts/studio-flow.md#network)).
Start papaia Flow with its profile `flow-modules` first.

### Network segmentation

```
              host :80/:443
                    |
                 [caddy] ---- usercontent (internal) ---- [app-host]
                    |                                           |
                    |                              killlist (internal)
                    |                                           |
                    |                                   [control-plane]
                    |
          shell (internal) ---- [console] [builder-mcp]
                    |
                [gateway] ---- connectors (internal) ---- [demo-connector]
                 |      \
   backend (internal)    egress ---- IdP, LLM backends, external connectors
      |
 [control-plane] [migrate] [postgres] [redis]
```

Networks marked internal have no route off the host. The test-only services `mailpit` and `mssql` (and `workflow-sink` of the mail overlay) also join `testhost`, a non-internal network that exists only so Docker publishes their host ports (ADR-0054). Docker has no egress allow-list per
destination; for production restrict the gateway's outbound traffic with host firewall rules to
the IdP, LLM backends and connectors (see
[installation.md](../../docs/operations/installation.md)).

### Hardening baseline

Every service runs with a read-only root filesystem, `cap_drop: [ALL]`,
`no-new-privileges`, a numeric non-root user, a healthcheck, memory/CPU limits and
size-limited JSON logs. Writable paths are explicit: named volumes for state, size-limited
`tmpfs` for `/tmp`. The development Keycloak is the single documented exception (writable root
filesystem, because `start-dev` rebuilds the server on start). `deploy/tests` asserts all of this.

### Database roles

[postgres/initdb/10-papaia-studio-schemas.sh](postgres/initdb/10-papaia-studio-schemas.sh) runs on the
first start of an empty volume and creates:

| Role | Owns | May |
|---|---|---|
| `papaia_studio_control_plane` | schema `control_plane` | nothing else |
| `papaia_studio_gateway` | schema `gateway` | create the per-app store schemas `app_<id>` |

The `public` schema is closed to both. The superuser (`POSTGRES_USER`) is only used for the
init script and backups. Changing the role passwords later requires `ALTER ROLE` in the
database as well as in `.env`.

## Configuration

Every variable is documented in [.env.example](.env.example), which is authoritative for
variable names ([configuration.md](../../docs/operations/configuration.md)). Secrets marked
`CHANGE_ME` are mandatory; Compose refuses to start without them.

Config-as-code lives in [config/](config/) (demo connector only); start from
[../config-examples](../config-examples/) for a production catalog. The documents are applied with
`papaia-studio admin apply -f <dir>`; the control plane does not read them at start-up. New entries
wait for an administrator's approval (four eyes: of a second one).

After `make compose-up`, `make smoke` (or [tests/smoke/smoke.sh](../../tests/smoke/smoke.sh))
checks health, JWKS, the app-host headers, the login redirect, the demo connector's token
checks and, with the `dev` profile, a complete sign-in round trip.

## Production checklist

1. Remove `dev` from `COMPOSE_PROFILES`; set `PAPAIA_STUDIO_OIDC_*` to your IdP
   ([installation.md](../../docs/operations/installation.md#docker-compose-standalone)).
2. Set real host names; the user-content host never equals the shell host, and a different registrable domain is recommended.
3. Set `PAPAIA_STUDIO_TLS` to the ACME contact address, bind `PAPAIA_STUDIO_BIND_ADDRESS=0.0.0.0`, and
   open 80/443.
4. Generate secrets with a CSPRNG and keep `.env` out of version control (`chmod 600`).
5. Pull signed release images (`PAPAIA_STUDIO_VERSION`) instead of building; verify signatures
   ([upgrades.md](../../docs/operations/upgrades.md)).
6. Schedule backups ([backup-restore.md](../../docs/operations/backup-restore.md)) of the database and
   of the volumes `bundles` and `app-git` (Compose puts the project name in front:
   `<project>_app-git`).

## Validation

```bash
deploy/scripts/validate.sh compose
```

## Licence

MIT. Copyright Fidonis GmbH and contributors.
