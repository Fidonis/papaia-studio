/**
 * Language, appearance and brand come from the kit frame only (PLT-28, STU-30-A3/A5, RE-08).
 *
 * The gateway puts language and appearance into the first byte and names the
 * profile; the console keeps neither in browser storage, has no switch of its
 * own, ignores the identity provider's locale claim and, as part of the
 * platform, shows the frame's name and logo instead of its tenant branding.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { I18nProvider, useI18n } from "../src/i18n";
import { frameBrand, frameProfile, mountPoint, PROFILE_META } from "../src/lib/frame";
import { ThemeProvider, useTheme } from "../src/lib/theme";
import { inKitFrame, renderApp, SESSION, sessionWith } from "./utils";

const ADMIN_ROUTES = {
  "GET /api/v1/me": { sub: "u-admin", tenant: "default", roles: ["platform_admin"], groups: [], qualification: { level: "Q4", maintenance_level: "Q4", state: "valid" } },
  "GET /api/v1/admin/settings": { active_preset: "strict", active_preset_version: 2, builtin_presets: ["strict"], settings: { display_name: "Acme" }, version: 4 },
  "GET /api/v1/config/clearances": [],
};

const HERE = dirname(fileURLToPath(import.meta.url));
const CONSOLE = join(HERE, "..");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

const SOURCES = [...files(join(CONSOLE, "src")), ...files(join(CONSOLE, "public")), join(CONSOLE, "index.html")].filter((p) => /\.(?:ts|tsx|js|html)$/u.test(p));

/** Where `scripts/kit-assets.mjs` puts the kit's files. */
const KIT_COPY = join(CONSOLE, "public", "_kit");

let leave: (() => void) | undefined;

afterEach(() => {
  leave?.();
  leave = undefined;
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe("no browser storage for theme or language (source)", () => {
  it("reads and writes browser storage only through lib/storage.ts", () => {
    const access = /\b(?:local|session)Storage\s*(?:\.|\[)/u;
    // The kit's scripts are copied unchanged; the console loads none that stores anything.
    const users = SOURCES.filter((p) => !p.startsWith(KIT_COPY) && access.test(readFileSync(p, "utf8"))).map((p) => relative(CONSOLE, p));
    expect(users).toEqual([join("src", "lib", "storage.ts")]);
  });

  it("keeps no key for theme, appearance or language", () => {
    const keys = /(?:readPreference|writePreference)\(\s*["'`]([^"'`]+)["'`]/gu;
    for (const path of SOURCES) {
      const text = readFileSync(path, "utf8");
      expect(text, relative(CONSOLE, path)).not.toMatch(/papaia-theme|papaia-studio\.(?:theme|locale)/u);
      for (const match of text.matchAll(keys)) {
        expect(match[1], relative(CONSOLE, path)).not.toMatch(/theme|appearance|locale|lang/iu);
      }
    }
  });

  it("ships no script of its own that sets the theme before the first paint", () => {
    expect(SOURCES.some((p) => p.endsWith("theme-init.js"))).toBe(false);
    expect(readFileSync(join(CONSOLE, "index.html"), "utf8")).not.toContain("theme-init");
  });
});

describe("appearance", () => {
  function Probe(): React.ReactNode {
    const theme = useTheme();
    return <p data-testid="probe">{`${theme.preference}/${theme.resolved}/${Object.keys(theme).sort().join(",")}`}</p>;
  }

  it("is the frame's, with no switch and nothing stored", () => {
    leave = inKitFrame({ lang: "de", theme: "dark" });
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    expect(screen.getByTestId("probe")).toHaveTextContent("dark/dark/preference,resolved");
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    const keys = Array.from({ length: window.localStorage.length }, (_, i) => window.localStorage.key(i) ?? "");
    expect(keys.filter((k) => /theme|appearance|locale|lang/iu.test(k))).toEqual([]);
  });

  it("follows the system when the frame names none", () => {
    window.localStorage.setItem("papaia-theme", "fidonis-dark");
    leave = inKitFrame({ lang: "de", theme: null });
    render(
      <ThemeProvider>
        <Probe />
      </ThemeProvider>,
    );
    expect(screen.getByTestId("probe")).toHaveTextContent(/^system\//u);
    expect(document.documentElement).not.toHaveAttribute("data-theme");
  });
});

describe("language", () => {
  function Probe(): React.ReactNode {
    const i18n = useI18n();
    return <p data-testid="probe">{`${i18n.locale}/${"setLocale" in i18n ? "switch" : "none"}`}</p>;
  }

  it("is the frame's; a value in browser storage is ignored and there is no switch", () => {
    window.localStorage.setItem("papaia-studio.locale", "de");
    leave = inKitFrame({ lang: "en", theme: null });
    render(
      <I18nProvider defaultLocale="de">
        <Probe />
      </I18nProvider>,
    );
    expect(screen.getByTestId("probe")).toHaveTextContent("en/none");
    expect(document.documentElement.lang).toBe("en");
  });

  it("does not follow the locale claim of the session", async () => {
    leave = inKitFrame({ lang: "en", theme: null });
    const { calls } = renderApp("/catalog", {
      session: { ...SESSION, user: { ...SESSION.user, locale: "de" } },
      routes: { "GET /api/v1/apps/catalog": { items: [], next_page_token: null } },
    });
    expect(await screen.findByRole("heading", { level: 1, name: "App catalog" })).toBeInTheDocument();
    await waitFor(() => { expect(calls.some((c) => c.url === "/gw/v1/session")).toBe(true); });
    expect(document.documentElement.lang).toBe("en");
  });
});

describe("profile and brand of the frame", () => {
  it("are read from the frame's markup", () => {
    leave = inKitFrame({ lang: "de", theme: null, profile: "papaia", brand: { name: "Musterfirma", suffix: "Werk Nord", logo: "/_kit/brand/logo?v=abc" } });
    expect(frameProfile()).toBe("papaia");
    expect(frameBrand()).toEqual({ name: "Musterfirma", suffix: "Werk Nord", logoUrl: "/_kit/brand/logo?v=abc" });
  });

  it("are absent outside the frame and standalone without a profile", () => {
    expect(frameProfile()).toBeUndefined();
    expect(frameBrand()).toBeUndefined();
    leave = inKitFrame({ lang: "de", theme: null });
    expect(frameProfile()).toBe("standalone");
  });

  it("take no logo from another origin", () => {
    leave = inKitFrame({ lang: "de", theme: null, profile: "papaia", brand: { name: "X", suffix: null, logo: "https://evil.example/logo.png" } });
    expect(frameBrand()?.logoUrl).toBeNull();
  });

  it("keeps the profile when React takes over the main region", () => {
    const doc = document.implementation.createHTMLDocument("Studio");
    doc.body.innerHTML = `<div class="pk-shell"><main id="pk-main"><meta name="${PROFILE_META}" content="papaia"></main></div>`;
    mountPoint(doc);
    expect(doc.head.querySelector(`meta[name="${PROFILE_META}"]`)).not.toBeNull();
    expect(frameProfile(doc)).toBe("papaia");
  });
});

describe("tenant branding in the platform", () => {
  it("is off: no branding read, no accent, no branding tab, the frame's name in the title", async () => {
    leave = inKitFrame({ lang: "en", theme: null, profile: "papaia", brand: { name: "Musterfirma", suffix: null, logo: null } });
    const { calls } = renderApp("/admin/settings?tab=branding", {
      session: sessionWith(["platform_admin"], 4),
      routes: {
        ...ADMIN_ROUTES,
        "GET /api/v1/branding": { name: "Tenant", tagline: "", accent: "custom", accent_color: "#2f9e6e", accent_text: "#07070a", logo_url: null },
      },
    });
    expect(await screen.findByRole("heading", { level: 1, name: /Settings/u })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Appearance" })).toBeNull();
    await waitFor(() => { expect(document.title).toContain("Musterfirma"); });
    expect(calls.some((c) => c.url.includes("/branding"))).toBe(false);
    expect(document.documentElement).not.toHaveAttribute("data-accent");
  });

  it("stays standalone: the branding tab is offered", async () => {
    leave = inKitFrame({ lang: "en", theme: null, profile: "standalone" });
    renderApp("/admin/settings?tab=branding", {
      session: sessionWith(["platform_admin"], 4),
      routes: {
        ...ADMIN_ROUTES,
        "GET /api/v1/branding": { name: "Tenant", tagline: "", accent: "gold", accent_color: "", accent_text: "", logo_url: null },
      },
    });
    expect(await screen.findByRole("tab", { name: "Appearance" })).toBeInTheDocument();
  });
});
