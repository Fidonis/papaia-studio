/**
 * Entry for people who are not technical (STU-31, S-28) and the accessibility
 * baseline of that way in (STU-32, PLT-61):
 *
 * - the overview `/` (S-25): one primary action "Neue App", the guided first
 *   app in three steps, and the welcome with "Führung starten" and
 *   "Überspringen" exactly once on the first visit (STU-31-A5);
 * - a person without build right reads the reason and the next step in one
 *   sentence and can ask for the right (STU-31-A4);
 * - the builder says "Für Apps ist noch keine Anbindung freigeschaltet.",
 *   names the contact point and offers "Freischaltung anfragen"; own tables
 *   stay usable (STU-31-A8 after Ä-27);
 * - axe finds nothing on these views, and the W1 part of Studio (overview,
 *   new app, share with a group, submit) works with the keyboard only, with
 *   focus back on the trigger after the dialog (STU-32-A2, PLT-61-A2).
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import type { Draft } from "../../src/api/types";
import { REQUIRED_TEMPLATE_FILES } from "../../src/features/builder/simple/bundle";
import { SCREENS_PATH, type Screens, serialiseScreens } from "../../src/features/builder/simple/model";
import { AUTOSTART_KEY, isTourCompleted, markTourCompleted, resetArrival } from "../../src/features/tour/steps";
import { APP, page } from "../fixtures";
import { axe, inKitFrame, json, present, type Recorded, renderApp, SESSION, sessionWith } from "../utils";

const TEMPLATE_KEY = "../../../../../../templates/block-app/";
vi.mock("../../src/features/builder/templateBundles/block-app", async (importOriginal) => {
  const real = (await importOriginal<{ default: Record<string, string> }>()).default;
  const vendored = Object.fromEntries(REQUIRED_TEMPLATE_FILES.filter((p) => p.startsWith("vendor/")).map((p) => [`${TEMPLATE_KEY}${p}`, `// ${p}\n`]));
  return { default: { ...vendored, ...real } };
});

const ME = { sub: "u-anna", tenant: "default", roles: [], groups: ["vertrieb"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } };
const HOME_ROUTES: Record<string, unknown> = {
  "GET /api/v1/me": ME,
  "GET /api/v1/apps": page([]),
  "GET /api/v1/me/apps": { favourites: [], recent: [] },
  "GET /gw/v1/me/tasks": { tasks: [], count: 0, overdue: 0, unavailable: [], hints: { de: [], en: [] } },
  "GET /api/v1/apps/catalog": { items: [], next_page_token: null },
  "GET /api/v1/apps/facets": { departments: [], data_sources: [], purposes: [], teams: [], tiers: [], data_classes: [] },
};

/** Forbidden on the way of a person who is not technical (STU-31-A1, PLT-07-A5): code, YAML, raw keys. */
const FORBIDDEN = [/apiVersion/u, /\bspec\.\w/u, /\b[a-z]+_[a-z_]+\b/u, /\b[a-z]+\.[a-z]+\.[a-z]+\b/u, /[{}]/u, /\bnull\b|\bundefined\b/u];

function plainText(): string {
  return present(document.getElementById("pk-main"), "main").textContent;
}

function expectPlain(): void {
  for (const pattern of FORBIDDEN) expect(plainText()).not.toMatch(pattern);
}

function welcome(): HTMLElement | null {
  return document.querySelector<HTMLElement>(".pk-welcome");
}

describe("overview", () => {
  beforeEach(() => {
    window.localStorage.removeItem(`papaia-studio.${AUTOSTART_KEY}`);
    resetArrival();
  });

  it("is the start page with one primary action and the first app in three steps", async () => {
    const { container } = renderApp("/", { routes: HOME_ROUTES });
    expect(await screen.findByRole("heading", { level: 1, name: "Overview" })).toBeInTheDocument();
    expect(document.title).toMatch(/^Overview – /u);
    const newApp = screen.getByRole("link", { name: "New app" });
    expect(newApp).toHaveAttribute("href", "/build/new");
    expect(container.querySelectorAll(".page-header__actions a, .page-header__actions button")).toHaveLength(1);
    const first = await screen.findByRole("region", { name: "Your first app" });
    expect(within(first).getAllByRole("listitem").map((li) => present(li.querySelector("strong")).textContent)).toEqual(["Choose a template", "Add a column", "Share and submit"]);
    expectPlain();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("welcomes once on the first visit; skipping keeps focus on the page and is remembered", async () => {
    const user = userEvent.setup();
    const first = renderApp("/", { routes: HOME_ROUTES });
    const region = await screen.findByRole("region", { name: "Welcome to Studio" });
    expect(region).toHaveClass("pk-welcome");
    expect(within(region).getByRole("button", { name: "Start the tour" })).toBeInTheDocument();
    expect(await axe(first.container)).toHaveNoViolations();
    await user.click(within(region).getByRole("button", { name: "Skip" }));
    await waitFor(() => {
      expect(welcome()).toBeNull();
    });
    expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1, name: "Overview" }));
    expect(isTourCompleted("u-anna")).toBe(true);
    first.unmount();

    renderApp("/", { routes: HOME_ROUTES });
    await screen.findByRole("heading", { level: 1, name: "Overview" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(welcome()).toBeNull();
  });

  it("starts the tour from the welcome and does not interrupt by itself", async () => {
    const user = userEvent.setup();
    renderApp("/", { routes: HOME_ROUTES });
    const region = await screen.findByRole("region", { name: "Welcome to Studio" });
    // The welcome offers the tour; nothing opens before the person asks.
    expect(document.querySelector("dialog.tour[open]")).toBeNull();
    await user.click(within(region).getByRole("button", { name: "Start the tour" }));
    const dialog = await waitFor(() => present(document.querySelector<HTMLElement>("dialog.tour[open]"), "tour"));
    expect(within(dialog).getByRole("heading", { name: "Welcome to papaia Studio" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(document.querySelector("dialog.tour[open]")).toBeNull();
    });
    expect(isTourCompleted("u-anna")).toBe(true);
    expect(welcome()).toBeNull();
  });

  it("shows no welcome after the tour, in a kiosk session, without a known user or when turned off", async () => {
    markTourCompleted("u-anna");
    const done = renderApp("/", { routes: HOME_ROUTES });
    await screen.findByRole("heading", { level: 1, name: "Overview" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(welcome()).toBeNull();
    done.unmount();
    window.localStorage.clear();

    const kiosk = renderApp("/", { routes: { ...HOME_ROUTES, "GET /api/v1/apps/catalog": { items: [], next_page_token: null } }, session: { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 300, max_session_minutes: 60 } } });
    // A terminal has no overview: it starts on its own page (S9).
    await screen.findByRole("heading", { level: 1, name: "Hall 3" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(welcome()).toBeNull();
    kiosk.unmount();

    const noUser = renderApp("/", { routes: { ...HOME_ROUTES, "GET /api/v1/me": undefined } });
    await screen.findByRole("heading", { level: 1, name: "Overview" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(welcome()).toBeNull();
    noUser.unmount();

    window.localStorage.setItem(`papaia-studio.${AUTOSTART_KEY}`, "off");
    renderApp("/", { routes: HOME_ROUTES });
    await screen.findByRole("heading", { level: 1, name: "Overview" });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(welcome()).toBeNull();
  });

  it("names reason and next step in one sentence without build right and files the request", async () => {
    const user = userEvent.setup();
    const { calls, container } = renderApp("/", {
      routes: { ...HOME_ROUTES, "POST /gw/v1/build-requests": () => json({ state: "requested" }, 202) },
      session: sessionWith([], 0),
    });
    const first = await screen.findByRole("region", { name: "Build your own apps" });
    expect(screen.queryByRole("region", { name: "Your first app" })).toBeNull();
    expect(screen.queryByRole("link", { name: "New app" })).toBeNull();
    expect(within(first).getByText("You may not build apps in Studio yet; ask the administration for the build right with “Request build right”.")).toBeInTheDocument();
    await user.click(within(first).getByRole("button", { name: "Request build right" }));
    expect(await within(first).findByRole("status")).toHaveTextContent("Your request is with the administration.");
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/gw/v1/build-requests"))).toBe(true);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("speaks German with the wording of the specification", async () => {
    const leave = inKitFrame({ lang: "de", theme: null });
    onTestFinished(leave);
    renderApp("/", { routes: HOME_ROUTES });
    expect(await screen.findByRole("heading", { level: 1, name: "Übersicht" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Neue App" })).toBeInTheDocument();
    const region = await screen.findByRole("region", { name: "Willkommen in Studio" });
    expect(within(region).getByRole("button", { name: "Führung starten" })).toBeInTheDocument();
    expect(within(region).getByRole("button", { name: "Überspringen" })).toBeInTheDocument();
    expectPlain();
  });
});

// -- builder without an enabled integration (STU-31-A8) ---------------------------------------

const DRAFT: Draft = {
  id: "d-1",
  app_id: "app-1",
  app_name: "Entries",
  app_slug: "entries",
  commit_id: "c2",
  head_commit_id: "c2",
  console_url: null,
  updated_at: "2026-11-02T10:00:00Z",
  files: [
    { path: "papaia-studio.yaml", size: 300, sha256: "a".repeat(64) },
    { path: SCREENS_PATH, size: 600, sha256: "c".repeat(64) },
    { path: "index.html", size: 120, sha256: "b".repeat(64) },
  ],
};
const SCREENS: Screens = {
  version: 1,
  sources: { entries: { kind: "table", table: "entries" } },
  tables: [{ name: "entries", label: "Entries", class: "internal", columns: [{ name: "title", label: "Title", type: "text", required: true }] }],
  screens: [{ id: "main", title: "Overview", blocks: [{ id: "t1", type: "table", source: "entries", title: "All entries" }] }],
};
const MANIFEST = `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: entries
  name: Entries
  team: purchasing
spec:
  sdk: "^0.2"
  visibility:
    reach: private
  permissions: []
`;
const OPTIONS = {
  author: { level: "Q2", state: "active", attribute_names: [] },
  teams: [{ name: "purchasing", display_name: "Purchasing" }],
  views: [],
  connectors: [],
  llm_models: [],
  export_formats: [],
  egress_targets: [],
  preset: {
    name: "default",
    testgroup_max: 5,
    reach_review_threshold: 50,
    offline_max_class: "internal",
    egress_max_class: "internal",
    works_council_enabled: true,
    purpose_categories: { allowed: [], case_by_case: [], forbidden: [] },
    export_rules: {},
    review: [],
  },
};

const PREVIEW = {
  approvers: [],
  owners: { required: true, accountable_missing: false, deputy_missing: false, deputy: "Erika Muster", emergency_contact_missing: false, may_choose_deputy: true },
  team_change: null,
  authorization: { allowed: true, message_key: "policy.granted" },
  check_report: { blocked: false, findings: [] },
  outcome: "auto_promote",
  review_required: false,
  sla_working_days: 0,
  tier: "G",
  triggers: [],
  forbidden_purpose: null,
  works_council: false,
  capability_diff: [],
};

function builderRoutes(options: unknown = OPTIONS): Record<string, unknown> {
  return {
    "GET /api/v1/me": ME,
    "GET /api/v1/apps/app-1/drafts/current": DRAFT,
    "GET /api/v1/apps/app-1/drafts/d-1/files": (req: Recorded) => {
      const path = new URL(req.url, "http://x").searchParams.get("path");
      return json({ path, content: path === SCREENS_PATH ? serialiseScreens(SCREENS) : MANIFEST, head_commit_id: "c2" });
    },
    "GET /api/v1/apps/app-1/drafts/d-1/publish-preview": PREVIEW,
    "GET /api/v1/apps/app-1/commits": { items: [], next_page_token: null },
    "GET /api/v1/builder/manifest-options": options,
    "POST /api/v1/integration-requests": () => json({ state: "requested" }, 202),
  };
}

async function openData(): Promise<HTMLElement> {
  await userEvent.click(await screen.findByRole("tab", { name: "Data" }, { timeout: 5000 }));
  return present(screen.getByRole("heading", { name: "Connected systems" }).closest("section"));
}

describe("builder without an enabled integration", () => {
  it("says so, names the contact point and asks for enabling once", async () => {
    const user = userEvent.setup();
    const { calls, container } = renderApp("/build/app-1", { routes: builderRoutes(), session: { ...SESSION, contact: "IT-Service, Tel. 1234" } });
    const section = await openData();
    const notice = within(section).getByRole("region", { name: "No integration is enabled for apps yet." });
    expect(within(notice).getByText("Contact point: IT-Service, Tel. 1234.")).toBeInTheDocument();
    expect(within(notice).getByText("You can still create your own tables.")).toBeInTheDocument();
    expect(within(section).queryByRole("combobox", { name: "Add a function" })).toBeNull();
    // Own tables stay usable.
    expect(screen.getByRole("button", { name: "Add table" })).toBeEnabled();
    expect(await axe(container)).toHaveNoViolations();

    await user.click(within(notice).getByRole("button", { name: "Request enabling" }));
    expect(await within(notice).findByRole("status")).toHaveTextContent("Your request is with the administration. You will get a notification as soon as the integration is enabled.");
    expect(within(notice).queryByRole("button", { name: "Request enabling" })).toBeNull();
    const posted = calls.filter((c) => c.method === "POST" && c.url.endsWith("/api/v1/integration-requests"));
    expect(posted).toHaveLength(1);
    expect(posted[0]?.body).toEqual({});
  });

  it("says whom to ask when the installation names no contact point, in German too", async () => {
    const leave = inKitFrame({ lang: "de", theme: null });
    onTestFinished(leave);
    renderApp("/build/app-1", { routes: builderRoutes(), session: { ...SESSION, contact: null } });
    await userEvent.click(await screen.findByRole("tab", { name: "Daten" }, { timeout: 5000 }));
    const notice = await screen.findByRole("region", { name: "Für Apps ist noch keine Anbindung freigeschaltet." });
    expect(within(notice).getByText("Ihre Verwaltung nennt Ihnen die Ansprechstelle.")).toBeInTheDocument();
    expect(within(notice).getByRole("button", { name: "Freischaltung anfragen" })).toBeInTheDocument();
    expect(within(notice).getByText("Eigene Tabellen können Sie trotzdem anlegen.")).toBeInTheDocument();
  });

  it("keeps the request when the server refuses it and shows the reason", async () => {
    const user = userEvent.setup();
    const routes = { ...builderRoutes(), "POST /api/v1/integration-requests": () => json({ title: "Forbidden", status: 403, code: "STUDIO-BUILD-001", error: "forbidden_or_not_found" }, 403) };
    renderApp("/build/app-1", { routes, session: { ...SESSION, contact: "IT-Service" } });
    const section = await openData();
    const notice = within(section).getByRole("region", { name: "No integration is enabled for apps yet." });
    await user.click(within(notice).getByRole("button", { name: "Request enabling" }));
    expect(await within(notice).findByRole("alert")).toBeInTheDocument();
    expect(within(notice).getByRole("button", { name: "Request enabling" })).toBeEnabled();
  });

  it("offers functions instead once an integration is enabled", async () => {
    const options = {
      ...OPTIONS,
      connectors: [{ name: "archiv", auth_mode: "token_exchange", tools: [{ name: "search", description: "Dokumente suchen", data_class: "internal", max_access: "read", access: [], arguments: ["query"], input_schema: { properties: {}, required: [] } }] }],
    };
    renderApp("/build/app-1", { routes: builderRoutes(options) });
    const section = await openData();
    expect(within(section).getByRole("combobox", { name: "Add a function" })).toBeInTheDocument();
    expect(within(section).queryByRole("region", { name: "No integration is enabled for apps yet." })).toBeNull();
  });
});

// -- keyboard only: the W1 part of Studio (STU-32-A2, PLT-61-A2) ------------------------------

const VERTRIEB = "6f1c2d9e-0b7a-4c55-9d1e-7a1b2c3d4e5f";
const SHARE_ROUTES: Record<string, unknown> = {
  "GET /api/v1/me": ME,
  "GET /api/v1/apps/app-1": APP,
  "GET /api/v1/apps/app-1/data-flows": { app_id: "app-1", name: APP.name, slug: APP.slug, release_id: "r1", label_ceiling: "internal", sources: [], sinks: [], warnings: [] },
  "GET /api/v1/apps/app-1/owners": { accountable: "u-anna", deputy: null },
  "GET /api/v1/apps/app-1/releases": page([]),
  "GET /api/v1/apps/app-1/problem-reports": page([]),
  "GET /api/v1/apps/app-1/shares": { owner_active: true, shares: [] },
  "GET /api/v1/apps/app-1/share-options": {
    directory: "ok",
    audiences: ["only_me", "persons", "idp_group", "organisation"],
    groups: [{ id: VERTRIEB, path: "/vertrieb", label: { de: "Vertrieb", en: "Sales" }, mine: true }],
    connections: [],
    tables: [],
  },
  "POST /api/v1/apps/app-1/shares": () => json({ id: "s-new", audience_kind: "idp_group", principal: VERTRIEB, label: { de: "Vertrieb", en: "Sales" }, role: "viewer", state: "pending_review", created_at: "2026-11-23T10:00:00Z", revoked_at: null }, 201),
};

/** Presses Tab until `target` has focus (at most `limit` times); fails on a keyboard trap. */
async function tabTo(user: ReturnType<typeof userEvent.setup>, target: HTMLElement, limit = 60): Promise<void> {
  const seen: Element[] = [];
  for (let i = 0; i < limit && document.activeElement !== target; i += 1) {
    await user.tab();
    seen.push(present(document.activeElement, "focus"));
    // Focus is never lost to the page body on the way.
    expect(document.activeElement).not.toBe(document.body);
  }
  expect(document.activeElement).toBe(target);
}

describe("keyboard only", () => {
  beforeEach(() => {
    window.localStorage.removeItem(`papaia-studio.${AUTOSTART_KEY}`);
    resetArrival();
  });

  it("goes from the welcome to a new app with Tab and Enter", async () => {
    const user = userEvent.setup();
    renderApp("/", { routes: { ...HOME_ROUTES, "GET /api/v1/templates": [] } });
    const region = await screen.findByRole("region", { name: "Welcome to Studio" });
    await tabTo(user, within(region).getByRole("button", { name: "Skip" }));
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(welcome()).toBeNull();
    });
    await tabTo(user, screen.getByRole("link", { name: "New app" }));
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(screen.queryByRole("heading", { level: 1, name: "Overview" })).toBeNull();
    });
  });

  it("shares with a group and submits, and focus returns to the trigger after the dialog", async () => {
    const user = userEvent.setup();
    const { calls } = renderApp("/apps/app-1?tab=sharing", { routes: SHARE_ROUTES });
    const share = await screen.findByRole("button", { name: "Share" });
    await tabTo(user, share);
    await user.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog", { name: "Share app" });
    const audience = within(dialog).getByRole("group", { name: "Who may open the app?" });
    await tabTo(user, within(audience).getAllByRole("radio").find((r) => (r as HTMLInputElement).checked) ?? within(audience).getAllByRole("radio")[0] ?? dialog);
    // Radio buttons move with the arrow keys.
    const groups = within(audience).getByRole("radio", { name: "Groups from the directory" });
    for (let i = 0; i < 4 && document.activeElement !== groups; i += 1) await user.keyboard("{ArrowDown}");
    expect(groups).toBeChecked();
    const sales = await within(dialog).findByRole("checkbox", { name: "Sales" });
    await tabTo(user, sales);
    await user.keyboard(" ");
    expect(sales).toBeChecked();
    await tabTo(user, within(dialog).getByRole("button", { name: "Submit" }));
    await user.keyboard("{Enter}");
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/api/v1/apps/app-1/shares"))).toBe(true);
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Share app" })).toBeNull();
    });
    expect(document.activeElement).toBe(share);
  });

  it("closes the share dialog with Escape and returns focus to the trigger", async () => {
    const user = userEvent.setup();
    renderApp("/apps/app-1?tab=sharing", { routes: SHARE_ROUTES });
    const share = await screen.findByRole("button", { name: "Share" });
    await tabTo(user, share);
    await user.keyboard("{Enter}");
    await screen.findByRole("dialog", { name: "Share app" });
    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Share app" })).toBeNull();
    });
    expect(document.activeElement).toBe(share);
  });
});
