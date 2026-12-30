/**
 * What an app of a catalog needs, in plain words for its card (ADR-0116).
 * The server derives the requirements from the bundle's manifest and refuses a
 * bundle that asks for more than its card shows.
 */
import type { CatalogRequirements } from "../../api/types";

/** A line of the card: a message key and its values. */
export interface Need {
  readonly key: string;
  readonly values?: Readonly<Record<string, string>>;
}

const PERSONAL_OR_HIGHER = new Set(["personal", "employee", "confidential", "special", "professional_secret"]);

/** The needs of an app, most relevant first. */
export function needsOf(r: CatalogRequirements): Need[] {
  const needs: Need[] = [];
  for (const process of r.flow) needs.push({ key: "appCatalog.needs.flow", values: { name: process } });
  for (const [connector, tools] of Object.entries(r.connectors)) needs.push({ key: "appCatalog.needs.connector", values: { name: connector, functions: tools.join(", ") } });
  for (const view of r.views) needs.push({ key: "appCatalog.needs.view", values: { name: view } });
  if (r.models.length > 0) needs.push({ key: "appCatalog.needs.model" });
  if (r.personal_data || r.data_classes.some((c) => PERSONAL_OR_HIGHER.has(c))) needs.push({ key: "appCatalog.needs.personal" });
  if (r.media.includes("speech")) needs.push({ key: "appCatalog.needs.speech" });
  if (r.media.includes("photo")) needs.push({ key: "appCatalog.needs.photo" });
  if (r.exports.length > 0) needs.push({ key: "appCatalog.needs.export", values: { formats: r.exports.join(", ").toUpperCase() } });
  for (const channel of r.egress) needs.push({ key: "appCatalog.needs.egress", values: { name: channel } });
  return needs;
}

/** Whether an app matches a search text (name, summary, vendor, categories). */
export function matches(app: { readonly name: string; readonly summary: string; readonly vendor: string; readonly categories: readonly string[] }, query: string): boolean {
  const q = query.trim().toLocaleLowerCase("de");
  if (q === "") return true;
  return [app.name, app.summary, app.vendor, ...app.categories].some((text) => text.toLocaleLowerCase("de").includes(q));
}
