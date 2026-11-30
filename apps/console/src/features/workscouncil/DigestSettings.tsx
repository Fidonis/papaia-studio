/**
 * The member's works-council mail digest (contract §4 M8, ADR-0056).
 *
 * The digest is a reminder, not a second feed: it carries the app name,
 * purpose, status and deadline and links back here. It goes to the verified
 * address of the sign-in, and only inside the organisation's mail domains;
 * this card shows which address (masked) and lets the member switch the mail
 * off, choose weekly or daily overviews, an immediate mail for new
 * presentations, and the language. Every change is recorded in the trail.
 */
import type { ReactNode } from "react";

import type { WcDigestCadence, WcDigestInput, WcDigestSettings } from "../../api/contract02";
import { useRead, useWrite } from "../../api/queries";
import { Card } from "../../components/Card";
import { Alert, ErrorState, LoadingBlock } from "../../components/Feedback";
import { SelectField, Switch } from "../../components/Form";
import { useToast } from "../../components/Toasts";
import { useI18n } from "../../i18n";

const CADENCES: readonly WcDigestCadence[] = ["weekly", "daily"];

/** What the server needs from current settings plus one change. */
export function digestInput(current: WcDigestSettings, change: Partial<WcDigestInput>): WcDigestInput {
  return {
    enabled: current.enabled,
    cadence: current.cadence,
    immediate: current.immediate,
    locale: current.locale,
    ...change,
  };
}

function Form({ settings }: { readonly settings: WcDigestSettings }): ReactNode {
  const { t, dateTime } = useI18n();
  const toast = useToast();
  const save = useWrite("setWorksCouncilDigest", {
    onSuccess: () => { toast.show(t("worksCouncil.digest.saved"), "success"); },
  });
  const change = (next: Partial<WcDigestInput>): void => {
    save.mutate([digestInput(settings, next)]);
  };
  const off = !settings.enabled;
  return (
    <>
      {settings.address_refused ? (
        <Alert tone="warning">{t("worksCouncil.digest.addressRefused")}</Alert>
      ) : settings.address_known ? (
        <p className="muted">{t("worksCouncil.digest.address", { address: settings.address_hint ?? "" })}</p>
      ) : (
        <Alert tone="info">{t("worksCouncil.digest.addressUnknown")}</Alert>
      )}
      <Switch
        label={t("worksCouncil.digest.enabled")}
        description={t("worksCouncil.digest.enabledHint")}
        checked={settings.enabled}
        busy={save.isPending}
        onChange={(enabled) => { change({ enabled }); }}
      />
      <Switch
        label={t("worksCouncil.digest.immediate")}
        description={t("worksCouncil.digest.immediateHint")}
        checked={settings.immediate}
        disabled={off}
        busy={save.isPending}
        onChange={(immediate) => { change({ immediate }); }}
      />
      <SelectField
        label={t("worksCouncil.digest.cadence")}
        value={settings.cadence}
        disabled={off || save.isPending}
        options={CADENCES.map((value) => ({ value, label: t(`worksCouncil.digest.cadences.${value}`) }))}
        onChange={(value) => { change({ cadence: value === "daily" ? "daily" : "weekly" }); }}
      />
      <SelectField
        label={t("worksCouncil.digest.locale")}
        hint={t("worksCouncil.digest.localeHint", { locale: t(`worksCouncil.digest.locales.${settings.effective_locale}`) })}
        value={settings.locale ?? ""}
        disabled={off || save.isPending}
        emptyLabel={t("worksCouncil.digest.localeAuto")}
        options={(["de", "en"] as const).map((value) => ({ value, label: t(`worksCouncil.digest.locales.${value}`) }))}
        onChange={(value) => { change({ locale: value === "de" || value === "en" ? value : null }); }}
      />
      {settings.last_sent_at === null ? null : (
        <p className="muted">{t("worksCouncil.digest.lastSent", { date: dateTime(settings.last_sent_at) })}</p>
      )}
      {save.error === null ? null : <ErrorState error={save.error} triggered />}
    </>
  );
}

/** Card with the caller's digest settings; nothing when the operator has not switched the digest on. */
export function DigestSettings(): ReactNode {
  const { t } = useI18n();
  const settings = useRead("worksCouncilDigest", []);
  if (settings.data !== undefined && !settings.data.available) return null;
  return (
    <Card title={t("worksCouncil.digest.title")} description={t("worksCouncil.digest.intro")} icon="mail">
      {settings.isPending ? (
        <LoadingBlock lines={2} />
      ) : settings.error !== null ? (
        <ErrorState error={settings.error} onRetry={() => { void settings.refetch(); }} />
      ) : (
        <Form settings={settings.data} />
      )}
    </Card>
  );
}
