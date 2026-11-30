/**
 * Kiosk devices (contract §5 S9).
 *
 * Shared terminals on the shop floor run a few released apps for many
 * people. Each person signs in with their own account (badge, passkey or
 * code at the IdP); the device only restricts which apps it starts, how long
 * a session may stay idle and whether exports are allowed. Administrators
 * register a device here, read out a one-time enrolment code on the device,
 * and revoke it when it is lost or retired. A device never holds a person's
 * rights; revoking it ends its sessions immediately.
 */
import { type ReactNode, useState } from "react";

import type { KioskDevice, KioskDeviceInput } from "../../../api/contract02";
import { useRead, useWrite } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { type Column, DataTable } from "../../../components/DataTable";
import { ConfirmDialog, Dialog } from "../../../components/Dialog";
import { Badge, errorMessage, ErrorState } from "../../../components/Feedback";
import { Combobox } from "../../../components/Combobox";
import { Checkbox, TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { RequireCapability } from "../shared/ui";

/** Address a kiosk device is enrolled at; the hints show it verbatim. */
export const ENROL_ADDRESS = "/kiosk/enrol";

/**
 * Bounds the server enforces too (`api/kiosk.py`; ADR-0037 floor: idle at most
 * 600 s, the active rule set may allow less); the form checks them first so the
 * message is specific. `appsMax` is the API's limit per device.
 */
export const KIOSK_BOUNDS = { idleMin: 30, idleMax: 600, sessionMin: 5, sessionMax: 720, appsMax: 50 } as const;

export interface KioskFormState {
  readonly name: string;
  readonly location: string;
  /** App ids chosen in the picker, in the order chosen. */
  readonly apps: readonly string[];
  readonly idle: string;
  readonly session: string;
  readonly allowExport: boolean;
}

export type KioskFormError = "name" | "apps" | "idle" | "session";

/** Validates the form and builds the request, or names the first wrong field. */
export function kioskInput(state: KioskFormState): { readonly input: KioskDeviceInput } | { readonly error: KioskFormError } {
  const idle = Number(state.idle);
  const session = Number(state.session);
  const apps = [...new Set(state.apps)];
  if (state.name.trim().length < 2) return { error: "name" };
  if (apps.length === 0 || apps.length > KIOSK_BOUNDS.appsMax) return { error: "apps" };
  if (!Number.isInteger(idle) || idle < KIOSK_BOUNDS.idleMin || idle > KIOSK_BOUNDS.idleMax) return { error: "idle" };
  if (!Number.isInteger(session) || session < KIOSK_BOUNDS.sessionMin || session > KIOSK_BOUNDS.sessionMax) return { error: "session" };
  return {
    input: {
      name: state.name.trim(),
      location: state.location.trim(),
      allowed_app_ids: apps,
      idle_seconds: idle,
      max_session_minutes: session,
      allow_export: state.allowExport,
    },
  };
}

/** An app the administrator can allow on a device, as the picker shows it. */
export interface KioskAppChoice {
  readonly id: string;
  readonly name: string;
  readonly slug: string;
  readonly released: boolean;
}

/**
 * Multi-select of apps by name (UI-13): a combobox to add one, and the chosen
 * apps as a list with a remove button each. Ids the server does not list (an
 * archived app) stay visible as "unknown" so the administrator can remove them.
 */
export function KioskAppPicker({
  choices,
  value,
  onChange,
  error,
}: {
  readonly choices: readonly KioskAppChoice[];
  readonly value: readonly string[];
  readonly onChange: (next: readonly string[]) => void;
  readonly error?: string;
}): ReactNode {
  const { t } = useI18n();
  const byId = new Map(choices.map((c) => [c.id, c]));
  const options = choices
    .filter((c) => !value.includes(c.id))
    .map((c) => ({ value: c.id, label: c.name, description: c.released ? c.slug : t("adminArea.kiosk.appNotReleased", { slug: c.slug }) }));
  const full = value.length >= KIOSK_BOUNDS.appsMax;
  return (
    <div className="stack stack--sm">
      <Combobox
        label={t("adminArea.kiosk.apps")}
        hint={t("adminArea.kiosk.appsHint", { max: KIOSK_BOUNDS.appsMax })}
        options={options}
        value={null}
        clearable={false}
        disabled={full}
        required
        onChange={(id) => {
          if (id !== null && !value.includes(id)) onChange([...value, id]);
        }}
        {...(error === undefined ? {} : { error })}
      />
      {value.length === 0 ? (
        <p className="meta">{t("adminArea.kiosk.appsNone")}</p>
      ) : (
        <ul className="kiosk-apps" aria-label={t("adminArea.kiosk.appsChosen")}>
          {value.map((id) => {
            const choice = byId.get(id);
            const name = choice?.name ?? t("adminArea.kiosk.appUnknown");
            return (
              <li key={id} className="kiosk-apps__item">
                <span className="kiosk-apps__name">{name}</span>
                <span className="meta mono">{choice?.slug ?? id}</span>
                <Button
                  small
                  variant="ghost"
                  icon="x"
                  aria-label={t("adminArea.kiosk.removeApp", { name })}
                  onClick={() => {
                    onChange(value.filter((v) => v !== id));
                  }}
                >
                  {t("adminArea.kiosk.remove")}
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function DeviceDialog({ device, open, onClose }: { readonly device: KioskDevice | null; readonly open: boolean; readonly onClose: () => void }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const [state, setState] = useState<KioskFormState>({
    name: device?.name ?? "",
    location: device?.location ?? "",
    apps: device?.allowed_app_ids ?? [],
    idle: String(device?.idle_seconds ?? 120),
    session: String(device?.max_session_minutes ?? 60),
    allowExport: device?.allow_export ?? false,
  });
  const [error, setError] = useState<KioskFormError | null>(null);
  const choices = useRead("kioskAppChoices", []);
  const done = (): void => {
    toast.show(t("adminArea.kiosk.saved"), "success");
    onClose();
  };
  const create = useWrite("createKioskDevice", { onSuccess: done });
  const update = useWrite("updateKioskDevice", { onSuccess: done });
  const write = device === null ? create : update;
  const set = (patch: Partial<KioskFormState>): void => { setState((prev) => ({ ...prev, ...patch })); };
  const submit = (): void => {
    const result = kioskInput(state);
    if ("error" in result) {
      setError(result.error);
      return;
    }
    setError(null);
    if (device === null) create.mutate([result.input]);
    else update.mutate([device.id, result.input]);
  };
  const fieldError = (field: KioskFormError): { error?: string } => (error === field ? { error: t(`adminArea.kiosk.errors.${field}`, KIOSK_BOUNDS) } : {});
  return (
    <Dialog
      open={open}
      title={device === null ? t("adminArea.kiosk.addTitle") : t("adminArea.kiosk.editTitle", { name: device.name })}
      description={t("adminArea.kiosk.formIntro", { address: ENROL_ADDRESS })}
      onClose={onClose}
      dismissible={false}
      footer={
        <Button variant="primary" busy={write.isPending} onClick={submit}>
          {t("adminArea.kiosk.save")}
        </Button>
      }
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <TextField label={t("adminArea.kiosk.name")} value={state.name} onChange={(v) => { set({ name: v }); }} required maxLength={80} {...fieldError("name")} />
        <TextField label={t("adminArea.kiosk.location")} value={state.location} onChange={(v) => { set({ location: v }); }} maxLength={120} />
        <KioskAppPicker choices={choices.data ?? []} value={state.apps} onChange={(apps) => { set({ apps }); }} {...fieldError("apps")} />
        {choices.isError ? <ErrorState error={choices.error} onRetry={() => { void choices.refetch(); }} /> : null}
        <div className="form-grid form-grid--2">
          <TextField type="number" min={KIOSK_BOUNDS.idleMin} max={KIOSK_BOUNDS.idleMax} label={t("adminArea.kiosk.idle")} hint={t("adminArea.kiosk.idleHint", KIOSK_BOUNDS)} value={state.idle} onChange={(v) => { set({ idle: v }); }} required {...fieldError("idle")} />
          <TextField type="number" label={t("adminArea.kiosk.session")} hint={t("adminArea.kiosk.sessionHint", KIOSK_BOUNDS)} value={state.session} onChange={(v) => { set({ session: v }); }} required {...fieldError("session")} />
        </div>
        <Checkbox label={t("adminArea.kiosk.allowExport")} description={t("adminArea.kiosk.allowExportHint")} checked={state.allowExport} onChange={(v) => { set({ allowExport: v }); }} />
        {write.isError ? <ErrorState error={write.error} triggered /> : null}
      </form>
    </Dialog>
  );
}

function EnrolmentDialog({ device, onClose }: { readonly device: KioskDevice; readonly onClose: () => void }): ReactNode {
  const { t, dateTime } = useI18n();
  const code = useWrite("kioskEnrolmentCode");
  return (
    <Dialog
      open
      title={t("adminArea.kiosk.enrolTitle", { name: device.name })}
      description={t("adminArea.kiosk.enrolIntro", { address: ENROL_ADDRESS })}
      onClose={onClose}
      footer={
        code.data === undefined ? (
          <Button variant="primary" icon="key-round" busy={code.isPending} onClick={() => { code.mutate([device.id]); }}>
            {t("adminArea.kiosk.createCode")}
          </Button>
        ) : undefined
      }
    >
      <div className="stack" aria-live="polite">
        {code.data === undefined ? null : (
          <>
            <p className="kiosk-code mono">{code.data.code}</p>
            <p className="meta">{t("adminArea.kiosk.codeExpires", { at: dateTime(code.data.expires_at) })}</p>
          </>
        )}
        {code.isError ? <ErrorState error={code.error} triggered /> : null}
      </div>
    </Dialog>
  );
}

function Devices(): ReactNode {
  const tr = useI18n();
  const { t, dateTime, number } = tr;
  const toast = useToast();
  const devices = useRead("kioskDevices", []);
  const [editing, setEditing] = useState<KioskDevice | null | "new">(null);
  const [enrolling, setEnrolling] = useState<KioskDevice | null>(null);
  const [revoking, setRevoking] = useState<KioskDevice | null>(null);
  const revoke = useWrite("revokeKioskDevice", {
    onSuccess: () => {
      toast.show(t("adminArea.kiosk.revoked"), "success");
      setRevoking(null);
    },
  });
  const columns: Column<KioskDevice>[] = [
    { id: "name", header: t("adminArea.kiosk.name"), rowHeader: true, sortValue: (d) => d.name, cell: (d) => d.name },
    { id: "location", header: t("adminArea.kiosk.location"), cell: (d) => (d.location === "" ? "–" : d.location) },
    { id: "apps", header: t("adminArea.kiosk.appsShort"), numeric: true, cell: (d) => number(d.allowed_app_ids.length) },
    { id: "idle", header: t("adminArea.kiosk.idleShort"), numeric: true, cell: (d) => t("adminArea.kiosk.seconds", { n: d.idle_seconds }) },
    {
      id: "state",
      header: t("adminArea.kiosk.state"),
      cell: (d) =>
        d.revoked_at !== null ? (
          <Badge tone="neutral">{t("adminArea.kiosk.revokedOn", { at: dateTime(d.revoked_at) })}</Badge>
        ) : d.enrolled === true ? (
          <Badge tone="success">{t("adminArea.kiosk.enrolled")}</Badge>
        ) : (
          <Badge tone="warning">{t("adminArea.kiosk.notEnrolled")}</Badge>
        ),
    },
    {
      id: "actions",
      header: t("adminArea.common.actions"),
      hideable: false,
      cell: (d) =>
        d.revoked_at !== null ? null : (
          <div className="btn-row">
            <Button small variant="ghost" icon="pencil" onClick={() => { setEditing(d); }}>
              {t("adminArea.kiosk.edit")}
            </Button>
            <Button small variant="ghost" icon="key-round" onClick={() => { setEnrolling(d); }}>
              {t("adminArea.kiosk.enrol")}
            </Button>
            <Button small variant="ghost" icon="ban" onClick={() => { setRevoking(d); }}>
              {t("adminArea.kiosk.revoke")}
            </Button>
          </div>
        ),
    },
  ];
  return (
    <>
      <PageHeader
        eyebrow={t("nav.sections.admin")}
        title={t("adminArea.kiosk.title")}
        intro={t("adminArea.kiosk.intro")}
        actions={
          <Button variant="primary" icon="plus" onClick={() => { setEditing("new"); }}>
            {t("adminArea.kiosk.add")}
          </Button>
        }
      />
      <DataTable
        caption={t("adminArea.kiosk.title")}
        columns={columns}
        rows={devices.data}
        getRowId={(d) => d.id}
        loading={devices.isFetching}
        error={devices.error ?? undefined}
        onRetry={() => { void devices.refetch(); }}
        emptyTitle={t("adminArea.kiosk.emptyTitle")}
        emptyText={t("adminArea.kiosk.empty")}
      />
      {editing === null ? null : <DeviceDialog key={editing === "new" ? "new" : editing.id} device={editing === "new" ? null : editing} open onClose={() => { setEditing(null); }} />}
      {enrolling === null ? null : <EnrolmentDialog device={enrolling} onClose={() => { setEnrolling(null); }} />}
      <ConfirmDialog
        open={revoking !== null}
        title={t("adminArea.kiosk.revokeTitle", { name: revoking?.name ?? "" })}
        description={t("adminArea.kiosk.revokeIntro")}
        confirmLabel={t("adminArea.kiosk.revoke")}
        tone="danger"
        busy={revoke.isPending}
        {...(revoke.isError ? { error: errorMessage(tr, revoke.error) } : {})}
        onCancel={() => { setRevoking(null); }}
        onConfirm={() => { if (revoking !== null) revoke.mutate([revoking.id]); }}
      />
    </>
  );
}

export function KioskDevicesPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="platformWrite" title={t("adminArea.kiosk.title")}>
      <Devices />
    </RequireCapability>
  );
}
