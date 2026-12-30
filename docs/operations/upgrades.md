# Upgrades

## Versioning

- Platform releases follow Semantic Versioning. Before 1.0, minor releases may contain breaking
  changes; they are listed in `CHANGELOG.md` under "Breaking".
- The SDK (`@papaia-studio/sdk`) and the gateway RPC protocol are versioned separately. The gateway
  supports the current and the previous SDK major version (N-1, OPS-03). Apps declare their range
  in `spec.sdk`.
- The manifest has an `apiVersion` (`papaia-studio/v1`); new versions are added, never changed in place.

## Verify images

Images are signed with the release key, not keylessly. Verify each image by digest with the
release public key (`cosign.pub`, named in the suite bill of materials); the digests are listed
in the release notes. Details and a check without cosign: [release.md](release.md#signature-and-sbom).

```bash
export COSIGN_REPOSITORY=ghcr.io/fidonis/papaia-signatures
cosign verify --key cosign.pub --insecure-ignore-tlog=true \
  ghcr.io/fidonis/papaia-studio-gateway@sha256:<digest>
```

Keep the SBOM of the deployed version with your records (CRA, NIS2 supply chain).

## PostgreSQL image from 0.3.0

Compose and the add-on run PostgreSQL from `papaia-studio-postgres` (ADR-0101). It opens the data
directory of the official image as it is: PostgreSQL 16.16 and the same sort order (ICU collation
version 153.136). Checked with data directories of both digests that 0.2.0 pinned, so no reindex and
no dump and restore are needed.

- A value of your own in `POSTGRES_IMAGE` or `PAPAIA_STUDIO_POSTGRES_IMAGE` stays in force. Another
  image has to be PostgreSQL 16 on Alpine; Debian sorts text differently and damages indexes.
- The image refuses to start as root. The data directory has to belong to `70:70`, as before.
- Helm: the backup job runs as `70:70` (before: `10001:10001`) and writes through the `fsGroup` of
  the claim. On a volume that ignores `fsGroup` (NFS, `hostPath`), run
  `chown -R 70:10001 <directory>` once, or set `backup.podSecurityContext` to the old account. A
  chart with `backup.image.repository` set needs `backup.image.tag` as well.

## Install and upgrade as a papAIa add-on

Studio runs as the add-on `papaia-studio` of a papAIa core (>= 1.16.0). A German operator guide
with the same steps is [docs/guides/de/betrieb-installation-aktualisierung.md](../guides/de/betrieb-installation-aktualisierung.md).

**Fresh install.** `papaia-ctl addon install papaia-studio --path=<checkout>/deploy/papaia-addon`
([how the images are checked](../../deploy/papaia-addon/README.md#images-and-certificates))
asks for the values listed in `papaia-app.yaml` (`env_prompts`), generates passwords, tokens and the
six encryption keys and creates the realm clients and the two proxy hosts (`studio`, `apps`). It does
not start the add-on. Three steps are yours; the commands are in the
[add-on README](../../deploy/papaia-addon/README.md#installation-via-papaia-ctl):

1. **Keep the six keys.** Store the add-on's `.env` safely: without the generated
   `PAPAIA_STUDIO_*_COOKIE_SECRET` stored data, pseudonyms and the trail cannot be read again. Keys of
   your own go into `PAPAIA_STUDIO_*_KEY`, before the first start only
   ([the six keys](../../deploy/papaia-addon/README.md#the-six-keys)).
2. **Certificates, when `papaia-ctl` does not run as root:** `sudo papaia-ctl pki renew` once
   ([why, and the commands for core 1.14.0](../../deploy/papaia-addon/README.md#images-and-certificates)).
3. **Start:** `papaia-ctl addon start papaia-studio`.

The one-shot
service `papaia-studio-migrate` creates the schema before the control plane starts; the gateway
creates its own schema when it starts. Running the install again changes nothing: values already
in the add-on's `.env` are kept, no secret is generated anew, and both schemas are already at
their newest version.

**Upgrade from 0.2.0, with the core from 1.15.0 to 1.16.0.** The upgrade of the core stops at stage 0,
before any change, while Studio 0.2.0 is active, also with `--addon-path`: core 1.16.0 accepts Studio
`>=0.3.0,<0.4.0`, and Studio 0.3.0 needs core 1.16.0. Take Studio out, upgrade the core and install
0.3.0. Settings, keys and volumes stay:

```bash
# On core 1.15.0. Studio is not available from here until the last step.
tools/papaia-ctl backup
tools/papaia-ctl addon stop papaia-studio --clean-up
tools/papaia-ctl addon remove papaia-studio
tools/papaia-ctl upgrade --version=1.16.0 --dry-run
tools/papaia-ctl upgrade --version=1.16.0
# On core 1.16.0.
tools/papaia-ctl addon install papaia-studio --path=<new studio checkout>/deploy/papaia-addon
tools/papaia-ctl addon start papaia-studio
tools/papaia-ctl realm sync
```

- **With Flow 0.1.0 or the assistant 0.1.0** the same holds for them. Stop and remove the assistant, then
  Studio, then Flow. After the upgrade install and start Flow 0.3.0, then Studio, start Flow once more (it
  joins Studio's network), then install and start the assistant 0.2.0.
- **The way back** to 0.2.0 with its data is the backup of the first step. The restore point R0 of the core
  is taken while Studio is removed and does not hold it.
- Never use `addon uninstall --purge-data` here: it deletes the volumes and the keys.

**Later upgrades.** Upgrade the core and the modules with the staged upgrade of the core:

```bash
tools/papaia-ctl upgrade --version=<core version> \
  --addon-path=papaia-data=<new data checkout>/deploy/papaia-addon \
  --addon-path=papaia-studio=<new studio checkout>/deploy/papaia-addon -y
```

The core takes restore point R0, switches the write lock on, upgrades itself and then the
modules in the order `me`, `data`, `studio`, `flow`, `assist`. Studio declares Data as an
optional required add-on (`requires.addons`), so a run that names stages explicitly
(`--stage=`) cannot upgrade Studio before Data. A Studio upgrade on its own is
`tools/papaia-ctl addon upgrade papaia-studio --path=<new checkout>/deploy/papaia-addon`.

**Migrations.** Both services migrate on start, each under a PostgreSQL advisory lock against a
second replica starting at the same time:

- Control plane: Alembic revisions in `services/control-plane/.../migrations/versions`, applied
  by `papaia-studio-migrate` before any control-plane replica starts.
- Gateway: numbered steps in `services/gateway/.../db.py` (`gateway.schema_migrations`).

All pending migrations of one start run in **one** transaction. They are forward-only, and the
migrations of a release are never edited afterwards (the test suite pins those of 0.2.0, up to
`0032`, by hash). Data written by the previous release stays as it is: the upgrade test migrates a
0.2.0 database in use (an app with three versions and its table, privacy requests in every state, chat
clients, a kill switch, 20 trail events), compares every row and the trail's hash chain before and
after, and restores the backup with the documented commands. A second start changes nothing.

**When a migration fails.** The transaction is rolled back, so the database stays at the version
it had before the start. The service does not start and prints one line, for example

```text
papaia-studio-control-plane: start refused: migration 0022 (...) failed: <reason>; the database is still at revision 0021
papaia-studio-gateway: start refused: gateway migration 7 failed: <reason>; the database is still at version 6
```

and exits with status 3. `papaia-studio-migrate` then ends with that status and the control
plane is not started. The core's upgrade stops at the `studio` stage with the write lock still
on. The way back is the one the core prints: `tools/papaia-ctl rollback -y` (or, step by step,
`git checkout` of the previous core tag, `tools/papaia-ctl restore --restore-point=R0`,
`tools/papaia-ctl upgrade --release-lock -y`). After it, Studio runs the previous release on
the data of R0.

**Take out and bring back.** Studio keeps its state only in the named volumes
`papaia-studio-pgdata`, `papaia-studio-bundles`, `papaia-studio-git` and
`papaia-studio-sts-keys`. The add-on's secrets (database passwords, data, session and trail
keys) live in its config bundle `addons/papaia-studio/.env` of the core; the database roles get
their passwords when the volume is first initialised, and encrypted columns can only be read
with the same keys. Hence:

- `papaia-ctl addon remove papaia-studio` deactivates Studio and keeps volumes **and** the
  config bundle; `papaia-ctl addon install papaia-studio` later brings it back with all apps,
  versions, data and the trail.
- `papaia-ctl addon uninstall papaia-studio` also removes containers, networks, proxy hosts and
  realm clients, and the realm roles of Studio once you confirm it. Volumes **and** the config
  bundle stay, so a later `addon install` opens the data again.
- `papaia-ctl addon uninstall papaia-studio --purge-data` deletes the volumes and the config
  bundle as well. Only a backup brings the data back.

## Before the upgrade to 0.3

Read this before the maintenance window. Sign-ins, command-line sign-ins, enrolled terminals, running
apps with the runtime they were built with, drafts, open reviews and entries waiting on a device go on
after the update; reckon with half a minute without Studio on one host.

- **Four eyes follow the platform setting everywhere** (ADR-0106). Until 0.2 role mappings, policies,
  outgoing targets, chat clients, branding, the emergency stop and privacy requests always needed a second
  person, whatever `approvals.four_eyes` said. From now on the setting decides, and **its default in the
  papaia platform is `off`**: whoever submitted something and holds the role may then approve it alone,
  marked `selbstfreigabe` in the trail. To keep the second person, set `approvals.four_eyes` to `on` in
  the core before the update. Stand-alone and in the profile `kritis` nothing changes
  ([four-eyes.md](../governance/four-eyes.md)).
- **The six keys of the add-on stay.** The update adds generated values under new names that are not used
  while `PAPAIA_STUDIO_*_KEY` is set. Do not empty or change these keys.
- **Role `reviewer` in the papaia stack.** The gateway now reads this older name as `team_reviewer`, the
  right to approve releases of tier T of any team. Look up who holds it in the papaia realm and take it from
  everyone who should not approve; `studio-reviewer` is the name to assign. A stand-alone installation
  with its own identity provider is not affected: there `reviewer` still gives no right.
- **Profile `kritis`.** `PAPAIA_STUDIO_FLOW_URL` and `PAPAIA_STUDIO_DATA_URL` must be `https`; otherwise the
  gateway names them and does not start, because a person's token would travel in clear.
- **Gateway, control plane and console together.** While they differ, nothing is damaged, and most of
  Studio works. Until all three are new: a new gateway refuses chat clients that build apps (`503`,
  `builder_clients_unknown`) while the control plane is older; console pages stay empty while gateway and
  console are of different releases; "My data" fails at an older control plane for a person who
  already sent a correction.
- **Preset `large`.** Its switch `builder_clients_enabled` is off and is enforced from now on: existing
  connections of chat clients end with the update. Whoever wants to keep them switches it on in the
  preset before or after ([presets.md](../governance/presets.md)).
- **Registered chat clients take effect.** Registrations stored earlier had no effect. Look through
  *Administration › Settings › External programs* after the update and switch off what should not
  connect. With several tenants, an id must also be registered in the default tenant
  (`PAPAIA_STUDIO_TENANT_DEFAULT`), or its sign-in does not start (ADR-0099). A registration of
  `papaia-studio-builder` with the class `public` lowers running connections at once. Registrations under
  a name of the platform (`papaia-studio-cli`, `papaia-studio-builder-mcp`, `papaia-work`) have no effect,
  and a waiting proposal under such a name can only be rejected.
- **Reasons of rejections.** From now on the person reads the reason a coordinator gives when rejecting
  a copy, an erasure or a correction ("My data" and the export). Tell the coordinators to write it for that
  reader. Requests rejected before the update show no reason.
- **Migration 0036** adds three columns to `subject_requests`; no setting changes. Erasure requests opened
  before the upgrade do not name the person's started and requested workflows, favourites and recent
  apps: open a new request to cover them.
- **Migrations 0037 and 0038** add what the approval rules need: who may decide an entry of a review, and which version
  ran when the review was opened. Reviews opened before the upgrade are read by their role names as until now.
- **Updates from now on.** With the papaia add-on, saving is refused while `papaia-ctl upgrade` holds the
  write lock (`STUDIO-HALT-003`, ADR-0100). Reading goes on until the containers restart.

## Standalone procedure

1. Read the release notes and the section "Before the upgrade to ..." of the release above.
2. Back up database, bundles and Git repositories, and keep `.env`
   ([backup-restore.md](backup-restore.md#procedure-compose)).
3. Put the files of the new release over the old ones (`deploy/`, for example `git checkout v0.3.0`).
   `.env` stays.
4. Set `PAPAIA_STUDIO_VERSION` in `.env` to the new release. The value from the installation names the
   old one: without this step `docker compose up -d` restarts the old images and reports no error.
   Compare `.env.example` for new variables; those of 0.3 (`PAPAIA_STUDIO_SPEECH_*`) are optional.
5. `docker compose pull --ignore-pull-failures`, then `docker compose up -d --wait`, which builds what no
   registry has (the proxy); with Helm, `helm upgrade`. Database migrations run on start as described
   above; a failed migration leaves the database unchanged and the service stopped.
6. Check that `docker compose ps` names the new version for every Studio image, and run the smoke
   test from the installation checklist.

## Rollback

Migrations are forward-only. To go back to the previous release, restore the backup taken before
the upgrade and start the previous images; as a papAIa add-on, `papaia-ctl rollback -y` does
this for the whole installation.

Stand-alone: put the files of the previous release back, set `PAPAIA_STUDIO_VERSION` to it and follow
[Restore](backup-restore.md#restore). The version alone does not lead back: `migrate` of the previous
release ends with status 3 (`Can't locate revision identified by '0038'`) and nothing starts. What was
entered or released after the backup is gone, and what was erased after it is back: open those erasures
again.

## Connector updates

A connector update can change tool schemas. Releases pin schemas by hash (DAT-02); after an update,
affected apps are denied with `schema_drift` until an administrator re-pins and — if the
capability diff is non-empty — a reviewer approves. Check the drift reports of
`/api/v1/connectors/{id}/tools` after connector updates.
