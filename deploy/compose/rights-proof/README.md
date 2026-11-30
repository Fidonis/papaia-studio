# Rights-proof overlay

Overlay for the standalone stack that puts the real papaia MCP servers behind
the gateway, so `tests/e2e/rights-proof/` can prove that the **source system**
refuses what a signed-in person may not see (M2, ADR-0034). The manual
counterpart for an organisation's own stack is
[docs/operations/rights-proof-acceptance.md](../../../docs/operations/rights-proof-acceptance.md).

Test harness only: synthetic people and synthetic documents. Never point it at
a production identity provider.

## Start

```sh
make rights-proof-up          # fresh stack: dev profile + overlay + seed
make rights-proof-test        # PAPAIA_STUDIO_E2E_RIGHTS_PROOF=1, about 25 minutes
```

`rights-proof-up` runs, from `deploy/compose/`:

```sh
docker compose -f docker-compose.yml -f rights-proof/docker-compose.rights-proof.yml \
  --profile dev --profile rights-proof up -d --wait
docker compose -f docker-compose.yml -f rights-proof/docker-compose.rights-proof.yml \
  --profile rights-proof run --rm rights-proof-seed
```

Keycloak imports its realm only into an empty database: run `make compose-down`
with volumes removed (`docker compose down -v`) when switching between the
plain development stack and the overlay.

## What it adds

| Service | Image | Purpose |
|---|---|---|
| `rp-paperless` (+ `rp-paperless-redis`) | Paperless-ngx 2.18.4, pinned | Documents `RP-A` (owner `rp-alice`) and `RP-B` (owner `rp-bob`); remote-user header auth as in the papaia add-on |
| `rp-paperless-mcp` | `paperless-mcp-rbac` 0.1.1, pinned | Audience `mcp-paperless` |
| `rp-qdrant` | Qdrant 1.17.0, pinned (matches the server's client) | Collection `rp-handbook`; access list grants read to role `rp-finance` only |
| `rp-qdrant-mcp` | `qdrant-mcp-rbac` 0.4.2, pinned | Audience `mcp-qdrant`; no embedding backend (the suite uses `get_collection_info`) |
| `rp-mediawiki`, `rp-wiki-mcp`, `rp-wiki-acl` | MediaWiki 1.44.6 pinned (Debian packages from a pinned snapshot); wiki server **built** | Profile `rights-proof-wiki`; pages `Finance/RP-A`, `Sales/RP-B` with prefix grants |
| `rights-proof-seed` | Python 3.13 alpine, pinned | One-shot, idempotent: `seed.py` |

The Keycloak realm (`realm-papaia-studio.json`) is **generated** by
`build_realm.py` from the development realm: resource clients for the four
MCP audiences, an audience mapper per server on `papaia-studio-gateway`, users
`rp-alice` (group and realm role `rp-finance`) and `rp-bob` (`rp-sales`), access
tokens of 60 seconds, SSO idle 1 hour and max 8 hours. Regenerate it after
changing the development realm; `deploy/tests/test_rights_proof_stack.py` fails
when it is stale.

The control plane's catalog seed is replaced by `catalog/`: the connectors
`rp-paperless`, `rp-qdrant` and `rp-wiki` (`token_exchange` against the
development Keycloak). The suite pins their read tools after sign-in.

## Wiki leg

The wiki MCP server image is not publicly pullable. Set
`PAPAIA_STUDIO_RP_WIKI_MCP_CONTEXT` to a checkout of the server, add
`--profile rights-proof-wiki` and run the suite with `PAPAIA_STUDIO_RP_WIKI=1`.
Without the context, the build points at `wiki-context-missing/` (no
Dockerfile) and fails, and the suite reports the wiki leg as skipped, never as
passed.

The server runs as in production, `WIKI_ATTRIBUTION=per_user_required`: writes
only under the person's own wiki account, reads as the bot under the prefix
ACL. That mode needs an OAuth 2.0 consumer in the wiki, so `rp-mediawiki` is
built from `mediawiki/` (MediaWiki 1.44.6 and Extension:OAuth, both pinned) and
`wiki-init.sh` registers and approves the consumer on first start; the server
reads its id and secret from the shared `rp-wiki-oauth` volume. The suite
proves reads; linking a wiki account and editing stay in the manual protocol.
The image upgrades every Debian package to one pinned snapshot.debian.org
timestamp; `make rights-proof-image-scan` builds it and fails on any HIGH or
CRITICAL finding of its Debian packages that has a fix. Base digest, snapshot
timestamp and the reason are in [`mediawiki/README.md`](mediawiki/README.md).

## What was verified

On 2026-11-15 the MCP level of this overlay was started and seeded on Docker
29 (arm64): with tokens of the overlay realm, `rp-alice` read `rp-handbook`
through the Qdrant server while `rp-bob` was refused by the server itself
(HTTP 403, `no_mapped_roles`), and each person's Paperless search returned only
their own document.

On 2026-11-16 the complete suite ran through the gateway on fresh volumes
(Docker Desktop, arm64 laptop), with `paperless-mcp-rbac:0.1.1`,
`qdrant-mcp-rbac:0.4.2` and a local build of the wiki server:

| Step | Result |
|---|---|
| 1. owner reads document, collection and page | passed (Paperless, Qdrant, wiki) |
| 2. source refuses the other person, gateway allowed | passed (all three sources) |
| 3. refresh endurance, 12 minutes, 60 s token lifespan | passed, zero failures |
| 4. group removed: Qdrant and wiki refuse | passed (refused on the first poll) |
| 5. app kill switch | passed (< 2 s) |
| 6. servers log the app context assertion | skipped: none of the three server builds logs it |

Fixed on the way: the seed now waits for Paperless and Qdrant to be healthy
(on fresh volumes it ran first and failed on name resolution), the wiki
server's OAuth settings and writable data directory, MediaWiki's
`LocalSettings.php` link owned by `www-data` (the php image's web root is
sticky; with `protected_symlinks` Apache refused a root-owned link), and the
suite's group lookup now uses the env file the suite runs with.
