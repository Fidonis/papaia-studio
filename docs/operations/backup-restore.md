# Backup and restore

PostgreSQL is the single state store; bundles live on a volume or in object storage (spec §13).
A consistent backup therefore consists of a database dump plus the bundle store, taken in the
right order.

## As an add-on of the platform core

On the platform, `papaia-ctl backup` and `papaia-ctl restore` of the core back up and restore
Studio without extra steps. The add-on manifest names every volume with its decision
(`volumes:`); the local copy of the erasure journal and the copy of the installation key are
never archived. Details: [deploy/papaia-addon/README.md](../../deploy/papaia-addon/README.md).

**Erasure journal.** Deleting an archived app and erasing rows on a data subject request write
one line each to `<backup target>/erasure-journal/papaia-studio.jsonl` before the deletion commits
(object reference, HMAC of the person, time, reason code; no content). The database stores the
highest line it applied (`erasure_applied`). The person is named as HMAC of their subject when
the request carries it (a request the person filed themselves); a coordinator's request names
the person only by sealed identifiers, so its lines carry the HMAC of the request instead. Once
an app's deletion has committed, its version history and its bundles that no other app uses are
removed from the volumes; replaying the line after a restore removes them again.

**Restore.** `papaia-ctl restore` runs the module action `erasure-replay`
(`papaia-studio-control-plane erasure-replay`) before Studio starts. It applies every line after
the database's applied line again and records one trail event per tenant. Exit code 1 (journal
unreadable, target not reachable, gap) keeps Studio down. Studio never replays on its own.

**Restore without the core profile `lifecycle`.** There is no journal at the backup target then.
Core 1.14.0 and later runs the action with `PAPAIA_ERASURE_TARGET=none`, and Studio applies its
local copy (volume `papaia-erasure`) instead. The `erasure_replayed` row on standard output carries
`source: "local_copy"` and `local_copy`:

| `local_copy` | Meaning | Core |
|---|---|---|
| `complete` | The copy reaches the state of the restored database or beyond; every line after it is applied | Starts Studio |
| `behind` | The copy ends before the restored database | Starts Studio with a warning |
| `missing` | There is no copy, for example after `restore --restart-clean` or `rollback` | Starts Studio with a warning |

After a warning, repeat by hand what was deleted since the restore point. A damaged or unreadable
copy ends with exit code 1 and keeps Studio down. Known limit: a copy that began anew at line 1
while the database had applied more lines is reported as `complete` once it has grown past them,
although its first lines are skipped; the numbering belongs to the contract package. Switch the
profile `lifecycle` on before you rely on restores.

**Start check.** At start the control plane compares its database with the journal (kit start
check). Behind the journal, every request gets 503 `PK-UPSTREAM-001` with `Retry-After: 60`,
`/readyz` reports `state_epoch_behind`, no job runs, and the log says
"Datenstand älter als das Löschjournal (z. B. nach Rückspielen einer VM-Sicherung). Ausführen:
papaia-ctl recover-snapshot". The core start gate (or `recover-snapshot`) then calls
`POST /internal/lifecycle` with `{"action": "erasure-replay"}` over mTLS; afterwards the control
plane serves again. Each call writes one `papaia.audit/1` record to the log `papaia_studio.audit`.

### Für den Betrieb

- Sicherung und Wiederherstellung laufen über `papaia-ctl backup` und `papaia-ctl restore`;
  Studio braucht keinen eigenen Schritt.
- Studio startet nur, wenn `$PAPAIA_CONFIG_DIR/security/erasure-hmac` existiert (Profil
  `lifecycle` des Kerns). Das Sicherungsziel bindet Studio nicht selbst ein (ADR-0087): Der Kern
  legt `erasure-journal/papaia-studio.jsonl` an und bindet genau diese Datei in die Steuerung ein,
  die dafür als Konto des Konfigurationsordners läuft.
- Beim endgültigen Löschen einer App verschwinden auch ihr Versionsverlauf und ihre Pakete von
  den Volumes; spätere Sicherungen enthalten sie nicht mehr.
- Nach einer Wiederherstellung fehlen gelöschte Apps und nach Art. 17 gelöschte Zeilen weiterhin;
  die Spur zeigt „Löschungen nach Wiederherstellung erneut angewendet".
- Ohne das Profil `lifecycle` wendet Studio nach einer Wiederherstellung seine lokale Kopie des
  Löschjournals an (ab Kern 1.14.0). Warnt der Kern dabei, sind Löschungen seit dem
  Wiederherstellungspunkt von Hand zu wiederholen.
- Meldet Studio 503 und im Protokoll „Datenstand älter als das Löschjournal", wurde ein älterer
  Stand ohne `restore` zurückgespielt: `papaia-ctl recover-snapshot` ausführen.
- Das Löschjournal enthält keine Inhalte, nur Kennung, Art, Zeit und Grund.

## Standalone

The sections below apply to a deployment without the platform core.

## What to back up

| Data | Location | Method |
|---|---|---|
| Registry, reviews, owners, trail, qualification, policies, app stores (`app_<id>` schemas), internal Git objects, deletion journal | PostgreSQL | `pg_dump --format=custom` or continuous archiving (WAL) |
| App bundles | `PAPAIA_STUDIO_BUNDLE_PATH` or S3 bucket | File-level backup / bucket versioning |
| Configuration as code | Your Git repository | Already versioned |
| Secrets and keys | Secret store / KMS | Separate, access-restricted backup |

Bundles are content-addressed and immutable, so backing them up *after* the database dump is safe:
every bundle referenced in the dump already exists.

## Procedure (Compose)

```bash
# 1. Database (consistent snapshot)
docker compose exec -T postgres pg_dump -U papaia_studio -Fc papaia_studio > papaia-studio-$(date +%F).dump
# 2. Bundles
tar -C /var/lib/docker/volumes/papaia_studio_bundles/_data -czf bundles-$(date +%F).tgz .
# 3. Encrypt and transfer both files to off-site storage
```

Keys (`PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY`, `PAPAIA_STUDIO_PSEUDONYM_KEY`, `PAPAIA_STUDIO_TRAIL_MAPPING_KEY`,
STS keys) are backed up separately. Without the pseudonym and trail-mapping keys, restored logs
remain pseudonymous forever — which is the intended effect of crypto-shredding after retention;
do not keep key backups longer than the retention period.

## Retention of backups

Document backup expiry in the TOMs. Data erased under Art. 17 GDPR remains in older backups until
they expire; the deletion journal ensures it does not come back after a restore.

## Restore

1. Stop gateway and console (`docker compose stop gateway console`) so that no traffic arrives.
2. Restore the database: `pg_restore --clean --if-exists -d papaia_studio papaia-studio-YYYY-MM-DD.dump`.
3. Restore bundles to the bundle store.
4. Re-apply the deletion journal: `POST /api/v1/subjects/journal:reapply` as privacy
   coordinator (PRIV-07); the result is a trail event. Do not skip this step. On the platform the
   core does this through `erasure-replay` (above).
5. Verify the start log entry of the control plane (trail chain, bundle digests referenced by
   releases, schema versions). A dedicated `papaia-studio admin verify` command is planned for 0.2.
6. Start gateway and console.
7. Kill switches restored from the backup are active again; review them before lifting.

## Per-app point-in-time restore

From 0.2, administrators can restore a single app's store schema to a point in time (OPS-04) —
for example after an app bug corrupted entries — without affecting other apps. Requires WAL
archiving. The operation is a trail event, notifies the app owner, and re-applies the deletion
journal entries for that app.

## Restore tests

Test a full restore at least [twice a year] on a separate environment and record the result
(ISO 27001 A.8.13, NIS2 Art. 21(2)(c)).
