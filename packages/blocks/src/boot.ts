/** Start-up of a published block app, and the screens module the page imports. */
import type { StudioClient } from "@papaia-studio/sdk";

import { renderApp, type AppHandle, type RenderOptions } from "./render/app.js";
import { detectLocale } from "./render/i18n.js";
import type { ScreensV1 } from "./types.js";

export interface BootOptions {
  /** Element to render into; default `#app`, else `document.body`. */
  root?: HTMLElement;
  client: StudioClient;
  /** Contents of `app.screens.json` (validated here). */
  screens: unknown;
  modules?: RenderOptions["modules"];
}

/** Name of the generated module next to `app.screens.json`. */
export const SCREENS_MODULE = "app.screens.js";

/** The language an app declares in `<html lang>`, if it is one the runtime speaks. */
export function appLocale(lang: string): "de" | "en" | undefined {
  const tag = lang.trim().toLowerCase();
  if (tag.startsWith("de")) return "de";
  if (tag.startsWith("en")) return "en";
  return undefined;
}

/**
 * Source of `app.screens.js`: the screens file as an ES module.
 *
 * An app frame has `connect-src 'none'`, so a page cannot read
 * `app.screens.json` with `fetch` or as a JSON module. The builder and the
 * template tooling therefore write this module next to the JSON file; the JSON
 * stays the file people and tools edit.
 */
export function screensModule(screens: unknown): string {
  return `// Generated from app.screens.json. Do not edit; change app.screens.json instead.\nexport default ${JSON.stringify(screens, null, 2)};\n`;
}

const ENTRY_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/u;

/** Screen and entry of an address inside the app (`/orders/<id>`); parts that are none are left out. */
export function innerAddress(path: string): { readonly screenId?: string; readonly entryId?: string } {
  const [screenId = "", entryId = ""] = path.replace(/^#?\/?/u, "").replace(/[?#].*$/u, "").split("/");
  if (!/^[a-z0-9][a-z0-9_-]{0,40}$/u.test(screenId)) return {};
  return { screenId, ...(ENTRY_ID.test(entryId) ? { entryId } : {}) };
}

/**
 * Boots a block app: language of the app (its `<html lang>`, which the builder
 * sets to the language the app was written in) or else of the signed-in person,
 * title in the frame bar, screen changes as deep links.
 */
export async function bootBlockApp(options: BootOptions): Promise<AppHandle> {
  const { client } = options;
  const root = options.root ?? document.getElementById("app") ?? document.body;
  let locale = appLocale(document.documentElement.lang) ?? detectLocale();
  if (appLocale(document.documentElement.lang) === undefined) {
    try {
      const me = await client.user.me();
      locale = me.locale.toLowerCase().startsWith("de") ? "de" : "en";
    } catch {
      // Outside the shell (or without user info) the browser language is used.
    }
  }
  document.documentElement.lang = locale;
  const screens = options.screens as ScreensV1;
  // A display app names its colours; the page belongs to the app, so they can be set here.
  const theme = screens.display?.theme ?? "auto";
  if (theme === "light" || theme === "dark") document.documentElement.dataset["theme"] = theme;
  const titleOf = (id: string | undefined): string | undefined => (Array.isArray(screens.screens) ? (screens.screens.find((s) => s.id === id) ?? screens.screens[0])?.title : undefined);
  const setTitle = (id: string | undefined): void => {
    const title = titleOf(id);
    if (typeof title === "string") {
      client.ui.setTitle(title).catch(() => undefined);
    }
  };
  // The shell opens a deep link with the inner address behind the "#".
  const start = innerAddress(window.location.hash);
  const handle = renderApp(root, screens, {
    client,
    locale,
    ...start,
    ...(options.modules === undefined ? {} : { modules: options.modules }),
    onScreenChange: (id) => {
      setTitle(id);
      client.ui.navigate(`/${id}`).catch(() => undefined);
    },
  });
  client.on("navigate", (data) => {
    const { screenId, entryId } = innerAddress(typeof data === "string" ? data : "");
    if (screenId !== undefined) {
      handle.update(screens, { screenId, entryId });
      setTitle(screenId);
    }
  });
  setTitle(start.screenId);
  return handle;
}
