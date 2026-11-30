/**
 * The files of a new block app (ADR-0058 §2): the files of the repository
 * template `templates/block-app` (`index.html`, `app.js`, `app.css`, the
 * vendored block runtime and SDK, the vetted Preact, htm and Chart.js), the
 * chosen screens as `app.screens.json` plus the generated `app.screens.js`
 * that the page imports, and the manifest with the new app's metadata and
 * the permissions and store derived from the screens.
 *
 * The draft is created with these files in one `POST /apps`. The template's
 * own screens, README and mock fixtures belong to its defect-report example
 * and are not copied. The vendored files are generated into the template
 * before the console is built (`npm run vendor -w @papaia-studio/templates`,
 * run by the console's `prebuild`); a console built without them refuses to
 * create block apps instead of creating an app that cannot start.
 */
import { SCREENS_MODULE, screensModule } from "@papaia-studio/blocks";

import { MANIFEST_PATH } from "../manifest/model";
import { editManifest } from "../manifest/yamlDoc";
import { setMetadata } from "../manifestEdit";
import { TemplateManifestError, utf8Base64 } from "../templates";
import { syncManifest } from "./manifestSync";
import { SCREENS_PATH, type Screens, serialiseScreens } from "./model";

export const BLOCK_TEMPLATE = "block-app";

/** Files a runnable block app needs from the template (besides the manifest). */
export const REQUIRED_TEMPLATE_FILES = [
  "index.html",
  "app.js",
  "vendor/papaia-studio-blocks/blocks.js",
  "vendor/papaia-studio-blocks/blocks.css",
  "vendor/papaia-studio-sdk/index.js",
  "vendor/preact@10.24.3/preact.module.js",
  "vendor/htm@3.1.1/htm.module.js",
  "vendor/chart.js@4.4.4/chart.umd.js",
] as const;

/** Template files that describe the template's own example, not a new app. */
function exampleOnly(path: string): boolean {
  return path === "README.md" || path.startsWith("fixtures/") || path === SCREENS_PATH || path === SCREENS_MODULE;
}

export interface AppMeta {
  readonly slug: string;
  readonly name: string;
  readonly team: string;
  readonly description: string;
}

/** The template is missing files (the console was built without vendoring the templates). */
export class BlockTemplateIncompleteError extends Error {
  readonly missing: readonly string[];

  constructor(missing: readonly string[]) {
    super(`block-app template is incomplete: ${missing.join(", ")}`);
    this.name = "BlockTemplateIncompleteError";
    this.missing = missing;
  }
}

/** Files of `templates/block-app` that a new app takes over, keyed by their path inside the app. */
export function templateFiles(bundle: Readonly<Record<string, string>>): Map<string, string> {
  const marker = `/templates/${BLOCK_TEMPLATE}/`;
  const files = new Map<string, string>();
  for (const [key, content] of Object.entries(bundle)) {
    const at = key.indexOf(marker);
    if (at < 0) continue;
    const path = key.slice(at + marker.length);
    if (!exampleOnly(path)) files.set(path, content);
  }
  const missing = [...REQUIRED_TEMPLATE_FILES, MANIFEST_PATH].filter((path) => !files.has(path));
  if (missing.length > 0) throw new BlockTemplateIncompleteError(missing);
  return files;
}

/** Files of `templates/block-app` (bundled into a lazy chunk of the console). */
export async function loadBlockTemplate(): Promise<Map<string, string>> {
  return templateFiles((await import("../templateBundles/block-app")).default);
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/gu, (c) => `&#${String(c.charCodeAt(0))};`);
}

/** The template's boot page with the new app's name as title and the author's language. */
export function adaptIndex(html: string, name: string, locale: "de" | "en"): string {
  return html.replace(/<html lang="[^"]*">/u, `<html lang="${locale}">`).replace(/<title>[^<]*<\/title>/u, `<title>${escapeHtml(name)}</title>`);
}

/** Comment at the top of a new block app's manifest (replaces the template's own). */
export const MANIFEST_HEADER = [
  "# Block app (ADR-0058): the screens are described in app.screens.json and",
  "# rendered by the vetted block runtime. spec.permissions and spec.store are",
  "# derived from the screens; the builder writes them, do not edit them by hand.",
].join("\n");

/**
 * The template's manifest for a new app: its leading comment and example
 * metadata (description, purpose, labels of the defect report) replaced, the
 * new app's metadata set and the data parts derived from `screens`.
 * `undefined` when the manifest cannot be edited safely.
 */
export function adaptManifest(base: string | undefined, screens: Screens, meta: AppMeta): string | undefined {
  if (base === undefined) return undefined;
  const body = base.replace(/^(?:#[^\n]*\n|[ \t]*\n)*/u, "");
  const cleaned = editManifest(`${MANIFEST_HEADER}\n${body}`, (editor) => {
    editor.delete(["metadata", "description"]);
    editor.delete(["metadata", "purpose"]);
    editor.set(["metadata", "labels"], ["blocks"]);
  });
  if (cleaned === undefined) return undefined;
  const withMeta = setMetadata(cleaned.text, {
    slug: meta.slug,
    name: meta.name,
    team: meta.team,
    ...(meta.description === "" ? {} : { description: meta.description, purpose: meta.description.slice(0, 500) }),
  });
  return withMeta === undefined ? undefined : syncManifest(withMeta, screens);
}

/**
 * The files for `POST /apps`: template files, the given screens (JSON and
 * module) and the adapted manifest. Throws {@link TemplateManifestError} when
 * the manifest cannot be adapted (never creates an app under the template's
 * slug).
 */
export function blockAppFiles(template: ReadonlyMap<string, string>, screens: Screens, meta: AppMeta, locale: "de" | "en"): { path: string; content_base64: string }[] {
  const files = new Map(template);
  const index = files.get("index.html");
  if (index !== undefined) files.set("index.html", adaptIndex(index, meta.name, locale));
  const manifest = adaptManifest(files.get(MANIFEST_PATH), screens, meta);
  if (manifest === undefined) throw new TemplateManifestError();
  files.set(MANIFEST_PATH, manifest);
  files.set(SCREENS_PATH, serialiseScreens(screens));
  files.set(SCREENS_MODULE, screensModule(screens));
  return [...files.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([path, content]) => ({ path, content_base64: utf8Base64(content) }));
}
