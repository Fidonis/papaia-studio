/**
 * Tenant settings: name, default language, support contact, which link
 * domains apps may open, how long security events and problem reports are
 * kept, how the gateway answers a volume anomaly, and row budgets, plus the
 * per-app quotas.
 *
 * The form sends only fields that changed, so two administrators editing
 * different settings do not overwrite each other, and the server validates
 * every value again. Name, logo and accent colour of the console are on the
 * branding tab (ADR-0059).
 */
import { type SubmitEvent, type ReactNode, useState } from "react";
import { useSearchParams } from "react-router";

import { useRead, useWrite } from "../../../api/queries";
import type { TenantSettings } from "../../../api/types";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { ErrorState } from "../../../components/Feedback";
import { Checkbox, SelectField, TextArea, TextField } from "../../../components/Form";
import { PageHeader } from "../../../components/PageHeader";
import { Tabs } from "../../../components/Tabs";
import { useToast } from "../../../components/Toasts";
import { useI18n } from "../../../i18n";
import { QuotasPanel } from "../AdminPanels";
import { ChatClientsPanel } from "../clients/ChatClientsPanel";
import { ProfilePanel } from "../profile/ProfilePanel";
import { inPlatform } from "../../../lib/frame";
import { BrandingPanel } from "./BrandingPanel";
import { QueryView, RequireCapability } from "../shared/ui";
import { parseList } from "../shared/people";

/** Examples of an allowed domain and a wildcard in the hint, shown verbatim. */
export const HOST_EXAMPLES = { host: "intranet.example.org", wildcard: "*.example.org" } as const;

const HOST_PATTERN = /^(\*\.)?[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$/u;

/** Host names in the link allowlist that are not valid DNS names (no schemes, no paths). */
export function invalidHosts(hosts: readonly string[]): string[] {
  return hosts.filter((h) => !HOST_PATTERN.test(h.toLowerCase()));
}

/** Fields of `next` that differ from `base` (deep comparison through JSON for lists). */
export function changedFields(base: TenantSettings, next: TenantSettings): TenantSettings {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(next)) {
    if (JSON.stringify(value) !== JSON.stringify(base[key as keyof TenantSettings])) out[key] = value;
  }
  return out;
}

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

function num(v: unknown): string {
  return typeof v === "number" ? String(v) : "";
}

function intOrNull(text: string): number | null {
  const n = Number.parseInt(text, 10);
  return Number.isFinite(n) && n >= 0 ? n : null;
}

function TenantForm({ settings }: { readonly settings: Readonly<Record<string, unknown>> }): ReactNode {
  const { t } = useI18n();
  const toast = useToast();
  const base: TenantSettings = settings;
  const [name, setName] = useState(str(settings["display_name"]));
  const [locale, setLocale] = useState(str(settings["default_locale"], "de"));
  const [support, setSupport] = useState(str(settings["support_contact"]));
  const [hosts, setHosts] = useState(Array.isArray(settings["link_allow_hosts"]) ? (settings["link_allow_hosts"] as unknown[]).filter((h): h is string => typeof h === "string").join("\n") : "");
  const [unlisted, setUnlisted] = useState(settings["link_allow_unlisted"] === true);
  const [eventDays, setEventDays] = useState(num(settings["security_event_retention_days"]));
  const [reportDays, setReportDays] = useState(num(settings["problem_report_retention_days"]));
  const [response, setResponse] = useState(str(settings["anomaly_response"], "notify"));
  const [factor, setFactor] = useState(num(settings["anomaly_spike_factor"]));
  const [appBudget, setAppBudget] = useState(num(settings["app_daily_row_budget"]));
  const [userBudget, setUserBudget] = useState(num(settings["user_daily_row_budget"]));
  const [error, setError] = useState<string | undefined>();
  const save = useWrite("updateTenantSettings", { onSuccess: () => { toast.show(t("adminArea.settings.saved"), "success"); } });
  const hostList = parseList(hosts);
  const badHosts = invalidHosts(hostList);
  const submit = (e: SubmitEvent): void => {
    e.preventDefault();
    if (badHosts.length > 0) {
      setError(t("adminArea.settings.hostsInvalid", { hosts: badHosts.join(", ") }));
      return;
    }
    const next: TenantSettings = {
      display_name: name.trim() === "" ? null : name.trim(),
      default_locale: locale === "en" ? "en" : "de",
      support_contact: support.trim() === "" ? null : support.trim(),
      link_allow_hosts: hostList.map((h) => h.toLowerCase()),
      link_allow_unlisted: unlisted,
      anomaly_response: response === "freeze" || response === "kill" ? response : "notify",
      app_daily_row_budget: intOrNull(appBudget),
      user_daily_row_budget: intOrNull(userBudget),
      ...(intOrNull(eventDays) === null ? {} : { security_event_retention_days: intOrNull(eventDays) ?? 0 }),
      ...(intOrNull(reportDays) === null ? {} : { problem_report_retention_days: intOrNull(reportDays) ?? 0 }),
      ...(Number.isFinite(Number.parseFloat(factor)) ? { anomaly_spike_factor: Number.parseFloat(factor) } : {}),
    };
    const diff = changedFields(base, next);
    setError(undefined);
    if (Object.keys(diff).length === 0) {
      toast.show(t("adminArea.settings.unchanged"), "info");
      return;
    }
    save.mutate([diff]);
  };
  return (
    <form className="stack-lg" onSubmit={submit} noValidate>
      <Card title={t("adminArea.settings.tenantTitle")} level={2}>
        <div className="form-grid form-grid--2">
          <TextField label={t("adminArea.settings.displayName")} value={name} onChange={setName} maxLength={120} />
          <SelectField label={t("adminArea.settings.locale")} value={locale} onChange={setLocale} options={[{ value: "de", label: "Deutsch" }, { value: "en", label: "English" }]} />
          <TextField label={t("adminArea.settings.support")} hint={t("adminArea.settings.supportHint")} value={support} onChange={setSupport} maxLength={200} />
        </div>
      </Card>
      <Card title={t("adminArea.settings.linksTitle")} description={t("adminArea.settings.linksIntro")} level={2}>
        <TextArea label={t("adminArea.settings.hosts")} hint={t("adminArea.settings.hostsHint", HOST_EXAMPLES)} value={hosts} onChange={setHosts} rows={5} {...(badHosts.length > 0 ? { error: t("adminArea.settings.hostsInvalid", { hosts: badHosts.join(", ") }) } : {})} />
        <Checkbox label={t("adminArea.settings.unlisted")} description={t("adminArea.settings.unlistedHint")} checked={unlisted} onChange={setUnlisted} />
      </Card>
      <Card title={t("adminArea.settings.retentionTitle")} level={2}>
        <div className="form-grid form-grid--2">
          <TextField type="number" label={t("adminArea.settings.eventRetention")} hint={t("adminArea.settings.daysHint")} value={eventDays} onChange={setEventDays} />
          <TextField type="number" label={t("adminArea.settings.reportRetention")} hint={t("adminArea.settings.daysHint")} value={reportDays} onChange={setReportDays} />
        </div>
      </Card>
      <Card title={t("adminArea.settings.anomalyTitle")} description={t("adminArea.settings.anomalyIntro")} level={2}>
        <div className="form-grid form-grid--2">
          <SelectField label={t("adminArea.settings.anomalyResponse")} value={response} onChange={setResponse} options={["notify", "freeze", "kill"].map((v) => ({ value: v, label: t(`adminArea.settings.responses.${v as "notify" | "freeze" | "kill"}`) }))} />
          <TextField type="number" label={t("adminArea.settings.spikeFactor")} hint={t("adminArea.settings.spikeFactorHint")} value={factor} onChange={setFactor} />
          <TextField type="number" label={t("adminArea.settings.appBudget")} hint={t("adminArea.settings.budgetHint")} value={appBudget} onChange={setAppBudget} />
          <TextField type="number" label={t("adminArea.settings.userBudget")} hint={t("adminArea.settings.budgetHint")} value={userBudget} onChange={setUserBudget} />
        </div>
      </Card>
      {error === undefined ? null : <p className="field__error" role="alert">{error}</p>}
      {save.isError ? <ErrorState error={save.error} triggered /> : null}
      <div className="btn-row">
        <Button type="submit" variant="primary" icon="check" busy={save.isPending}>
          {t("adminArea.settings.save")}
        </Button>
      </div>
    </form>
  );
}

function Settings(): ReactNode {
  const { t } = useI18n();
  const [params, setParams] = useSearchParams();
  const settings = useRead("tenantSettings", []);
  const tabs = [
    { id: "tenant", label: t("adminArea.settings.tabs.tenant"), icon: "building-2" as const, content: <QueryView query={settings}>{(s) => <TenantForm key={String(s.version)} settings={s.settings} />}</QueryView> },
    { id: "quotas", label: t("adminArea.settings.tabs.quotas"), icon: "gauge" as const, content: <div className="stack"><h2>{t("adminArea.settings.tabs.quotas")}</h2><QuotasPanel /></div> },
    { id: "profile", label: t("adminArea.profile.tab"), icon: "sliders-horizontal" as const, content: <ProfilePanel /> },
    { id: "clients", label: t("adminArea.clients.title"), icon: "message-square" as const, content: <ChatClientsPanel /> },
    // Part of the platform, name and logo come from the platform and the colours are fixed (PLT-28).
    ...(inPlatform() ? [] : [{ id: "branding", label: t("adminArea.settings.branding.tab"), icon: "layers" as const, content: <BrandingPanel /> }]),
  ];
  const requested = params.get("tab");
  const selected = tabs.some((x) => x.id === requested) ? (requested ?? "") : "tenant";
  // The sidebar links straight to the quotas tab; the heading names it so it matches the link (UX-12).
  const tabLabel = tabs.find((x) => x.id === selected && x.id !== "tenant")?.label;
  return (
    <>
      <PageHeader eyebrow={t("nav.sections.admin")} title={tabLabel === undefined ? t("adminArea.settings.title") : `${t("adminArea.settings.title")} · ${tabLabel}`} intro={t("adminArea.settings.intro")} />
      <Tabs label={t("adminArea.settings.title")} items={tabs} selected={selected} onSelect={(id) => { setParams({ tab: id }, { replace: true }); }} />
    </>
  );
}

export function SettingsPage(): ReactNode {
  const { t } = useI18n();
  return (
    <RequireCapability capability="platformWrite" title={t("adminArea.settings.title")}>
      <Settings />
    </RequireCapability>
  );
}
