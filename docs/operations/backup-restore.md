# Backup and restore

PostgreSQL holds the state; the bundles of the releases and the Git repositories with the source of
the apps live on volumes, bundles alternatively in object storage (spec §13). A consistent backup
therefore consists of a database dump plus both file stores, taken in the right order.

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
| Registry, reviews, owners, trail, qualification, policies, app stores (`app_<id>` schemas), deletion journal | PostgreSQL | `pg_dump --format=custom` or continuous archiving (WAL) |
| App bundles | `PAPAIA_STUDIO_BUNDLE_PATH` (volume `bundles`) or S3 bucket | File-level backup / bucket versioning |
| Source of the apps: drafts and every version, one Git repository per app | `PAPAIA_STUDIO_CP_GIT_ROOT` (volume `app-git`) | File-level backup |
| Configuration as code | Your Git repository | Already versioned |
| Secrets and keys | Secret store / KMS | Separate, access-restricted backup |

Take the files *after* the database dump: every bundle and every commit the dump refers to already
exists then. A backup without the Git repositories is not complete. With older or newer repositories
than the database knows, a draft can be read but no longer saved (`draft_moved`); without them its
source is lost.

## Procedure (Compose)

In `deploy/compose`, while Studio runs (user and database are `POSTGRES_USER` and `POSTGRES_DB`):

```bash
# 1. Database (consistent snapshot)
docker compose exec -T postgres pg_dump -U papaia_studio -Fc papaia_studio > papaia-studio.dump
# 2. Bundles and Git repositories, read through the control plane's image (no root, any project name)
docker compose run --rm --no-deps -T --entrypoint tar control-plane \
  -C /var/lib/papaia-studio -cz bundles git > papaia-studio-files.tgz
# 3. Encrypt both files and transfer them to off-site storage
```

Keep `.env` of the same day with the keys (below): the database roles and the encrypted columns need its
passwords and keys. The signing keys on the volume `sts-keys` need no backup; the gateway makes a new
one and tokens of a few minutes are requested again.

Keys (`PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY`, `PAPAIA_STUDIO_PSEUDONYM_KEY`, `PAPAIA_STUDIO_TRAIL_MAPPING_KEY`,
STS keys; in the papaia add-on, for keys the install generated, `PAPAIA_STUDIO_*_COOKIE_SECRET`) are backed up separately. Without the pseudonym and trail-mapping keys, restored logs
remain pseudonymous forever — which is the intended effect of crypto-shredding after retention;
do not keep key backups longer than the retention period.

### When a key does not fit

At every start the control plane tries its four keys on the newest stored data. When a key fits none
of it, the start ends with status 4 and one line that names the variable, never the value:

```text
papaia-studio-control-plane: start refused: PAPAIA_STUDIO_CP_DATA_ENCRYPTION_KEY is not the key the stored data was made with. ...
```

Put the previous key back. The usual causes are a `*_KEY` that was emptied or changed, and a restored
database with the `.env` of another installation. When the key is lost for good, set
`PAPAIA_STUDIO_ALLOW_CHANGED_KEYS=true` (Helm: `PAPAIA_STUDIO_CP_ALLOW_CHANGED_KEYS` in
`controlPlane.extraEnv`): Studio starts, and what was made with the old key stays unreadable. After
crypto-shredding of the trail mapping, set a new `PAPAIA_STUDIO_CP_TRAIL_MAPPING_KEY_ID` with the new
key; that is no refusal. A key without stored data is not checked, nor are the two of the gateway: with
another session key people sign in again, and with another pseudonym key the access log goes on under
new pseudonyms.

## Retention of backups

Document backup expiry in the TOMs. Data erased under Art. 17 GDPR remains in older backups until
they expire; the deletion journal ensures it does not come back after a restore.

## Restore

Use the images of the release that took the backup (`PAPAIA_STUDIO_VERSION`), or newer ones, which
migrate the restored database when they start.

1. If the database still answers, note the erasures approved since the backup (*Compliance ›
   Subject requests*): the backup does not know them, neither as rows nor in its journal.
2. Stop everything that uses the database or the files; PostgreSQL keeps running:

   ```bash
   docker compose stop caddy console gateway app-host control-plane
   ```

   With the profile `builder` also stop `builder-mcp`.
3. Replace the database. `--create` drops it and creates it again with its rights. Without it, tables
   of a newer release stay and hold on to older ones: the app list then keeps its newer content beside
   the restored rest.

   ```bash
   docker compose exec -T postgres pg_restore -U papaia_studio --clean --if-exists --create --exit-on-error -d postgres < papaia-studio.dump
   ```

4. Replace bundles and repositories (bundles are read-only, hence the `chmod`):

   ```bash
   docker compose run --rm --no-deps -T --entrypoint sh control-plane -c \
     'cd /var/lib/papaia-studio && chmod -R u+w bundles git && find bundles git -mindepth 1 -delete && tar -xz' \
     < papaia-studio-files.tgz
   ```

   On a new machine, whose volumes are empty, the same command applies.
5. Start: `docker compose up -d --wait`.
6. Re-apply the deletion journal: `POST /api/v1/subjects/journal:reapply` as privacy
   coordinator (PRIV-07); the result is a trail event. Do not skip this step. It covers the erasures
   up to the backup; open the ones noted in step 1 again. On the platform the core does this through
   `erasure-replay` (above).
7. Check the trail: `GET /api/v1/trail/verify` as an administrator answers `"ok": true`.
8. Kill switches restored from the backup are active again; review them before lifting.

## Per-app point-in-time restore

From 0.2, administrators can restore a single app's store schema to a point in time (OPS-04) —
for example after an app bug corrupted entries — without affecting other apps. Requires WAL
archiving. The operation is a trail event, notifies the app owner, and re-applies the deletion
journal entries for that app.

## Restore tests

Test a full restore at least [twice a year] on a separate environment and record the result
(ISO 27001 A.8.13, NIS2 Art. 21(2)(c)).
