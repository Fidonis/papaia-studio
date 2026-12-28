# Catalog changes: four eyes, seed directory and allowlists

Connectors, data sources and LLM models decide where data goes and which secrets are used. Since
release 0.2, **creating** one of them needs an approval, exactly like changing one
(contract B-4EYES, [ADR-0035](../adr/0035-four-eyes-for-new-endpoints-and-token-endpoint-allowlist.md);
changes since 0.1, [ADR-0030](../adr/0030-closing-label-oracles-and-single-person-redirects.md)).

## Why

Without it, one administrator could register a connector whose token endpoint is a host they
control and whose secret reference names the gateway's own client secret: the first call would
send that secret and a person's token to the attacker's host. The same holds for a new data source
(credential reference) and a new LLM model (key reference).

## What needs an approval

| Action | Effect | Approval (second person while four eyes are on) |
|---|---|---|
| Create a connector, data source or LLM model | Stored as **pending creation** (`202`, `pending_change_id`), disabled, absent from the policy bundle | Yes |
| Change a protection-relevant field of an existing entry | Pending change; the entry in force stays | Yes |
| Switch a model off or on (`enabled` alone) | Applied at once; a change of this model that still waits is withdrawn | No |
| Test a model (console, data catalog) | Sends a fixed question and picture to an entry **in force** only; trail event `llm_model.tested` ([ADR-0110](../adr/0110-models-set-up-and-tested-in-the-console.md)) | The entry had one |
| Create or change a view | Applied directly (a view adds no endpoint and no secret); its class still follows the review rules | No |
| Pin tools of a pending connector | Refused (`409 pending_creation`) until approved | – |
| Seed directory (below) | Applied at start-up, never overwrites | No: the host operator controls the directory |

Approvers are platform administrators or data owners with a fresh sign-in (step-up), other than
the proposer while the platform four-eyes setting is on. While it is off (never in `kritis`), the
proposer may approve her own entry and the trail marks it `selbstfreigabe: true`
([four-eyes.md](../governance/four-eyes.md)). In the console: Administration → Data catalog shows pending entries with the badge
"Waiting for approval"; the change detail highlights "This entry contacts a new address and
may use a stored secret" with the target host, token endpoint and the secret's **name** (never its
value). Trail events: `catalog.creation_proposed`, `catalog.creation_approved`,
`catalog.creation_rejected`. Rejecting deletes the placeholder.

## Secret references

Connectors and data sources may only reference secrets in two namespaces:

- `env:PAPAIA_STUDIO_SECRET_<NAME>` (an environment variable of the gateway), or
- `file:/run/secrets/papaia-studio/<name>` (a mounted secret file),

plus exactly one platform secret, the gateway's OIDC client secret
(`env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET`), and only together with a token endpoint on the allowlist.
Models are stricter: an address with a user name, a password, `?` or `#` and names that look like a key are
refused, without repeating them. Anything else is refused with `422 secret_ref_forbidden`, and the gateway never resolves it even if
it slipped through.

## Token-endpoint allowlist

| Variable | Service | Default |
|---|---|---|
| `PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST` | gateway | the `token_endpoint` from the discovery document of `PAPAIA_STUDIO_OIDC_ISSUER` |
| `PAPAIA_STUDIO_CP_TOKEN_ENDPOINT_ALLOWLIST` | control plane | same value (the deployment wires both from one variable) |

Comma-separated absolute HTTPS URLs; a token endpoint must match an entry exactly (scheme, host,
port, path). The control plane refuses a non-listed endpoint when the entry is submitted
(`422 token_endpoint_not_allowed`); the gateway refuses it before any network request (call fails
with `unavailable`, security event `token_endpoint_refused`). Add endpoints only for identity
providers you operate or trust, for example Entra's
`https://login.microsoftonline.com/<tenant-id>/oauth2/v2.0/token` for on-behalf-of connectors.

## Outbound host allowlist (optional)

`PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS`: comma-separated host names or `*.domain` patterns. When set,
connector URLs, data-source hosts, REST bases, LLM backends and egress targets outside the list are
refused at call time (`unavailable`, security event `outbound_host_refused`). Unset keeps the
default: only link-local, metadata, multicast and unspecified addresses are refused. Recommended for
installations with many administrators.

## Seed directory

`PAPAIA_STUDIO_CP_CATALOG_SEED_DIR` names a read-only directory with catalog documents (the same
YAML as config-as-code). At start-up the control plane applies documents for entries that **do not
exist yet**, directly, with actor `system:seed` and trail event `catalog.seed_applied`. Existing
entries are never changed from the seed.

Use it for the first installation (connectors of the papaia add-on, the first LLM model) and for
organisations with one administrator (profile `small`), who otherwise could never get a second
approval. The host operator controls this directory the same way they control secrets.

## Checklist after installation

- [ ] Pending creations approved or rejected; none left waiting
- [ ] Allowlist contains only the endpoints you need (`PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST`)
- [ ] Secrets stored under `PAPAIA_STUDIO_SECRET_*` or `/run/secrets/papaia-studio/`
- [ ] Optional: outbound host allowlist set
- [ ] Seed directory mounted read-only, or not mounted at all after the first start
