/**
 * What every block on a Data metric says about its figures (S-16, STU-18):
 * the time Data read them, the data class, the review status with its
 * explanation, a newer version of the metric (for the app's owners only, the
 * gateway decides) and the way to how the figure is calculated.
 */
import type { DataMetricResult } from "@papaia-studio/sdk";
import type { ComponentChild } from "preact";

import { html, type Env } from "./env.js";
import { localeTag, type MessageKey } from "./i18n.js";

const CLASSES: ReadonlySet<string> = new Set(["public", "internal", "partner_contact", "personal", "employee", "confidential", "special", "professional_secret"]);

/** "23.11.2026, 09:15" in the viewer's time zone; the raw text when it is no time. */
export function formatAsOf(value: string, env: Env): string {
  const moment = new Date(value);
  if (Number.isNaN(moment.getTime())) return value;
  return new Intl.DateTimeFormat(localeTag(env.locale), { dateStyle: "medium", timeStyle: "short" }).format(moment);
}

/** Data's page of another version of the metric (the evidence address names the version). */
export function versionUrl(evidence: string | undefined, version: number): string | undefined {
  if (evidence === undefined) return undefined;
  return /\/versions\/\d+$/u.test(evidence) ? evidence.replace(/\/versions\/\d+$/u, `/versions/${String(version)}`) : evidence;
}

function open(env: Env, url: string): void {
  // The shell asks before it leaves the app; a refusal there is the person's choice.
  env.hub.client.ui.openLink(url).catch(() => undefined);
}

export function DataFacts({ meta, env }: { meta: DataMetricResult; env: Env }): ComponentChild {
  const status = meta.metric.status;
  const badge = status === "ungeprueft" || status === "veraltet" ? (`data.status.${status}` as MessageKey) : undefined;
  const dataClass = CLASSES.has(meta.dataClass) ? env.t(`data.class.${meta.dataClass}` as MessageKey) : meta.dataClass;
  const newer = meta.latestVersion > meta.metric.version ? versionUrl(meta.evidenceUrl, meta.latestVersion) : undefined;
  const evidence = meta.evidenceUrl;
  return html`<div class="pb-data-facts">
    <p class="pb-data-meta">
      <span>${env.t("data.as_of", { time: formatAsOf(meta.asOf, env) })}</span>
      <span>${env.t("data.class", { class: dataClass })}</span>
      ${badge === undefined ? null : html`<span class="pb-badge">${env.t(badge)}</span>`}
    </p>
    ${badge === undefined ? null : html`<p class="pb-data-help">${env.t(`${badge}_help` as MessageKey)}</p>`}
    ${meta.latestVersion > meta.metric.version
      ? html`<div class="pb-data-notice" role="status">
          <p>${env.t("data.new_version", { version: meta.latestVersion })}</p>
          ${newer === undefined
            ? null
            : html`<button type="button" class="pb-button" onClick=${() => {
                open(env, newer);
              }}>${env.t("data.view")}</button>`}
        </div>`
      : null}
    ${evidence === undefined
      ? null
      : html`<button type="button" class="pb-link" onClick=${() => {
          open(env, evidence);
        }}>${env.t("data.evidence")}</button>`}
  </div>`;
}
