/**
 * The kit frame the gateway renders around the console (ADR-0084).
 *
 * Every console document comes from the gateway: brand, module switcher,
 * navigation, footer and page header are the kit's, and the console is the
 * content of `main#pk-main`. Language and appearance are already in the first
 * byte (`<html lang data-theme>`); the console takes them from there instead
 * of its own storage, so it never contradicts the frame.
 */

/** The element the console mounts into: the kit's main region. */
export const MOUNT_ID = "pk-main";

/**
 * The meta element in which the gateway names the profile: `papaia` (part of
 * the platform, with a catalog) or `standalone`.
 */
export const PROFILE_META = "papaia-studio-profile";

/**
 * The meta element with the module a person came from (`features/runner/wayBack.tsx`
 * reads it when an app or task opens).
 */
export const WAY_BACK_META = "papaia-way-back";

/** The meta element that is there while the platform has a manager with a user page. */
export const PEOPLE_META = "papaia-studio-people";

export type Profile = "papaia" | "standalone";

/** Name, addition and logo the frame shows (the catalog's brand or the installation's name). */
export interface FrameBrand {
  readonly name: string;
  /** Empty: no addition. */
  readonly suffix: string;
  /** Only the frame's own logo route; anything else counts as no logo. */
  readonly logoUrl: string | null;
}

const LOGO_PATH = /^\/_kit\/brand\/logo(?:\?v=[0-9a-f]{1,128})?$/u;

/** Whether the document is the gateway's kit frame (not the Vite dev entry). */
export function inFrame(doc: Document = document): boolean {
  return doc.querySelector(".pk-shell") !== null;
}

/** `de` or `en` of the frame's `<html lang>`, when the document is the frame. */
export function frameLanguage(doc: Document = document): "de" | "en" | undefined {
  if (!inFrame(doc)) return undefined;
  const lang = doc.documentElement.lang;
  return lang === "de" || lang === "en" ? lang : undefined;
}

/** The frame's appearance: `light`, `dark`, or `system` without `data-theme`. */
export function frameTheme(doc: Document = document): "light" | "dark" | "system" | undefined {
  if (!inFrame(doc)) return undefined;
  const theme = doc.documentElement.getAttribute("data-theme");
  return theme === "light" || theme === "dark" ? theme : "system";
}

/**
 * The profile the gateway named; `standalone` for a frame without the meta.
 * Part of the platform, name, logo, language and appearance are the
 * platform's and the console's tenant branding is off (PLT-28, STU-30-A3).
 */
export function frameProfile(doc: Document = document): Profile | undefined {
  if (!inFrame(doc)) return undefined;
  const value = doc.querySelector(`meta[name="${PROFILE_META}"]`)?.getAttribute("content");
  return value === "papaia" ? "papaia" : "standalone";
}

/** Whether the console runs as part of the platform. */
export function inPlatform(doc: Document = document): boolean {
  return frameProfile(doc) === "papaia";
}

/** Whether a manager keeps the people of this installation; the platform can run without one. */
export function hasPeoplePage(doc: Document = document): boolean {
  return inPlatform(doc) && doc.querySelector(`meta[name="${PEOPLE_META}"]`) !== null;
}

/** The brand of the frame's sidebar, when the document is the frame. */
export function frameBrand(doc: Document = document): FrameBrand | undefined {
  if (!inFrame(doc)) return undefined;
  const name = doc.querySelector(".pk-brand-name")?.textContent.trim() ?? "";
  if (name === "") return undefined;
  const suffix = doc.querySelector(".pk-brand-suffix")?.textContent.trim() ?? "";
  const logo = doc.querySelector(".pk-brand-logo")?.getAttribute("src") ?? "";
  return { name, suffix, logoUrl: LOGO_PATH.test(logo) ? logo : null };
}

/**
 * The mount point, prepared for React: the stylesheets, the CSP nonce, the
 * profile and the way back the gateway put into `main` move into `head` first,
 * because React replaces the children of the element it renders into.
 */
export function mountPoint(doc: Document = document): HTMLElement {
  const main = doc.getElementById(MOUNT_ID);
  if (main === null) throw new Error(`missing #${MOUNT_ID}`);
  const kept = ['link[rel="stylesheet"]', ...["papaia-csp-nonce", PROFILE_META, PEOPLE_META, WAY_BACK_META].map((name) => `meta[name="${name}"]`)];
  for (const node of Array.from(main.querySelectorAll(kept.join(", ")))) {
    doc.head.append(node);
  }
  return main;
}
