/**
 * The appearance switch of the console's frame names the appearance it turns
 * on (kit shell contract 7): "Dunkler Modus"/"Dark mode" while light shows, "Heller
 * Modus"/"Light mode" while dark shows, also when the person follows the
 * system setting. The switch is the kit frame's footer form, rendered by the
 * gateway and kept current by the kit's `js/shell.js` from the vendored wheel;
 * the console draws no switch of its own and keeps no label for one.
 */
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { Script } from "node:vm";

import { afterAll, afterEach, describe, expect, it } from "vitest";

import { copyKitAssets } from "../scripts/kit-assets.mjs";
import { CATALOGS, LOCALES } from "../src/i18n";

/** The repository root, found from the working directory (vitest runs from the console or the root). */
function repositoryRoot(): string {
  for (let dir = process.cwd(); ; dir = dirname(dir)) {
    if (existsSync(join(dir, "kit.lock")) && existsSync(join(dir, "apps/console/package.json"))) return dir;
    if (dirname(dir) === dir) throw new Error(`repository root not found above ${process.cwd()}`);
  }
}

const out = mkdtempSync(join(tmpdir(), "kit-shell-"));
const { version } = copyKitAssets({ repo: repositoryRoot(), out });
const SHELL_JS = new Script(readFileSync(join(out, version, "js", "shell.js"), "utf-8"), { filename: "shell.js" });

afterAll(() => {
  rmSync(out, { recursive: true, force: true });
});

const LABELS = {
  de: { dark: "Dunkler Modus", light: "Heller Modus" },
  en: { dark: "Dark mode", light: "Light mode" },
} as const;

type Locale = keyof typeof LABELS;

/** A stub of `prefers-color-scheme: dark` whose value a test can change. */
function systemScheme(dark: boolean): { set: (value: boolean) => void } {
  const listeners: (() => void)[] = [];
  let matches = dark;
  const query = {
    get matches() {
      return matches;
    },
    media: "(prefers-color-scheme: dark)",
    addEventListener: (_: string, listener: () => void) => listeners.push(listener),
    removeEventListener: () => undefined,
  };
  window.matchMedia = ((media: string) =>
    media === query.media ? query : { matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined }) as unknown as typeof window.matchMedia;
  return {
    set(value: boolean) {
      matches = value;
      for (const listener of listeners) listener();
    },
  };
}

/**
 * The footer switch as the gateway renders it (kit `pk/shell.html`): the server
 * knows only a stored choice and renders "system" like light.
 */
function renderFrame(locale: Locale, stored: "light" | "dark" | "system"): HTMLButtonElement {
  const root = document.documentElement;
  root.lang = locale;
  if (stored === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", stored);
  const offer = stored === "dark" ? "light" : "dark";
  const labels = LABELS[locale];
  document.body.innerHTML = [
    '<div class="pk-shell"><footer class="pk-footer">',
    '<form method="post" action="/_kit/appearance">',
    `<button type="submit" name="appearance" value="${offer}" data-pk-label-dark="${labels.dark}" data-pk-label-light="${labels.light}">`,
    `<svg aria-hidden="true"><use href="/_kit/${version}/icons/sprite.svg#pk-icon-${offer === "light" ? "sun" : "moon"}"></use></svg>`,
    `<span class="pk-label">${labels[offer]}</span>`,
    "</button></form></footer>",
    '<main id="pk-main" tabindex="-1"></main></div>',
  ].join("");
  // The kit's shell script runs as the frame loads it (document already parsed).
  SHELL_JS.runInThisContext();
  const button = document.querySelector<HTMLButtonElement>('button[name="appearance"]');
  if (button === null) throw new Error("no appearance switch");
  return button;
}

function label(button: HTMLButtonElement): string {
  return button.querySelector(".pk-label")?.textContent ?? "";
}

const originalMatchMedia = Object.getOwnPropertyDescriptor(window, "matchMedia");

afterEach(() => {
  if (originalMatchMedia === undefined) Reflect.deleteProperty(window, "matchMedia");
  else Object.defineProperty(window, "matchMedia", originalMatchMedia);
  document.documentElement.removeAttribute("data-theme");
  document.body.innerHTML = "";
});

describe.each(["de", "en"] as const)("appearance switch (%s)", (locale) => {
  const labels = LABELS[locale];

  it("offers the dark mode while the light theme shows", () => {
    systemScheme(true);
    const button = renderFrame(locale, "light");
    expect(label(button)).toBe(labels.dark);
    expect(button.value).toBe("dark");
  });

  it("offers the light mode while the dark theme shows", () => {
    systemScheme(false);
    const button = renderFrame(locale, "dark");
    expect(label(button)).toBe(labels.light);
    expect(button.value).toBe("light");
    expect(button.querySelector("use")?.getAttribute("href")).toMatch(/#pk-icon-sun$/u);
  });

  it("follows the system setting without a stored choice", () => {
    const scheme = systemScheme(true);
    const button = renderFrame(locale, "system");
    expect(label(button)).toBe(labels.light);
    expect(button.value).toBe("light");
    scheme.set(false);
    expect(label(button)).toBe(labels.dark);
    expect(button.value).toBe("dark");
    expect(button.querySelector("use")?.getAttribute("href")).toMatch(/#pk-icon-moon$/u);
  });

  it("offers the dark mode under a light system setting", () => {
    systemScheme(false);
    const button = renderFrame(locale, "system");
    expect(label(button)).toBe(labels.dark);
  });
});

interface Tree { readonly [key: string]: string | Tree }

function texts(tree: Tree): string[] {
  return Object.values(tree).flatMap((value) => (typeof value === "string" ? [value] : texts(value)));
}

describe("console catalogs", () => {
  it("keep no label of an own appearance switch (the frame's switch is the only one)", () => {
    const switchLabel = /dunkelmodus|hellmodus|dunkler modus|heller modus|\b(light|dark) mode\b/iu;
    for (const locale of LOCALES) {
      expect(texts(CATALOGS[locale] as unknown as Tree).filter((text) => switchLabel.test(text))).toEqual([]);
    }
  });
});
