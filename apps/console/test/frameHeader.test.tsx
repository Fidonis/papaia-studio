/**
 * The frame owns the page header (UXB-P11): inside the gateway's kit frame no
 * console page renders its own `h1`; every route change hands the title to
 * the kit's `pkShell.update` (the real `shell.js` of the vendored wheel), the
 * breadcrumb goes above the frame's heading and the page's primary action into
 * the frame's `.pk-actions`.
 */
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { runInThisContext } from "node:vm";

import { QueryClient } from "@tanstack/react-query";
import { act, render, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { Providers } from "../src/App";
import { ROLES, type Session } from "../src/api/types";
import { routes } from "../src/routes";
import { copyKitAssets } from "../scripts/kit-assets.mjs";
import { APP, KILLS, page } from "./fixtures";
import { axe, CONFIG, fakeFetch, present, SESSION, sessionWith } from "./utils";

function repositoryRoot(): string {
  for (let dir = process.cwd(); ; dir = dirname(dir)) {
    if (existsSync(join(dir, "kit.lock")) && existsSync(join(dir, "apps/console/package.json"))) return dir;
    if (dirname(dir) === dir) throw new Error(`repository root not found above ${process.cwd()}`);
  }
}

/** The page header region as the gateway renders it into the first byte (kit shell markup). */
const FRAME = [
  '<a class="pk-skip-link" href="#pk-main">Skip to content</a>',
  '<div class="pk-shell">',
  '<nav data-pk-zone="nav" aria-label="Main"><ul><li><a href="/">Overview</a></li></ul></nav>',
  '<div class="pk-content">',
  '<header class="pk-page-header" data-pk-zone="page-header"><div class="pk-page-header-inner">',
  '<div class="pk-page-heading"><nav class="pk-breadcrumb" aria-label="Breadcrumb"><ol><li><a href="/x">Served</a></li></ol></nav><h1>Catalog</h1></div>',
  '<div class="pk-actions"></div>',
  "</div></header>",
  '<main id="pk-main" tabindex="-1"></main>',
  '<div id="pk-toasts"><div role="status"></div></div>',
  "</div></div>",
].join("");

const ROUTES: Record<string, unknown> = {
  "GET /api/v1/apps": page([APP]),
  "GET /api/v1/killswitches": page(KILLS),
  "GET /api/v1/me": { sub: "u-erika", tenant: "default", roles: [], groups: ["Purchasing"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } },
};

let kitDir = "";
let shellJs = "";

beforeAll(() => {
  kitDir = mkdtempSync(join(tmpdir(), "frame-header-"));
  const { version } = copyKitAssets({ repo: repositoryRoot(), out: kitDir });
  shellJs = readFileSync(join(kitDir, version, "js", "shell.js"), "utf8");
});

afterAll(() => {
  rmSync(kitDir, { recursive: true, force: true });
});

beforeEach(() => {
  document.title = "Catalog – Studio – Musterfirma";
  document.body.innerHTML = FRAME;
  // The kit's own script, as the frame loads it before the console's entry.
  runInThisContext(shellJs, { filename: "shell.js" });
});

function renderInFrame(path: string, session: Session = SESSION): ReturnType<typeof createMemoryRouter> {
  const { fetch } = fakeFetch({ "GET /gw/v1/session": session, ...ROUTES });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const main = document.getElementById("pk-main");
  if (main === null) throw new Error("frame without main");
  render(
    <Providers config={CONFIG} queryClient={queryClient} fetch={fetch}>
      <RouterProvider router={router} />
    </Providers>,
    { container: main },
  );
  return router;
}

const heading = (): string => document.querySelector(".pk-page-header h1")?.textContent ?? "";
const crumbs = (): string[] => Array.from(document.querySelectorAll(".pk-page-header .pk-breadcrumb a")).map((a) => `${a.textContent} ${a.getAttribute("href") ?? ""}`);

describe("page header in the kit frame", () => {
  it("updates heading and title through pkShell.update on every client navigation", async () => {
    const update = vi.spyOn(present(window.pkShell, "pkShell"), "update");
    const router = renderInFrame("/apps");
    await waitFor(() => {
      expect(heading()).toBe("My apps");
    });
    expect(document.title).toBe("My apps – Studio – Musterfirma");
    expect(update).toHaveBeenCalledWith({ title: "My apps", focus: false });

    await act(async () => {
      await router.navigate("/apps/new");
    });
    await waitFor(() => {
      expect(heading()).toBe("New app");
    });
    expect(document.title).toBe("New app – Studio – Musterfirma");
    // The breadcrumb of the first byte is replaced by the page's, with client-side links.
    expect(crumbs()).toEqual(["My apps /apps"]);
    // Focus lands on the frame's heading (WCAG 2.4.3).
    await waitFor(() => {
      expect(document.activeElement).toBe(document.querySelector(".pk-page-header h1"));
    });
  });

  it("renders exactly one h1 per page and no axe violations", async () => {
    renderInFrame("/apps");
    await waitFor(() => {
      expect(heading()).toBe("My apps");
    });
    expect(document.querySelectorAll("h1")).toHaveLength(1);
    expect(document.querySelector("#pk-main h1")).toBeNull();
    expect(await axe(document.body)).toHaveNoViolations();
  });

  it("puts the page's primary action into .pk-actions", async () => {
    renderInFrame("/apps");
    const actions = document.querySelector(".pk-page-header .pk-actions");
    await waitFor(() => {
      expect(actions?.querySelector("a")?.getAttribute("href")).toBe("/build/new");
    });
    expect(actions?.textContent).toContain("Build an app");
    expect(document.querySelector("#pk-main .page-header__actions")).toBeNull();
  });

  it("shows the route table's breadcrumb for a page that brings none", async () => {
    renderInFrame("/admin/emergency-stop", sessionWith(Object.values(ROLES), 4));
    await waitFor(() => {
      expect(heading()).toBe("Emergency stop");
    });
    expect(crumbs()).toEqual(["Administration /admin"]);
  });

  it("gives an unknown route the not-found state in the frame's heading", async () => {
    renderInFrame("/does-not-exist");
    await waitFor(() => {
      expect(heading()).toBe("Not found or not permitted");
    });
    expect(document.querySelectorAll("h1")).toHaveLength(1);
    expect(crumbs()).toEqual([]);
  });
});
