# Runbook: trail export behind

Alert `PapaiaStudioTrailExportBehind`: trail events wait and no batch reached the SIEM for
15 minutes ([ADR-0068](../../adr/0068-security-profile-kritis.md)). Nothing is lost: the control
plane keeps the position and sends again until the SIEM acknowledges.

## Check

1. Control plane log `papaia_studio.control_plane.jobs`: `job trail_export failed` names the
   cause (`SIEM answered 503`, `SIEM not reachable: ConnectError`).
2. TLS: certificate of the SIEM against `PAPAIA_STUDIO_CP_SIEM_TLS_CA_FILE`; validity of the
   client certificate; under `kritis` the SIEM must offer TLS 1.3.
3. The scheduler runs (`PAPAIA_STUDIO_CP_SCHEDULER_ENABLED`) and one replica holds the lead.

## Act

Repair the SIEM link. The backlog drains by itself, 20 batches per tenant and tick; the receiver
deduplicates repeated events by `(tenant, seq)`.
