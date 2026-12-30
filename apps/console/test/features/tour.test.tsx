/**
 * Guided tour: which steps a role sees, completion in browser storage, the
 * welcome on the first visit (it never opens by itself, S-28 Nr. 1; the
 * overview's part is in firstSteps.test.tsx), restart from the command palette,
 * step navigation across pages, keyboard handling, focus, placement and axe.
 */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { ROLES } from "../../src/api/types";
import { PLATFORM_ROLES } from "../../src/features/admin/permissions";
import {
  AUTOSTART_KEY,
  BRIEF_TOUR_MAX,
  resetArrival,
  isAutoStartDisabled,
  isTourCompleted,
  markTourCompleted,
  TOUR_STEPS,
  TOUR_VERSION,
  tourSteps,
} from "../../src/features/tour/steps";
import { findAnchor, placeCard } from "../../src/features/tour/TourOverlay";
import { visibleNavigation } from "../../src/layout/navigation";
import { axe, inKitFrame, present, renderApp, sessionWith } from "../utils";
import type { Session } from "../../src/api/types";

const ME = { sub: "u-erika", tenant: "default", roles: [], groups: [], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } };

const ROUTES: Record<string, unknown> = {
  "GET /api/v1/me": ME,
  "GET /api/v1/apps/catalog": { items: [], next_page_token: null },
  "GET /api/v1/apps/facets": { departments: [], data_sources: [], purposes: [], teams: [], tiers: [], data_classes: [] },
};

/** Step ids a session sees, through the real navigation model (no page filter, no profile). */
function idsFor(session: Session): string[] {
  const visibleItems = new Set(visibleNavigation(session.user.roles, session.user.qualification).flatMap((s) => s.items.map((i) => i.id)));
  return tourSteps({ visibleItems, roles: session.user.roles }).map((s) => s.id);
}

function enableAutoStart(): void {
  window.localStorage.removeItem(`papaia-studio.${AUTOSTART_KEY}`);
}

/** The open tour dialog. */
async function tour(): Promise<HTMLElement> {
  return waitFor(() => present(document.querySelector<HTMLElement>("dialog.tour[open]"), "tour dialog"));
}

/** The tour starts from the command palette (the user menu is the kit frame's now, ADR-0084). */
async function startFromPalette(label = "Start tour", palette = "Command palette"): Promise<void> {
  await userEvent.keyboard("{Control>}k{/Control}");
  await userEvent.type(await screen.findByRole("combobox", { name: palette }), label);
  await userEvent.click(screen.getByRole("option", { name: new RegExp(label, "u") }));
}

describe("steps per role", () => {
  const BRIEF = ["welcome", "catalog", "runApp", "done"];
  const BUILDER = ["builderStart", "builderWorkspace", "builderChecks", "builderAssistant", "builderSubmit"];

  it("shows a person who only uses apps the short tour of at most four steps", () => {
    expect(idsFor(sessionWith([], 0))).toEqual(BRIEF);
    expect(BRIEF.length).toBeLessThanOrEqual(BRIEF_TOUR_MAX);
  });

  it("adds my apps and the builder part from qualification level 1", () => {
    const ids = idsFor(sessionWith([], 1));
    expect(ids).toEqual(["welcome", "catalog", "runApp", "gateway", "myApps", "whyNot", "search", "help", ...BUILDER, "done"]);
  });

  it("starts reviewers with the review part", () => {
    const ids = idsFor(sessionWith([ROLES.reviewer], 0));
    expect(ids.slice(0, 4)).toEqual(["welcome", "inbox", "reviewQueue", "fourEyes"]);
    expect(ids).toContain("catalog");
    expect(ids).not.toContain("builderStart");
    expect(ids.at(-1)).toBe("done");
  });

  it("starts approvers with the reviewer part (F15)", () => {
    const ids = idsFor(sessionWith([PLATFORM_ROLES.dataOwner], 2));
    expect(ids.slice(0, 4)).toEqual(["welcome", "inbox", "reviewQueue", "fourEyes"]);
    expect(ids).toContain("builderStart");
    expect(ids.indexOf("builderStart")).toBeGreaterThan(ids.indexOf("fourEyes"));
    expect(ids.at(-1)).toBe("done");
    // Builders without an approver role keep the original order.
    expect(idsFor(sessionWith([], 1))[1]).toBe("catalog");
  });

  it("adds feed and digest for the works council", () => {
    const ids = idsFor(sessionWith([PLATFORM_ROLES.worksCouncil], 0));
    expect(ids).toEqual(expect.arrayContaining(["wcFeed", "wcDigest"]));
    expect(ids).not.toContain("adminOverview");
    expect(ids).not.toContain("killSwitch");
  });

  it("adds overview, size profile and kill switch for platform administrators", () => {
    const ids = idsFor(sessionWith([PLATFORM_ROLES.platformAdmin], 0));
    expect(ids.slice(-4)).toEqual(["adminOverview", "sizeProfile", "killSwitch", "done"]);
  });

  it("shows the kill switch step, and no other admin step, to the kill switch role", () => {
    const ids = idsFor(sessionWith([PLATFORM_ROLES.killswitch], 0));
    expect(ids).toContain("killSwitch");
    expect(ids).not.toContain("adminOverview");
    expect(ids).not.toContain("sizeProfile");
  });

  it("keeps admin steps from read-only compliance roles that see the same menu entries", () => {
    const ids = idsFor(sessionWith([PLATFORM_ROLES.worksCouncilReader, PLATFORM_ROLES.auditor], 0));
    expect(ids).not.toContain("adminOverview");
    expect(ids).not.toContain("killSwitch");
  });

  it("skips steps whose page is hidden by the size profile or missing in the build", () => {
    const visibleItems = new Set(["catalog", "why-not"]);
    expect(tourSteps({ visibleItems, roles: [PLATFORM_ROLES.platformAdmin] }).map((s) => s.id)).toEqual(BRIEF);
  });

  it("has text for every step and section in both languages", async () => {
    const { CATALOGS } = await import("../../src/i18n");
    for (const catalog of Object.values(CATALOGS)) {
      for (const step of TOUR_STEPS) {
        expect(catalog.tour.steps[step.id].title, step.id).not.toBe("");
        expect(catalog.tour.sections[step.section], step.section).not.toBe("");
      }
    }
  });
});

describe("completion in browser storage", () => {
  it("is remembered per user", () => {
    markTourCompleted("u-1");
    expect(isTourCompleted("u-1")).toBe(true);
    expect(isTourCompleted("u-2")).toBe(false);
    expect(window.localStorage.getItem("papaia-studio.tour.completed.u-1")).toBe(TOUR_VERSION);
  });

  it("treats an older tour version as not completed", () => {
    window.localStorage.setItem("papaia-studio.tour.completed.u-1", "0");
    expect(isTourCompleted("u-1")).toBe(false);
  });

  it("survives storage that throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    expect(() => {
      markTourCompleted("u-1");
    }).not.toThrow();
    expect(isTourCompleted("u-1")).toBe(false);
    expect(isAutoStartDisabled()).toBe(false);
  });
});

describe("first visit", () => {
  beforeEach(() => {
    enableAutoStart();
    resetArrival();
  });

  it("never opens by itself; the overview offers it once and the stored mark ends the offer", async () => {
    const first = renderApp("/catalog", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(document.querySelector("dialog.tour[open]")).toBeNull();
    first.unmount();

    const home = renderApp("/", { routes: ROUTES });
    expect(await screen.findByRole("region", { name: "Welcome to Studio" })).toBeInTheDocument();
    expect(document.querySelector("dialog.tour[open]")).toBeNull();
    home.unmount();

    markTourCompleted("u-erika");
    renderApp("/", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "Overview" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("region", { name: "Welcome to Studio" })).toBeNull();
  });

  it("is not offered on a page load that began with an app link", async () => {
    renderApp("/a/kpi-board", { routes: ROUTES });
    await userEvent.click(await screen.findByRole("link", { name: "Back to the app catalog" }));
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(document.querySelector("dialog.tour[open]")).toBeNull();
    expect(document.querySelector(".pk-welcome")).toBeNull();
  });

  it("does not interrupt a deep link", async () => {
    renderApp("/help/why", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: /Why can't I/u });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByRole("heading", { name: "Welcome to papaia Studio" })).toBeNull();
    expect(document.querySelector(".pk-welcome")).toBeNull();
  });
});

describe("running the tour", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("starts from the command palette, moves between pages and returns to the start page", async () => {
    renderApp("/help/why", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: /Why can't I/u });
    await startFromPalette();
    let dialog = await tour();
    expect(within(dialog).getByRole("heading", { name: "Welcome to papaia Studio" })).toBeInTheDocument();
    // The first step has no Back button.
    expect(within(dialog).queryByRole("button", { name: "Back" })).toBeNull();

    await userEvent.click(within(dialog).getByRole("button", { name: "Next" }));
    dialog = await tour();
    expect(within(dialog).getByRole("heading", { name: "App catalog" })).toBeInTheDocument();
    expect(within(dialog).getByText("Step 2 of 14")).toBeInTheDocument();
    // The step opened the catalog behind the overlay.
    expect(await screen.findByRole("heading", { level: 1, name: "App catalog" })).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Back" }));
    expect(within(await tour()).getByText("Step 1 of 14")).toBeInTheDocument();

    // Skipping returns to the page the tour was started on.
    await userEvent.click(within(await tour()).getByRole("button", { name: "Skip" }));
    expect(await screen.findByRole("heading", { level: 1, name: /Why can't I/u })).toBeInTheDocument();
    expect(screen.queryByText(/Step \d+ of/u)).toBeNull();
    expect(isTourCompleted("u-erika")).toBe(true);
  });

  it("walks all fourteen steps from the overview without crashing (SK-1)", async () => {
    // The overview reads the catalog for its own section first; the catalog
    // page must not trip over that cached answer when the tour opens it.
    const { calls } = renderApp("/", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "Overview" });
    // Wait until the overview's own catalog read has landed in the cache.
    await waitFor(() => {
      expect(calls.some((c) => c.method === "GET" && c.url.startsWith("/api/v1/apps/catalog"))).toBe(true);
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    await startFromPalette();
    const dialog = await tour();
    for (let step = 2; step <= 14; step += 1) {
      await userEvent.click(within(dialog).getByRole("button", { name: "Next" }));
      expect(within(dialog).getByText(`Step ${String(step)} of 14`)).toBeInTheDocument();
      if (step === 2) expect(await screen.findByRole("heading", { level: 1, name: "App catalog" })).toBeInTheDocument();
    }
    expect(screen.queryByText(/Unexpected Application Error/u)).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Finish" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
  });

  it("starts from the command palette", async () => {
    renderApp("/catalog", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await userEvent.keyboard("{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox", { name: "Command palette" }), "tour");
    await userEvent.keyboard("{Enter}");
    expect(within(await tour()).getByRole("heading", { name: "Welcome to papaia Studio" })).toBeInTheDocument();
  });

  it("supports the arrow keys and Escape, and keeps focus in the card", async () => {
    renderApp("/catalog", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await startFromPalette();
    const dialog = await tour();
    await waitFor(() => {
      expect(within(dialog).getByRole("heading", { name: "Welcome to papaia Studio" })).toHaveFocus();
    });
    expect(dialog).toHaveAttribute("aria-labelledby");
    expect(dialog).toHaveAttribute("aria-describedby");

    await userEvent.keyboard("{ArrowRight}");
    expect(within(dialog).getByText("Step 2 of 14")).toBeInTheDocument();
    expect(within(dialog).getByRole("heading", { name: "App catalog" })).toHaveFocus();
    await userEvent.keyboard("{ArrowRight}");
    expect(within(dialog).getByText("Step 3 of 14")).toBeInTheDocument();
    await userEvent.keyboard("{ArrowLeft}");
    expect(within(dialog).getByText("Step 2 of 14")).toBeInTheDocument();

    // Focus that leaves the card is pulled back.
    act(() => {
      screen.getByRole("heading", { level: 1, name: "App catalog", hidden: true }).focus();
    });
    expect(within(dialog).getByRole("heading", { name: "App catalog" })).toHaveFocus();

    // Tab stays within the card.
    for (let i = 0; i < 6; i += 1) await userEvent.tab();
    expect(dialog.contains(document.activeElement)).toBe(true);

    await userEvent.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByText(/Step \d+ of/u)).toBeNull();
    });
    expect(isTourCompleted("u-erika")).toBe(true);
  });

  it("ends with Finish on the last step", async () => {
    renderApp("/catalog", { routes: ROUTES, session: sessionWith([], 0) });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await startFromPalette();
    const dialog = await tour();
    for (let i = 1; i < 4; i += 1) await userEvent.keyboard("{ArrowRight}");
    expect(within(dialog).getByText("Step 4 of 4")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Skip" })).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Finish" }));
    await waitFor(() => {
      expect(screen.queryByText(/Step \d+ of/u)).toBeNull();
    });
    expect(isTourCompleted("u-erika")).toBe(true);
  });

  it("speaks German", async () => {
    const leave = inKitFrame({ lang: "de", theme: null });
    onTestFinished(leave);
    renderApp("/catalog", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "App-Katalog" });
    await startFromPalette("Rundgang starten", "Befehlspalette");
    const dialog = await tour();
    expect(within(dialog).getByRole("heading", { name: "Willkommen bei papaia Studio" })).toBeInTheDocument();
    expect(within(dialog).getByText("Schritt 1 von 14")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Weiter" })).toBeInTheDocument();
  });

  it("spotlights an anchor on screen and centres the card when there is none", async () => {
    renderApp("/catalog", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    // jsdom has no layout: give the catalog search a box (the "catalog" step's anchor).
    const search = present(document.querySelector<HTMLElement>("[data-tour='catalog-search']"), "catalog search");
    vi.spyOn(search, "getBoundingClientRect").mockReturnValue(new DOMRect(300, 10, 200, 32));
    await startFromPalette();
    const dialog = await tour();
    const card = () => dialog.querySelector<HTMLElement>(".tour__card");
    expect(card()).toHaveAttribute("data-placement", "center");
    expect(screen.queryByTestId("tour-spotlight")).toBeNull();

    await userEvent.keyboard("{ArrowRight}");
    expect(within(dialog).getByRole("heading", { name: "App catalog" })).toBeInTheDocument();
    const spot = await screen.findByTestId("tour-spotlight");
    await waitFor(() => {
      expect(card()).toHaveAttribute("data-placement", "bottom");
    });
    expect(spot.style.left).toBe("294px");
    expect(spot.style.width).toBe("212px");

    // Back to a step without an anchor: the shade covers the whole viewport
    // again instead of keeping the spotlight's geometry.
    await userEvent.keyboard("{ArrowLeft}");
    const shade = await screen.findByTestId("tour-shade");
    expect(screen.queryByTestId("tour-spotlight")).toBeNull();
    expect(shade.style.top).toBe("");
    expect(shade.style.width).toBe("");
  });

  it("has no axe violations while open", async () => {
    const { container } = renderApp("/catalog", { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: "App catalog" });
    await startFromPalette();
    await tour();
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("placement", () => {
  const VIEW = { width: 1280, height: 800 };
  const CARD = { width: 360, height: 200 };

  it("prefers below, then above, then the sides, else the centre", () => {
    expect(placeCard({ top: 100, left: 100, width: 50, height: 20 }, CARD, VIEW)).toEqual({ placement: "bottom", top: 132, left: 100 });
    expect(placeCard({ top: 700, left: 100, width: 50, height: 40 }, CARD, VIEW).placement).toBe("top");
    expect(placeCard({ top: 0, left: 16, width: 200, height: 800 }, CARD, VIEW).placement).toBe("right");
    expect(placeCard({ top: 0, left: 900, width: 360, height: 800 }, CARD, VIEW).placement).toBe("left");
    expect(placeCard({ top: 0, left: 0, width: 1280, height: 800 }, CARD, VIEW).placement).toBe("center");
    expect(placeCard(null, CARD, VIEW).placement).toBe("center");
  });

  it("keeps the card inside the viewport and docks it on small screens", () => {
    expect(placeCard({ top: 100, left: 1200, width: 60, height: 20 }, CARD, VIEW).left).toBe(1280 - 360 - 16);
    expect(placeCard({ top: 100, left: 10, width: 60, height: 20 }, CARD, { width: 390, height: 800 }).placement).toBe("docked");
  });

  it("finds only anchors that are on screen, in order of preference", () => {
    const a = document.createElement("div");
    a.dataset["tour"] = "first";
    const b = document.createElement("div");
    b.dataset["tour"] = "second";
    document.body.append(a, b);
    vi.spyOn(b, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 10, 10));
    expect(findAnchor(["first", "second"])).toEqual({ el: b, rank: 1 });
    vi.spyOn(a, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 10, 10));
    expect(findAnchor(["first", "second"])).toEqual({ el: a, rank: 0 });
    expect(findAnchor(["missing"])).toBeNull();
    a.remove();
    b.remove();
  });
});
