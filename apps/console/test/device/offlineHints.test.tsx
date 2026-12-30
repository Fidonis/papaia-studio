/**
 * Offline hints for app users (ADR-0063): the catalog marks every app as
 * needing a connection while offline, the status names the missing
 * connection also without a queue, and the service worker falls back to a
 * static offline page for navigations.
 */
import { readFileSync } from "node:fs";

import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AppCard } from "../../src/features/catalog/AppCard";
import { OfflineStatus } from "../../src/features/offline/OfflineStatus";
import { CATALOG_APP } from "../fixtures";
import { axe, renderWithProviders } from "../utils";

const read = (path: string): string => readFileSync(new URL(path, import.meta.url), "utf8");

describe("offline hints", () => {
  let online = true;
  beforeEach(() => {
    vi.spyOn(window.navigator, "onLine", "get").mockImplementation(() => online);
  });
  afterEach(() => {
    online = true;
  });

  it("marks catalog cards as needing a connection only while offline", async () => {
    online = false;
    const { container, unmount } = renderWithProviders(<AppCard app={CATALOG_APP} onDetails={() => undefined} />);
    const card = await screen.findByRole("article", { name: "Purchase requests" });
    expect(within(card).getByText("Needs a connection")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    unmount();

    online = true;
    renderWithProviders(<AppCard app={CATALOG_APP} onDetails={() => undefined} />);
    const again = await screen.findByRole("article", { name: "Purchase requests" });
    expect(within(again).queryByText("Needs a connection")).toBeNull();
  });

  it("names a missing connection even without an offline queue", async () => {
    online = false;
    renderWithProviders(<OfflineStatus />);
    expect(await screen.findByText("No connection")).toBeInTheDocument();
    expect(screen.getByText("No connection").closest("[role=status]")).not.toBeNull();
  });
});

describe("service worker and app icons", () => {
  const sw = read("../../public/sw.js");
  const manifest = JSON.parse(read("../../public/manifest.webmanifest")) as { icons: { src: string; sizes: string; purpose?: string }[] };

  it("precaches the offline page, never caches documents and answers navigations offline with it", () => {
    expect(sw).toContain('const OFFLINE = "/offline.html"');
    expect(sw).toMatch(/cache\.addAll\(\[OFFLINE/u);
    expect(sw).toMatch(/async function navigate\(request\)[\s\S]*cache\.match\(OFFLINE\)/u);
    // Documents come from the gateway in the kit frame and are never cached (ADR-0084).
    const navigate = sw.slice(sw.indexOf("async function navigate"), sw.indexOf("async function cacheFirst"));
    expect(navigate).not.toMatch(/cache\.put|networkFirst/u);
    expect(sw).not.toContain("/index.html");
    // still never caches API or gateway answers
    expect(sw).toContain('url.pathname.startsWith("/gw/") || url.pathname.startsWith("/api/")');
  });

  it("offers PNG, maskable and apple-touch icons", () => {
    const purposes = manifest.icons.map((i) => `${i.sizes}:${i.purpose ?? "any"}`);
    expect(purposes).toEqual(expect.arrayContaining(["192x192:any", "512x512:any", "512x512:maskable"]));
    for (const icon of manifest.icons) {
      expect(() => read(`../../public${icon.src}`)).not.toThrow();
    }
    expect(read("../../index.html")).toContain('rel="apple-touch-icon" href="/apple-touch-icon.png"');
  });

  it("tries the same address again, so an app from the home screen stays in its own scope", () => {
    const page = read("../../public/offline.html");
    const links = [...page.matchAll(/<a [^>]*href="([^"]*)"/gu)].map((match) => match[1]);
    expect(links).toEqual(["", ""]);
  });

  it("keeps its offline page when signing out empties the caches", () => {
    const sw = read("../../public/sw.js");
    expect(sw).toMatch(/addEventListener\("message"[\s\S]*"papaia-studio:precache"[\s\S]*precache\(\)/u);
  });

  it("keeps the offline page free of scripts and readable in both languages", () => {
    const page = read("../../public/offline.html");
    expect(page).not.toMatch(/<script/u);
    expect(page).toContain("Keine Verbindung");
    expect(page).toContain('lang="en"');
  });

  it("draws the offline page with the kit's state pattern and caches the kit stylesheet for it", () => {
    const page = read("../../public/offline.html");
    const sw = read("../../public/sw.js");
    const kitCss = /href="(\/_kit\/[0-9.]+\/css\/papaia-kit\.css)"/u.exec(page)?.[1];
    expect(kitCss).toBeDefined();
    expect(sw).toContain(`const KIT_CSS = "${kitCss ?? ""}";`);
    expect(sw).toMatch(/cache\.addAll\(\[OFFLINE, "\/offline\.css", KIT_CSS/u);
    expect(page).toMatch(/<body class="pk-body">/u);
    expect(page).toMatch(/<main id="pk-main"[^>]*>\s*<div class="pk-state-page">/u);
  });
});
