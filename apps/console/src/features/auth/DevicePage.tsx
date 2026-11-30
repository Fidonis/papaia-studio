/**
 * CLI and builder sign-ins (device flow, ADR-0021).
 *
 * Confirming a device code is deliberately *not* done here: the gateway's
 * own confirmation page (`/gw/v1/oauth/device`) runs without scripts, shows
 * the client, the channel and the code, and puts "Deny" first. The console
 * only collects the code (normalised exactly like the gateway does) and
 * hands over to that page with a top-level navigation, so a malicious page
 * cannot trick the console into approving a code in the background.
 *
 * The wording is phishing-resistant: approve only a code you started
 * yourself, on this device, just now. Someone who sends you a code and asks
 * you to enter it is trying to take over your access.
 *
 * Below, the person sees their active sign-ins and can revoke each one.
 */
import { type SubmitEvent, type ReactNode, useState } from "react";
import { useSearchParams } from "react-router";

import { useApi } from "../../api/context";
import { useRead, useWrite } from "../../api/queries";
import type { DeviceGrant } from "../../api/types";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { ConfirmDialog } from "../../components/Dialog";
import { type Column, DataTable } from "../../components/DataTable";
import { Alert, Badge, ErrorState } from "../../components/Feedback";
import { DataClassBadge } from "../../components/Governance";
import { Checkbox, TextField } from "../../components/Form";
import { PageHeader } from "../../components/PageHeader";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";
import "./auth.css";

/** Alphabet and length of gateway user codes (`papaia_studio_gateway.oauth`). */
export const USER_CODE_ALPHABET = "BCDFGHJKMNPQRSTVWXZ";
export const USER_CODE_LENGTH = 8;
const USER_CODE_PATTERN = new RegExp(`^[${USER_CODE_ALPHABET}]{${String(USER_CODE_LENGTH)}}$`, "u");

/** Canonical code (upper case, no separators) or undefined when malformed; mirrors the gateway. */
export function normalizeUserCode(value: string): string | undefined {
  const cleaned = value.toUpperCase().replace(/[- ]/gu, "");
  return USER_CODE_PATTERN.test(cleaned) ? cleaned : undefined;
}

/** "BCDF-GHJK" for display. */
export function formatUserCode(code: string): string {
  return `${code.slice(0, 4)}-${code.slice(4)}`;
}

function CodeForm(): ReactNode {
  const { t } = useI18n();
  const api = useApi();
  const [params] = useSearchParams();
  const [code, setCode] = useState(params.get("user_code") ?? "");
  const [own, setOwn] = useState(false);
  const [error, setError] = useState<string | undefined>();
  const [ownError, setOwnError] = useState<string | undefined>();

  const submit = (event: SubmitEvent): void => {
    event.preventDefault();
    const normalized = normalizeUserCode(code);
    setError(normalized === undefined ? t("device.codeInvalid") : undefined);
    setOwnError(own ? undefined : t("device.ownRequired"));
    if (normalized === undefined || !own) return;
    // Top-level navigation: the gateway page shows client and channel and asks again.
    window.location.assign(api.deviceConfirmUrl(normalized));
  };

  return (
    <form onSubmit={submit} noValidate className="stack-sm device-form">
      <Alert tone="warning" title={t("device.warnTitle")}>
        <p>{t("device.warn")}</p>
      </Alert>
      <TextField
        label={t("device.code")}
        hint={t("device.codeHint")}
        value={code}
        onChange={setCode}
        error={error}
        required
        maxLength={12}
        autoComplete="off"
        className="device-code"
      />
      <Checkbox label={t("device.own")} checked={own} onChange={setOwn} {...(ownError === undefined ? {} : { error: ownError })} />
      <p className="meta">{t("device.next")}</p>
      <div>
        <Button type="submit" variant="primary" iconEnd="external-link">
          {t("device.continue")}
        </Button>
      </div>
    </form>
  );
}

function Grants(): ReactNode {
  const { t, dateTime, relativeTime, label } = useI18n();
  const toast = useToast();
  const grants = useRead("deviceGrants", []);
  const [pending, setPending] = useState<DeviceGrant | undefined>();
  const revoke = useWrite("revokeDeviceGrant", {
    onSuccess: () => {
      setPending(undefined);
      toast.show(t("device.revoked"), "success");
    },
  });
  const columns: Column<DeviceGrant>[] = [
    {
      id: "client",
      header: t("device.client"),
      rowHeader: true,
      cell: (g) => (
        <span className="device-client">
          <span>{g.client_name}</span>
          <code className="meta">{g.client_id}</code>
        </span>
      ),
      sortValue: (g) => g.client_name,
    },
    { id: "channel", header: t("device.channel"), cell: (g) => <Badge tone="neutral">{label("device.channels", g.channel)}</Badge> },
    { id: "ceiling", header: t("device.ceiling"), cell: (g) => <DataClassBadge value={g.class_ceiling} /> },
    { id: "created", header: t("device.created"), cell: (g) => dateTime(g.created_at), sortValue: (g) => g.created_at },
    { id: "expires", header: t("device.expires"), cell: (g) => relativeTime(g.expires_at), sortValue: (g) => g.expires_at },
    {
      id: "revoke",
      header: t("device.actions"),
      hideable: false,
      cell: (g) => (
        <Button
          size="sm"
          variant="danger"
          icon="log-out"
          aria-label={t("device.revokeNamed", { client: g.client_name })}
          onClick={() => {
            revoke.reset();
            setPending(g);
          }}
        >
          {t("device.revoke")}
        </Button>
      ),
    },
  ];
  return (
    <>
      <DataTable
        caption={t("device.grantsTitle")}
        columns={columns}
        rows={grants.data?.items}
        getRowId={(g) => g.id}
        loading={grants.isPending}
        error={grants.isError ? grants.error : undefined}
        onRetry={() => void grants.refetch()}
        emptyTitle={t("device.noGrantsTitle")}
        emptyText={t("device.noGrants")}
        emptyIllustration="done"
      />
      <ConfirmDialog
        open={pending !== undefined}
        title={t("device.revokeTitle")}
        description={t("device.revokeText", { client: pending?.client_name ?? "" })}
        confirmLabel={t("device.revoke")}
        tone="danger"
        busy={revoke.isPending}
        onCancel={() => {
          setPending(undefined);
        }}
        onConfirm={() => {
          if (pending !== undefined) revoke.mutate([pending.id]);
        }}
      >
        {revoke.isError ? <ErrorState error={revoke.error} triggered /> : null}
      </ConfirmDialog>
    </>
  );
}

export function DevicePage(): ReactNode {
  const { t } = useI18n();
  return (
    <>
      <PageHeader title={t("device.title")} intro={t("device.intro")} />
      <div className="device-grid">
        <Card title={t("device.confirmTitle")} description={t("device.confirmIntro")} icon="key-round" landmark>
          <CodeForm />
        </Card>
        <Card title={t("device.aboutTitle")} icon="shield-check" landmark>
          <ul className="device-facts">
            <li>{t("device.facts.ceiling")}</li>
            <li>{t("device.facts.rights")}</li>
            <li>{t("device.facts.expiry")}</li>
            <li>{t("device.facts.revoke")}</li>
          </ul>
        </Card>
      </div>
      {/* The table is its own labelled region; a second landmark with the same name would be ambiguous. */}
      <div className="stack-sm">
        <h2>{t("device.grantsTitle")}</h2>
        <p className="meta">{t("device.grantsIntro")}</p>
        <Grants />
      </div>
    </>
  );
}
