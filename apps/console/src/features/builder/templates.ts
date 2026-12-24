/**
 * Starter templates (spec §11) for the console: what the gallery shows and
 * how a new app is created from one.
 *
 * The template files are the repository's `templates/<name>` directories,
 * bundled as text (one chunk per template, loaded on demand). The console
 * rewrites only the manifest's `slug`, `name`, `team` and `description` (see
 * `manifestEdit.ts`); everything else, including `visibility.reach: private`,
 * stays as shipped, so a new app starts private and is widened only through a
 * reviewed change.
 */
import type { IconName } from "../../components/Icon";
import { setMetadata } from "./manifestEdit";

export const TEMPLATE_IDS = [
  "form-approval",
  "kpi-dashboard",
  "calculator",
  "document-search",
  "checklist",
  "summary-assistant",
  "christmas-bingo",
  "management-dashboard",
  "wall-display",
  "voice-app",
] as const;
export type TemplateId = (typeof TEMPLATE_IDS)[number];

/** Gallery facts per template; they mirror `templates/README.md`. */
export interface TemplateInfo {
  readonly id: TemplateId;
  readonly icon: IconName;
  /** Permission kinds the template declares (manifest `spec.permissions[].kind`). */
  readonly permissions: readonly ("store" | "export" | "view" | "tool" | "llm" | "media")[];
  /** Risk tier as shipped. */
  readonly tier: "G" | "T" | "H";
  /** Minimum qualification to publish it beyond oneself. */
  readonly level: 1 | 2 | 3;
  /** Shows figures only with the demo connector, or once its functions are replaced by ones of the same shape. */
  readonly demo?: true;
}

export const TEMPLATES: readonly TemplateInfo[] = [
  { id: "form-approval", icon: "clipboard-check", permissions: ["store", "export"], tier: "H", level: 3 },
  { id: "kpi-dashboard", icon: "chart-column", permissions: ["view", "export"], tier: "G", level: 1 },
  { id: "calculator", icon: "sliders-horizontal", permissions: [], tier: "G", level: 1 },
  { id: "document-search", icon: "file-search", permissions: ["tool"], tier: "G", level: 1 },
  { id: "checklist", icon: "list-checks", permissions: ["store"], tier: "G", level: 1 },
  { id: "summary-assistant", icon: "sparkles", permissions: ["llm"], tier: "G", level: 1 },
  { id: "christmas-bingo", icon: "layout-grid", permissions: ["store"], tier: "G", level: 1 },
  { id: "management-dashboard", icon: "gauge", permissions: ["tool"], tier: "G", level: 1, demo: true },
  { id: "wall-display", icon: "monitor", permissions: ["tool"], tier: "G", level: 1, demo: true },
  { id: "voice-app", icon: "mic", permissions: ["tool", "store", "media"], tier: "G", level: 1, demo: true },
];

export function isTemplateId(value: string | null | undefined): value is TemplateId {
  return (TEMPLATE_IDS as readonly (string | null | undefined)[]).includes(value);
}

const LOADERS: Readonly<Record<TemplateId, () => Promise<{ default: Readonly<Record<string, string>> }>>> = {
  "form-approval": () => import("./templateBundles/form-approval"),
  "kpi-dashboard": () => import("./templateBundles/kpi-dashboard"),
  calculator: () => import("./templateBundles/calculator"),
  "document-search": () => import("./templateBundles/document-search"),
  checklist: () => import("./templateBundles/checklist"),
  "summary-assistant": () => import("./templateBundles/summary-assistant"),
  "christmas-bingo": () => import("./templateBundles/christmas-bingo"),
  "management-dashboard": () => import("./templateBundles/management-dashboard"),
  "wall-display": () => import("./templateBundles/wall-display"),
  "voice-app": () => import("./templateBundles/voice-app"),
};

/** Files of a template keyed by their path inside the app (`index.html`, `vendor/...`). */
export async function loadTemplate(id: TemplateId): Promise<Map<string, string>> {
  const bundle = (await LOADERS[id]()).default;
  const marker = `/templates/${id}/`;
  const files = new Map<string, string>();
  for (const [key, content] of Object.entries(bundle)) {
    const at = key.indexOf(marker);
    if (at < 0) continue;
    files.set(key.slice(at + marker.length), content);
  }
  return files;
}

/** Base64 of the UTF-8 bytes of `text` (the wire form of `FileIn.content_base64`). */
export function utf8Base64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export class TemplateManifestError extends Error {
  constructor() {
    super("template manifest cannot be adapted");
    this.name = "TemplateManifestError";
  }
}

/**
 * The files of a new app from a template, with the manifest adapted to the
 * new app. Throws {@link TemplateManifestError} when the manifest cannot be
 * edited safely (never silently creates an app under the template's slug).
 */
export function adaptTemplate(
  files: ReadonlyMap<string, string>,
  meta: { readonly slug: string; readonly name: string; readonly team: string; readonly description: string },
): { path: string; content_base64: string }[] {
  const manifest = files.get("papaia-studio.yaml");
  if (manifest === undefined) throw new TemplateManifestError();
  const adapted = setMetadata(manifest, {
    slug: meta.slug,
    name: meta.name,
    team: meta.team,
    // The purpose the author typed replaces the template's example purpose:
    // the data sheet and the review show it. Same as for block apps.
    ...(meta.description === "" ? {} : { description: meta.description, purpose: meta.description.slice(0, 500) }),
  });
  if (adapted === undefined) throw new TemplateManifestError();
  return [...files.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([path, content]) => ({ path, content_base64: utf8Base64(path === "papaia-studio.yaml" ? adapted : content) }));
}
