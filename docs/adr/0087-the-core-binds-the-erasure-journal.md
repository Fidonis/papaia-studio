---
status: accepted
date: 2026-11-30
decision-makers: platform product owner, papaia Studio maintainers
consulted: papaia core maintainers (backup target, erasure journal, PKI)
informed: operators through deploy/papaia-addon/README.md, docs/operations and the CHANGELOG
---

# The core binds the erasure journal into the control plane

## Context and problem statement

Every deletion of an app and every row erased on a data subject request writes one line to
Studio's erasure journal at the core's backup target before it commits; after a restore the
reserved action `erasure-replay` applies the lines again (sicherheit §4.9, STU-37, PLT-66).
Until now the add-on's Compose file bound the whole folder `${PAPAIA_BACKUP_DIR}/erasure-journal`
into the control plane and into a separate action service, `papaia-studio-lifecycle`. Both could
write the journals of every other module and the core's `epoch`.

Core 1.10.0 (contract generation 14, CORE-062) refuses an add-on whose Compose file mounts
`PAPAIA_BACKUP_DIR` or anything under `erasure-journal`, also with `--force`. Instead, with its
profile `lifecycle`, it creates `<module>.jsonl` (empty, mode 0600, owned by the account of the
configuration directory) and binds that one file into an empty folder of its own at
`/var/lib/papaia-backup/erasure-journal` of the writer services only: the services of the
reserved actions `erasure-replay` and `person-erase` and the service behind the `exposes` entry
of kind `me`. `<module>` is the name of the add-on, `papaia-studio`; `doctor erasure_journal`
fails on a line whose `module` is not the file's.

Studio writes every journal line in the control plane, which also answers the core start gate
(`POST /internal/lifecycle`) and runs the start check. The personal area's entry is the gateway,
and the restore action ran in `papaia-studio-lifecycle`; neither writes a line.

## Decision drivers

- Pass the core's gate: no mount of the backup target in the Compose file.
- Every line stays written before its deletion commits, in the same process, with the same
  failure rule (no line, no deletion).
- `erasure-replay` keeps working with the database up and before any Studio service starts.
- No new service, network, endpoint or credential.

## Considered options

1. The control plane is the service of `erasure-replay`, and runs as the owner of the journal.
2. A journal writer next to the control plane (the gateway or a new sidecar) that the control
   plane asks for every line.
3. The control plane serves the personal area's entry instead of the gateway.

## Decision outcome

Option 1.

- The manifest names `papaia-studio-control-plane` as the service of `erasure-replay`
  (`args: ["erasure-replay"]`). The core runs the action as `docker compose run` of that service,
  which starts the migration, the database and the key copy first; the image's entry point is
  the control-plane CLI, so the command is the same as before. `papaia-studio-lifecycle` is gone.
- Being the service of that action makes the control plane a writer service: the core binds
  `papaia-studio.jsonl` into it, for the server and for the action alike. The gateway is a writer
  service too (personal area); it gets the file and never opens it.
- The journal's module is `papaia-studio` (was `studio`), the name of the add-on and of the file
  the core creates. `erasure_applied` keys the applied seq by module, so the new name starts at
  0 against the new, empty journal; a row under `studio` of an earlier test installation stays
  unused, as does its `studio.jsonl`.
- The control plane runs as the account of the configuration directory (`${UID:-1000}:${GID:-1000}`
  of the core's `.env`), which owns the journal file. Its PKI entry has no `uid`, so the core
  writes its certificates for that account as well.
- The root one-shot `papaia-studio-erasure-key` copies `erasure-hmac` for that account and hands
  it the control plane's volumes (bundles, version history, local copy of the journal), which the
  image creates for uid 10001; it changes only what another account owns. It keeps the bundle
  folder readable (0755) for the app-host, which runs as 10001 and mounts it read-only. Its
  capabilities stay `CHOWN` and `DAC_READ_SEARCH`.
- Without the profile `lifecycle` there is no journal at the target: deletions go to the local
  copy with a provisional seq, and the start check reports the target as unreachable.

### Consequences

- Good: Studio reaches only its own journal at the backup target and passes the gate of core
  1.10.0; no shared mount for `doctor erasure_journal` to report.
- Good: one service fewer, and no second process that writes or replays the journal.
- Bad: the control plane no longer runs as the fixed uid 10001 but as the account of the
  configuration directory, which is root where `papaia-ctl` runs as root.
- Neutral: a test installation that ran with the module name `studio` starts a new journal.

### Confirmation

`deploy/tests/test_addon_erasure_journal.py` (no mount of the backup target, the writer
services, the restore action in the control plane, the owner, the steps of the key copy),
`deploy/tests/test_compose_hardening.py` and `deploy/tests/test_addon_internal_tls.py`;
`services/control-plane/tests/test_erasure_journal.py` (lines of module `papaia-studio`, replay);
the core's own gate (`lib.erasure_journal.compose_problems`, `lib.compat.evaluate_addon`) at
core 1.10.0.
