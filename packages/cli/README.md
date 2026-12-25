# papaia-studio-cli

Command-line interface for building, checking and pushing papaia Studio apps, and for
managing platform configuration as code. Import package: `papaia_studio_cli`, command:
`papaia-studio`. Binding behaviour: [specification](../../docs/architecture/spec.md);
server contract: [ADR-0013](../../docs/adr/0013-cli-and-builder-client-contract.md),
as aligned with the real services in
[ADR-0022](../../docs/adr/0022-cli-and-builder-contract-alignment.md).

## Commands

| Command | Purpose |
|---|---|
| `papaia-studio init <dir> --template <name>` | Copy a starter template and personalise slug and name (`--list` shows templates). |
| `papaia-studio dev [dir]` | Local runner: shell on `127.0.0.1:<port>`, app on `<port>+1`, hot reload. |
| `papaia-studio check [dir]` | Run the shared check pipeline from `papaia_studio_core` locally. |
| `papaia-studio login` / `logout` / `whoami` | Device-code sign-in against the gateway; `logout` revokes the session before deleting it. |
| `papaia-studio doctor` | Checks keychain, credentials file, server reachability, clock skew, login and API access. |
| `papaia-studio push [dir] [-d draft] [--dry-run]` | Creates the app, or commits the minimal change set to a draft (default `main`). Never publishes. |
| `papaia-studio pull <app> [dir]` | Writes the head of a draft to a directory (refuses symlinks; `--force` to overwrite). |
| `papaia-studio diff [dir] [--from sha --to sha] [--stat]` | Local files against the draft head, or two commits. |
| `papaia-studio log [dir]` / `drafts list` / `drafts create <name>` | History and named drafts. |
| `papaia-studio restore <sha>` | New commit on top that restores an earlier state (history is kept). |
| `papaia-studio request-review [dir] [--open]` | Shows capability changes and risk tier against the live release and prints the console link where a person requests review. Never sends the request. |
| `papaia-studio versions` | Lists releases; the live one is marked. |
| `papaia-studio rollback [--open]` | Shows which version a rollback returns to and prints the console link; the rollback needs a fresh sign-in in the console. |
| `papaia-studio admin apply -f <file-or-dir> [--dry-run]` | Plans and applies presets, data sources, connectors (with tool pins), views and LLM models; prints a YAML diff per change. |
| `papaia-studio admin export [-k Kind] [-o dir]` | Exports current configuration as YAML documents. |

Every server command accepts `--json` (machine-readable output on stdout,
errors as `{"error": {"message", "code", "status"}}`). Shell completion:
`papaia-studio --install-completion`.

`--server` (or `PAPAIA_STUDIO_SERVER`, or the address saved by `login`) selects the
papaia Studio instance. Only `https://` addresses are accepted, except loopback
`http://` for local development.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Success; for `check`: nothing at or above `--fail-on`. |
| 1 | Negative result the user can act on: blocking findings, refused request (4xx), invalid input. |
| 2 | The command could not run: server unreachable, server error (5xx), broken configuration. |

`check --json` prints the full report for CI pipelines. Errors are always printed
as plain sentences; reason codes from the server are translated through the
shared message catalogue (`--lang de` or `PAPAIA_STUDIO_LANG`).

## Local runner (`papaia-studio dev`)

* Two loopback origins so the app runs cross-origin to the shell, exactly as in
  production. The app response carries the same CSP template, Permissions-Policy
  and iframe `sandbox` tokens as `services/app-host` (a test compares them).
* The shell loads the SDK bridge from `packages/sdk/dist` (override with
  `PAPAIA_STUDIO_SDK_DIST`) and answers calls with the SDK mock transport.
* Mock data: every `fixtures/*.json` of the app in the mock fixture format,
  merged in name order, then `--fixtures <file>` (recorded responses) on top.
* `watchfiles` watches the app directory; changes reload the frame via SSE.
* App files: no hidden files, no symlinks, no path traversal; everything else is 404.

## Sign-in and credentials

`login` discovers the gateway through RFC 8414 metadata at
`<server>/.well-known/oauth-authorization-server` (endpoints must be on the
same origin) and runs the RFC 8628 device grant. Tokens are stored in the
system keyring (service `papaia-studio`). Without a usable keyring they go to
`<config>/credentials.json` with mode `0600`; files readable by group or others
are ignored. `PAPAIA_STUDIO_TOKEN` overrides stored credentials for CI. Expired
access tokens are refreshed automatically. The gateway marks every token with
the channel `cli` (derived from the client id, never sent by the CLI) and
refuses console-only routes such as publishing, rollback and approvals for it.

| Variable | Meaning |
|---|---|
| `PAPAIA_STUDIO_SERVER` | Default server address. |
| `PAPAIA_STUDIO_TOKEN` | Bearer token for non-interactive use. |
| `PAPAIA_STUDIO_CLIENT_ID` | OAuth client id (default `papaia-studio-cli`). |
| `PAPAIA_STUDIO_CONFIG_DIR` | Configuration directory (default `$XDG_CONFIG_HOME/papaia-studio`). |
| `PAPAIA_STUDIO_TEMPLATES_DIR` | Template directory (default: packaged, then repository `templates/`). |
| `PAPAIA_STUDIO_SDK_DIST` | SDK build used by `dev`. |
| `PAPAIA_STUDIO_LANG` | Message language (`en`, `de`). |

## Config as code

`admin apply` reads YAML documents (`apiVersion: papaia-studio/v1`, `kind`,
`metadata.name`, `spec`) from files or directories and validates each kind
locally (presets against the core preset model). It then reads the server state
and plans every document: `create`, `update`, `unchanged` or `propose`.
`--dry-run` prints the plan with a unified YAML diff and changes nothing.
Applying sends `PUT /api/v1/<collection>/<name>` with an `Idempotency-Key`,
tool pins with `PUT /api/v1/connectors/<name>/tools`, and presets as a policy
proposal (`POST /api/v1/policies`) that an administrator confirms, a second one while four eyes are on
(`pending_confirmation`). `LlmBackend` documents are converted to `LlmModel`
entries per alias. `RoleMapping` is deployment configuration, and a
`BuilderClient` is registered in the console or with
`PUT /api/v1/config/builder-clients/<client id>`; both are refused with an
explanation. The
YAML loader refuses duplicate keys, aliases, symlinks and files over 1 MiB.

## Development

```sh
UV_PROJECT_ENVIRONMENT=/tmp/papaia-studio-venv-cli uv run pytest packages/cli
uv run ruff check packages/cli && uv run mypy packages/cli/src packages/cli/tests
```

Tests use Typer's `CliRunner` and `respx`; no test touches the network or the real keyring.
Server commands run against `tests/support/fake_control_plane.py`, which
validates every request and response against
`services/control-plane/openapi.json`. `tests/test_contract.py` also checks the
gateway's OAuth endpoints and channel allowlist.

## Not yet included

* The accessibility check (axe) of the server pipeline does not run in the CLI;
  `check` says so in its output.
* Output other than error messages is in English only; error messages follow
  `--lang` / `PAPAIA_STUDIO_LANG` (en, de).
* Recording responses from a staging instance for `dev --fixtures` is not built
  in; recorded files are written by hand or by other tooling in the mock format.
