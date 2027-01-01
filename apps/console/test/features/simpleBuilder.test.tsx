/**
 * Simple builder: the start page, creating a block app from a starter or a
 * description (with the honest fallback when the assistant is unavailable),
 * the block workspace (inspector edits, reorder, autosave of both files) and
 * the pure helpers behind it.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { parse } from "yaml";
import { deriveManifestSpec, neutralScreens, SCREENS_MODULE, screensModule, starterScreens, validateScreens } from "@papaia-studio/blocks";
import { describe, expect, it, vi } from "vitest";

import type { Draft } from "../../src/api/types";
import { adaptManifest, BlockTemplateIncompleteError, blockAppFiles, REQUIRED_TEMPLATE_FILES, templateFiles } from "../../src/features/builder/simple/bundle";
import { CANVAS_HEADING_OFFSET, placeholderModules } from "../../src/features/builder/simple/Canvas";
import { chooseStarter, fieldsFrom, nameFrom, randomSlug, uniqueSlug } from "../../src/features/builder/simple/infer";
import { defaultTeam } from "../../src/features/builder/simple/create";
import { derivedSpec, syncManifest } from "../../src/features/builder/simple/manifestSync";
import { addBlock, addColumn, ensureToolSource, fromRuntime, moveBlock, newColumn, type Screens, SCREENS_PATH, serialiseScreens } from "../../src/features/builder/simple/model";
import { AUTOSAVE_DELAY_MS } from "../../src/features/builder/simple/useBlockDraft";
import { APP, page } from "../fixtures";
import { axe, json, present, type Recorded, renderApp } from "../utils";

/**
 * The vendored files of `templates/block-app` are generated before a build
 * and may be missing in a fresh checkout: the real template files plus
 * stand-ins for the vendored ones, at the same paths.
 */
const TEMPLATE_KEY = "../../../../../../templates/block-app/";
vi.mock("../../src/features/builder/templateBundles/block-app", async (importOriginal) => {
  const real = (await importOriginal<{ default: Record<string, string> }>()).default;
  const vendored = Object.fromEntries(REQUIRED_TEMPLATE_FILES.filter((p) => p.startsWith("vendor/")).map((p) => [`${TEMPLATE_KEY}${p}`, `// ${p}\n`]));
  return { default: { ...vendored, ...real } };
});

const MANIFEST = `apiVersion: papaia-studio/v1
kind: App
metadata:
  slug: downtimes
  name: Downtimes
  team: purchasing
spec:
  sdk: "^0.2"
  visibility:
    reach: private
  permissions: []
`;

const SCREENS: Screens = {
  version: 1,
  sources: { entries: { kind: "table", table: "entries" } },
  tables: [
    {
      name: "entries",
      label: "Entries",
      class: "internal",
      columns: [
        { name: "title", label: "Title", type: "text", required: true },
        { name: "amount", label: "Amount", type: "decimal" },
      ],
    },
  ],
  screens: [
    {
      id: "main",
      title: "Overview",
      blocks: [
        { id: "h1", type: "heading", text: "Downtimes", level: 1 },
        { id: "k1", type: "kpi", source: "entries", label: "Open reports", aggregate: "count" },
        { id: "t1", type: "table", source: "entries", title: "All reports" },
      ],
    },
  ],
};

const BLOCK_DRAFT: Draft = {
  id: "d-1",
  app_id: "app-1",
  app_name: "Downtimes",
  app_slug: "downtimes",
  commit_id: "c2",
  head_commit_id: "c2",
  console_url: null,
  updated_at: "2026-11-02T10:00:00Z",
  files: [
    { path: "papaia-studio.yaml", size: 300, sha256: "a".repeat(64) },
    { path: SCREENS_PATH, size: 900, sha256: "c".repeat(64) },
    { path: "index.html", size: 120, sha256: "b".repeat(64) },
  ],
};

const OPTIONS = {
  author: { level: "Q2", state: "active", attribute_names: ["department"] },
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

const ME = { sub: "u-erika", tenant: "default", roles: [], groups: ["Purchasing"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } };

function decode(b64: string): string {
  return new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));
}

interface Change {
  readonly path: string;
  readonly op: string;
  readonly content_b64: string;
}

function workspaceRoutes(draft: Draft = BLOCK_DRAFT, screens: Screens = SCREENS): Record<string, unknown> {
  return {
    [`GET /api/v1/apps/${draft.app_id}/drafts/current`]: draft,
    [`GET /api/v1/apps/${draft.app_id}/drafts/${draft.id}/files`]: (req: Recorded) => {
      const path = new URL(req.url, "http://x").searchParams.get("path");
      return json({ path, content: path === SCREENS_PATH ? serialiseScreens(screens) : MANIFEST, head_commit_id: draft.head_commit_id });
    },
    [`GET /api/v1/apps/${draft.app_id}/drafts/${draft.id}/publish-preview`]: PREVIEW,
    [`GET /api/v1/apps/${draft.app_id}/commits`]: {
      items: [
        { sha: "c2", parent_sha: "c1", draft: "main", message: "Table: Title changed; Heading added", via: "ui", created_at: "2026-11-02T10:00:00Z" },
        { sha: "c1", parent_sha: null, draft: "main", message: "Create app", via: "ui", created_at: "2026-11-01T10:00:00Z" },
      ],
      next_page_token: null,
    },
    "GET /api/v1/builder/manifest-options": OPTIONS,
    [`POST /api/v1/apps/${draft.app_id}/drafts/${draft.id}/commits`]: (req: Recorded) => {
      const body = req.body as { parent: string };
      return json({ sha: body.parent === "c2" ? "c3" : "c4", created_at: "2026-11-17T10:00:00Z", message: "m", via: "ui", draft: "main", parent_sha: body.parent }, 201);
    },
  };
}

function commits(calls: readonly Recorded[]): { parent: string; message: string; source: string; changes: Change[] }[] {
  return calls.filter((c) => c.method === "POST" && c.url.endsWith("/drafts/d-1/commits")).map((c) => c.body as { parent: string; message: string; source: string; changes: Change[] });
}

describe("simple builder start page", () => {
  it("asks what to build, offers six starters and the other doors, without axe violations", async () => {
    const { container } = renderApp("/build/new", { routes: { "GET /api/v1/apps": page([APP]), "GET /api/v1/builder/manifest-options": OPTIONS, "GET /api/v1/me": ME } });
    expect(await screen.findByRole("heading", { level: 1, name: "What would you like to build?" })).toBeInTheDocument();
    // An example belongs in the hint, not in a placeholder that looks like a value (M9).
    expect(screen.getByRole("textbox", { name: /Describe your app/u })).not.toHaveAttribute("placeholder");
    for (const name of ["Dashboard", "Display", "Voice app", "Form / capture", "Checklist", "List / table"]) {
      expect(screen.getByRole("button", { name: new RegExp(`^${name.replace("/", "\\/")}`, "u") })).toBeInTheDocument();
    }
    // Block templates open in simple mode; code templates and the code start live only under "For developers".
    const gallery = present(screen.getByRole("heading", { name: "Or take a ready-made template" }).closest("section"));
    for (const name of ["Order overview", "Shipping at a glance", "Machine round", "Defect report", "Shift checklist", "Inventory"]) {
      expect(within(gallery).getByRole("button", { name: new RegExp(`^${name}`, "u") })).toBeInTheDocument();
    }
    expect(screen.queryByRole("link", { name: "From a template" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Start with code" })).toBeNull();
    expect(within(screen.getByRole("main")).getByRole("link", { name: "For developers" })).toHaveAttribute("href", "/build/developers");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("takes the catalog's search words as a first description", async () => {
    renderApp("/build/new?describe=tool%20lending", { routes: { "GET /api/v1/builder/manifest-options": OPTIONS, "GET /api/v1/me": ME } });
    expect(await screen.findByRole("textbox", { name: /Describe your app/u })).toHaveValue("tool lending");
  });

  it("asks for a description before using the describe box", async () => {
    const { calls } = renderApp("/build/new", { routes: { "GET /api/v1/builder/manifest-options": OPTIONS, "GET /api/v1/me": ME } });
    await userEvent.click(await screen.findByRole("button", { name: "Create app" }));
    expect(await screen.findByText("Please describe in a few words what the app should do.")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("never fails on a slug that another person's app holds; it adds a short random suffix (GF-6)", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9", app_name: "My checklist", app_slug: "my-checklist-x" };
    let tries = 0;
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/apps": page([APP]),
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "POST /api/v1/apps": () => {
          tries += 1;
          return tries <= 3 ? json({ detail: { code: "slug_taken" } }, 409) : json({ ...APP, id: "app-9", name: "My checklist", slug: "my-checklist-x", state: "draft" }, 201);
        },
        ...workspaceRoutes(created),
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: /^Checklist/u }));
    expect(await screen.findByText(/Your app starts as a Checklist/u, {}, { timeout: 5000 })).toBeInTheDocument();
    const slugs = calls.filter((c) => c.method === "POST" && c.url === "/api/v1/apps").map((c) => (c.body as { slug: string }).slug);
    expect(slugs).toHaveLength(4);
    expect(slugs[0]).toBe("my-checklist");
    for (const slug of slugs.slice(1)) expect(slug).toMatch(/^my-checklist-[a-z2-9]{5}$/u);
  });

  it("creates a private block app from a starter card and opens it in the simple workspace", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9", app_name: "My checklist", app_slug: "my-checklist" };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/apps": page([APP]),
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "POST /api/v1/apps": json({ ...APP, id: "app-9", name: "My checklist", slug: "my-checklist", state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: /^Checklist/u }));
    expect(await screen.findByText(/Your app starts as a Checklist/u, {}, { timeout: 5000 })).toBeInTheDocument();

    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as {
      name: string;
      slug: string;
      team: string;
      files: { path: string; content_base64: string }[];
    };
    expect(body).toMatchObject({ name: "My checklist", slug: "my-checklist", team: "purchasing" });
    const files = new Map(body.files.map((f) => [f.path, decode(f.content_base64)]));
    // A complete, runnable bundle: the template's page and boot module, the vendored runtime and libraries, screens as JSON and module.
    expect([...files.keys()]).toEqual(expect.arrayContaining([SCREENS_PATH, SCREENS_MODULE, "papaia-studio.yaml", "index.html", "app.js", "app.css", ...REQUIRED_TEMPLATE_FILES]));
    expect([...files.keys()].some((p) => p.startsWith("fixtures/") || p === "README.md" || p === "boot.js")).toBe(false);
    expect(files.get("index.html")).toContain("<title>My checklist</title>");
    expect(files.get("app.js")).toContain('import screens from "./app.screens.js"');
    const screens = JSON.parse(present(files.get(SCREENS_PATH))) as Screens;
    // Starting points are neutral; only templates carry example content (M2).
    expect(screens).toEqual(fromRuntime(neutralScreens("checklist", { title: "My checklist", locale: "en" })));
    expect(files.get(SCREENS_MODULE)).toBe(screensModule(screens));
    const manifest = parse(present(files.get("papaia-studio.yaml"))) as { metadata: Record<string, unknown>; spec: { visibility: { reach: string }; permissions: { kind: string }[]; store: { tables: unknown[] } } };
    expect(manifest.metadata).toMatchObject({ slug: "my-checklist", name: "My checklist", team: "purchasing" });
    expect(manifest.spec.visibility.reach).toBe("private");
    expect(manifest.metadata).not.toHaveProperty("description");
    expect(manifest.metadata).not.toHaveProperty("purpose");
    expect(manifest.metadata["labels"]).toEqual(["blocks"]);
    const derived = deriveManifestSpec(neutralScreens("checklist", { title: "My checklist", locale: "en" }));
    expect(manifest.spec.permissions).toEqual(derived.permissions);
    expect(manifest.spec.store).toEqual(derived.store);
    expect(manifest.spec).not.toHaveProperty("media");
    expect(calls.some((c) => c.url.startsWith("/api/v1/apps/app-9/drafts/d-9/files"))).toBe(true);
  });

  it("creates a block app from a template with its example content and opens simple mode", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9", app_name: "Defect report" };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "POST /api/v1/apps": json({ ...APP, id: "app-9", name: "Defect report", state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    const gallery = present((await screen.findByRole("heading", { name: "Or take a ready-made template" })).closest("section"));
    await userEvent.click(within(gallery).getByRole("button", { name: /^Defect report/u }));
    expect(await screen.findByText(/Your app starts as a copy of the template “Defect report”/u, {}, { timeout: 5000 })).toBeInTheDocument();
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { name: string; files: { path: string; content_base64: string }[] };
    expect(body.name).toBe("Defect report");
    const screensFile = present(body.files.find((f) => f.path === SCREENS_PATH));
    expect(JSON.parse(decode(screensFile.content_base64))).toEqual(fromRuntime(starterScreens("form", { title: "Defect report", locale: "en" })));
    // No assistant call and no code mode for a template.
    expect(calls.some((c) => c.url === "/gw/v1/builder/screens")).toBe(false);
    expect(calls.some((c) => c.url.includes("mode=code"))).toBe(false);
  });

  it.each([
    ["Check a delivery note", "document", true],
    ["Check laboratory values", "lab", false],
    ["Check acceptance of mineral waste", "acceptance", false],
  ] as const)("creates %s, with the waste check only when it was chosen", async (name, kind, waste) => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9", app_name: name };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "POST /api/v1/apps": json({ ...APP, id: "app-9", name, state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    const gallery = present((await screen.findByRole("heading", { name: "Or take a ready-made template" })).closest("section"));
    if (waste) await userEvent.click(within(gallery).getByRole("checkbox", { name: "Also check for hazardous waste" }));
    await userEvent.click(within(gallery).getByRole("button", { name: new RegExp(`^${name}`, "u") }));
    expect(await screen.findByText(new RegExp(`copy of the template “${name}”`, "u"), {}, { timeout: 5000 })).toBeInTheDocument();
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { files: { path: string; content_base64: string }[] };
    const screensFile = present(body.files.find((f) => f.path === SCREENS_PATH));
    expect(JSON.parse(decode(screensFile.content_base64))).toEqual(fromRuntime(starterScreens(kind, { title: name, locale: "en", waste })));
  });

  it.each([
    ["Check a delivery note", "document", true],
    ["Voice notes", "notes", false],
  ] as const)("creates %s, with the booking proposal only when it was chosen (ADR-0114)", async (name, kind, booking) => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9", app_name: name };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "POST /api/v1/apps": json({ ...APP, id: "app-9", name, state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    const gallery = present((await screen.findByRole("heading", { name: "Or take a ready-made template" })).closest("section"));
    if (booking) await userEvent.click(within(gallery).getByRole("checkbox", { name: "Booking proposal as a file for the business system" }));
    await userEvent.click(within(gallery).getByRole("button", { name: new RegExp(`^${name}`, "u") }));
    expect(await screen.findByText(new RegExp(`copy of the template “${name}”`, "u"), {}, { timeout: 5000 })).toBeInTheDocument();
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { files: { path: string; content_base64: string }[] };
    const screensFile = present(body.files.find((f) => f.path === SCREENS_PATH));
    expect(JSON.parse(decode(screensFile.content_base64))).toEqual(fromRuntime(starterScreens(kind, { title: name, locale: "en", booking })));
  });

  it("falls back to a matching starter and says so when the assistant is not available", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9" };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "POST /api/v1/apps": json({ ...APP, id: "app-9", state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Describe your app/u }), "Daily checklist for the forklift inspection");
    await userEvent.click(screen.getByRole("button", { name: "Create app" }));
    expect(await screen.findByText(/The build helper is not available right now\. Your app starts with “Checklist”/u, {}, { timeout: 5000 })).toBeInTheDocument();
    const assistantCall = present(calls.find((c) => c.method === "POST" && c.url === "/gw/v1/builder/screens"));
    expect(assistantCall.body).toMatchObject({ description: "Daily checklist for the forklift inspection" });
    // The gateway rejects unknown fields; language and catalog come from the session.
    expect(Object.keys(assistantCall.body as object)).toEqual(["description"]);
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { name: string; slug: string };
    expect(body.name).toBe("Daily checklist for the forklift inspection");
    // Slugs are capped at 40 characters (manifest schema).
    expect(body.slug).toBe("daily-checklist-for-the-forklift-inspect");
  });

  it("says up front when no assistant is set up and builds from the fields the person names (M2)", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9" };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "GET /gw/v1/builder/status": { available: false },
        "POST /api/v1/apps": json({ ...APP, id: "app-9", state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    expect(await screen.findByText(/The build helper is not set up on this platform/u)).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: /Describe your app/u }), "Tool loans in the workshop");
    await userEvent.type(screen.getByRole("textbox", { name: /What is recorded/u }), "Device, Lent to, Return date");
    await userEvent.click(screen.getByRole("button", { name: "Create app" }));
    expect(await screen.findByText(/with the fields you named/u, {}, { timeout: 5000 })).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/gw/v1/builder/screens")).toBe(false);
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { files: { path: string; content_base64: string }[] };
    const screens = JSON.parse(decode(present(body.files.find((f) => f.path === SCREENS_PATH)).content_base64)) as Screens;
    expect(screens.tables?.[0]?.columns.map((c) => [c.label, c.type])).toEqual([["Device", "text"], ["Lent to", "text"], ["Return date", "date"]]);
    expect(JSON.stringify(screens)).toContain("Tool loans in the workshop");
    expect(JSON.stringify(screens)).not.toMatch(/defect|Hall 2|machine/iu);
  });

  it("says right away which named fields are personal and what using the app then needs (SK-3, SK-4)", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9" };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "GET /gw/v1/builder/status": { available: false },
        "POST /api/v1/apps": json({ ...APP, id: "app-9", state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /What is recorded/u }), "Name, Phone, Room, Arrival");
    expect(await screen.findByText(/^Personal: Name and Phone\. .*you need level Q3\./u)).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: /Describe your app/u }), "Visitor list");
    await userEvent.click(screen.getByRole("button", { name: "Create app" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url === "/api/v1/apps")).toBe(true);
    });
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { files: { path: string; content_base64: string }[] };
    const screens = JSON.parse(decode(present(body.files.find((f) => f.path === SCREENS_PATH)).content_base64)) as Screens;
    expect(screens.tables?.[0]?.columns.map((c) => [c.label, c.type, c.personal === true])).toEqual([["Name", "text", true], ["Phone", "text", true], ["Room", "text", false], ["Arrival", "datetime", false]]);
  });

  it("names a similar app once when its description only repeats its name (N7)", async () => {
    renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "GET /api/v1/apps/similar": {
          items: [
            { id: "a-8", slug: "besucher", name: "Besucher anmelden am empfang", description: "besucher anmelden am empfang", purpose: null, team: "office", tier: "G", score: 0.9, matched_terms: ["besucher"] },
            { id: "a-9", slug: "gaeste", name: "Gäste", description: "Wer heute kommt", purpose: null, team: "office", tier: "G", score: 0.5, matched_terms: ["besucher"] },
          ],
          legacy_tools: 0,
        },
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Describe your app/u }), "Besucher am Empfang anmelden");
    const alert = present((await screen.findByText("Similar apps already exist", {}, { timeout: 3000 })).closest<HTMLElement>(".alert"));
    const items = within(alert).getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual(["Besucher anmelden am empfang", "Gäste – Wer heute kommt"]);
  });

  it("lets the person edit the inferred name and shows apps with a similar purpose (M9)", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9" };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "GET /api/v1/apps/similar": { items: [{ id: "a-7", slug: "tool-loans", name: "Tool loans", description: "Who has which tool", purpose: null, team: "workshop", tier: "T", score: 0.9, matched_terms: ["tool"] }], legacy_tools: 0 },
        "POST /api/v1/apps": json({ ...APP, id: "app-9", state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Describe your app/u }), "I would like a list, where we track tool loans");
    const name = screen.getByRole("textbox", { name: /App name/u });
    expect(name).toHaveValue("Track tool loans");
    const similar = await screen.findByText("Similar apps already exist", {}, { timeout: 3000 });
    expect(within(present(similar.closest<HTMLElement>(".alert"))).getByRole("link", { name: "Tool loans" })).toHaveAttribute("href", "/a/tool-loans");
    await userEvent.clear(name);
    await userEvent.type(name, "Workshop tools");
    await userEvent.click(screen.getByRole("button", { name: "Create app" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url === "/api/v1/apps")).toBe(true);
    }, { timeout: 5000 });
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { name: string; slug: string };
    expect(body).toMatchObject({ name: "Workshop tools", slug: "workshop-tools" });
  });

  it("uses the assistant's screens when it answers", async () => {
    const created: Draft = { ...BLOCK_DRAFT, app_id: "app-9", id: "d-9" };
    const { calls } = renderApp("/build/new", {
      routes: {
        "GET /api/v1/builder/manifest-options": OPTIONS,
        "GET /api/v1/me": ME,
        "POST /gw/v1/builder/screens": { screens: SCREENS, summary: "A list of downtimes with a counter.", governance: null },
        "POST /api/v1/apps": json({ ...APP, id: "app-9", state: "draft" }, 201),
        ...workspaceRoutes(created),
      },
    });
    await userEvent.type(await screen.findByRole("textbox", { name: /Describe your app/u }), "Record machine downtimes");
    await userEvent.click(screen.getByRole("button", { name: "Create app" }));
    expect(await screen.findByText(/A list of downtimes with a counter\./u, {}, { timeout: 5000 })).toBeInTheDocument();
    const body = present(calls.find((c) => c.method === "POST" && c.url === "/api/v1/apps")).body as { files: { path: string; content_base64: string }[] };
    const screensFile = present(body.files.find((f) => f.path === SCREENS_PATH));
    // The amount is written as money from the start (N5); everything else is as answered.
    expect(JSON.parse(decode(screensFile.content_base64))).toEqual({ ...SCREENS, formats: { amount: { kind: "currency", unit: "EUR" } } });
  });
});

describe("simple workspace", () => {
  it("opens block apps in simple mode with canvas, outline, inspector and the traffic light", async () => {
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    expect(await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 })).toBeInTheDocument();
    expect(await screen.findByText("Ready to submit")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit the app" })).toBeEnabled();
    expect(screen.getByText("All changes saved")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("renders the real runtime below the page's headings and selects blocks without remounting", async () => {
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    const canvas = present(container.querySelector<HTMLElement>(".simple-canvas__app"));
    // headingOffset 3: below the "Preview" h2 the screen title is an h3, a level-1 heading block an h4.
    expect(await within(canvas).findByRole("heading", { level: 3, name: "Overview" })).toBeInTheDocument();
    expect(within(canvas).getByRole("heading", { level: CANVAS_HEADING_OFFSET + 1, name: "Downtimes" })).toBeInTheDocument();
    expect(canvas.querySelector("main")).toBeNull();
    const app = present(canvas.querySelector(".pb-app"));
    await userEvent.click(present(canvas.querySelector<HTMLElement>('[data-block-id="t1"]')));
    await waitFor(() => {
      expect(canvas.querySelector('[data-block-id="t1"]')?.classList.contains("pb-selected")).toBe(true);
    });
    expect(canvas.querySelector(".pb-app")).toBe(app);
    expect(await screen.findByRole("group", { name: "Settings of Table: All reports" })).toBeInTheDocument();
  });

  it("names canvas blocks like the outline, marks the selected one and keeps sample controls inert until tried out (A2, A3)", async () => {
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    const canvas = present(container.querySelector<HTMLElement>(".simple-canvas__app"));
    const frame = await within(canvas).findByRole("group", { name: /^Table: All reports\. /u });
    expect(frame).not.toHaveAttribute("aria-current");
    expect(within(canvas).queryByRole("group", { name: /\bt1\b|\(table\)/u })).toBeNull();
    await userEvent.click(frame);
    await waitFor(() => {
      expect(frame).toHaveAttribute("aria-current", "true");
    });
    expect(canvas.querySelector(".pb-block-body")).toHaveAttribute("inert");
    const tryOut = screen.getByRole("button", { name: "Try out" });
    await userEvent.click(tryOut);
    expect(tryOut).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => {
      expect(canvas.querySelector(".pb-block-body")).not.toHaveAttribute("inert");
    });
  });

  it("offers higher, lower or no rating for a key figure and starts costs without a rating", async () => {
    const costs: Screens = {
      ...SCREENS,
      tables: [{ name: "entries", label: "Entries", class: "internal", columns: [{ name: "title", label: "Title", type: "text", required: true }, { name: "material_kosten", label: "Materialkosten", type: "decimal" }] }],
      screens: [{ id: "main", title: "Overview", blocks: [{ id: "k1", type: "kpi", source: "entries", label: "Materialkosten", aggregate: "sum", field: "material_kosten", target: 1000 }] }],
    };
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, costs) });
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    const canvas = present(container.querySelector<HTMLElement>(".simple-canvas__app"));
    await userEvent.click(present(canvas.querySelector<HTMLElement>('[data-block-id="k1"]')));
    const better = await screen.findByRole("combobox", { name: "Better is" });
    expect(better).toHaveValue("neutral");
    expect(within(better).getAllByRole("option").map((o) => o.textContent)).toEqual(["a higher value", "a lower value", "no rating, only higher or lower"]);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("offers a plan beside the actual values and drops it where it no longer fits (usability review)", async () => {
    const plan: Screens = {
      ...SCREENS,
      tables: [{ name: "entries", label: "Entries", class: "internal", columns: [{ name: "title", label: "Title", type: "text", required: true }, { name: "kosten", label: "Kosten", type: "decimal" }, { name: "plan", label: "Plan", type: "decimal" }] }],
      screens: [{ id: "main", title: "Overview", blocks: [{ id: "c1", type: "chart", source: "entries", x: "title", y: "kosten", aggregate: "sum", plan: "plan" }] }],
    };
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, plan) });
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    await userEvent.click(present(present(container.querySelector<HTMLElement>(".simple-canvas__app")).querySelector<HTMLElement>('[data-block-id="c1"]')));
    expect(await screen.findByRole("combobox", { name: "Better is" })).toHaveValue("neutral");
    // The value column itself is no plan for itself.
    const planOptions = Array.from(screen.getByRole<HTMLSelectElement>("combobox", { name: "Plan beside it" }).options).map((o) => o.value);
    expect(planOptions).toContain("plan");
    expect(planOptions).not.toContain("kosten");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Calculation" }), "count");
    expect(screen.queryByRole("combobox", { name: "Better is" })).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Calculation" }), "sum");
    // The plan went with the count: nothing is left that the inspector could not remove.
    expect(screen.queryByRole("combobox", { name: "Better is" })).not.toBeInTheDocument();
  });

  it("takes the label of the column into account like the app does", async () => {
    const costs: Screens = {
      ...SCREENS,
      tables: [{ name: "entries", label: "Entries", class: "internal", columns: [{ name: "title", label: "Title", type: "text", required: true }, { name: "betrag", label: "Reisekosten", type: "decimal" }] }],
      screens: [{ id: "main", title: "Overview", blocks: [{ id: "k1", type: "kpi", source: "entries", label: "Sum", aggregate: "sum", field: "betrag", target: 1000 }] }],
    };
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, costs) });
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    await userEvent.click(present(present(container.querySelector<HTMLElement>(".simple-canvas__app")).querySelector<HTMLElement>('[data-block-id="k1"]')));
    expect(await screen.findByRole("combobox", { name: "Better is" })).toHaveValue("neutral");
  });

  it("proposes the class employee data for a table about staff (ADR-0122)", async () => {
    const leave: Screens = {
      ...SCREENS,
      tables: [{ name: "entries", label: "Entries", class: "internal", columns: [{ name: "title", label: "Title", type: "text", required: true }, { name: "urlaub_von", label: "Urlaub von", type: "date" }] }],
    };
    renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, leave) });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }, { timeout: 5000 }));
    expect(await screen.findByText(/sound like data about staff/u)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Class as employee data" }));
    expect(screen.getByRole("combobox", { name: "Protection level" })).toHaveValue("employee");
    expect(screen.queryByText(/sound like data about staff/u)).not.toBeInTheDocument();
  });

  it("refuses the reserved column name id with a plain message", async () => {
    const { calls } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const form = present(screen.getByText("New column in “Entries”").closest("form"));
    await userEvent.type(within(form).getByRole("textbox", { name: "Column name" }), "ID");
    await userEvent.click(within(form).getByRole("button", { name: "Add column" }));
    expect(await within(form).findByText(/“ID” cannot be used as a column name/u)).toBeInTheDocument();
    expect(screen.getByText("All changes saved")).toBeInTheDocument();
    expect(commits(calls)).toHaveLength(0);
  });

  it("adds a read-only function of a connected system and derives its tool permission (ADR-0070)", async () => {
    const options = {
      ...OPTIONS,
      connectors: [
        {
          name: "dms",
          auth_mode: "token_exchange",
          tools: [
            { name: "search_documents", description: "Search documents", data_class: "internal", max_access: "read", access: [], arguments: ["query"], input_schema: { properties: {}, required: [] } },
            { name: "delete_document", description: "Delete a document", data_class: "internal", max_access: "delete", access: [], arguments: [], input_schema: { properties: {}, required: [] } },
          ],
        },
      ],
    };
    const { calls, container } = renderApp("/build/app-1", { routes: { ...workspaceRoutes(), "GET /api/v1/builder/manifest-options": options } });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const section = present(screen.getByRole("heading", { name: "Connected systems" }).closest("section"));
    const select = within(section).getByRole("combobox", { name: "Add a function" });
    expect(within(select).queryByRole("option", { name: /delete_document/u })).toBeNull();
    await userEvent.selectOptions(select, "dms/search_documents");
    await userEvent.click(within(section).getByRole("button", { name: "Add" }));
    expect(await within(section).findByText("dms/search_documents")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await waitFor(() => {
      expect(commits(calls)).toHaveLength(1);
    }, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    const saved = JSON.parse(decode(present(present(commits(calls)[0]).changes.find((c) => c.path === SCREENS_PATH)).content_b64)) as Screens;
    expect(Object.values(saved.sources ?? {})).toContainEqual({ kind: "tool", connector: "dms", tool: "search_documents" });
  });

  it("does not offer the assistant box when no assistant is set up (M2)", async () => {
    renderApp("/build/app-1", { routes: { ...workspaceRoutes(), "GET /gw/v1/builder/status": { available: false } } });
    await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: "Change with the build helper" })).toBeNull();
    });
  });

  it("keeps technical settings and review tiers out of the settings tab (M6)", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(screen.getByRole("tab", { name: "Settings" }));
    expect(await screen.findByRole("textbox", { name: /^Name/u })).toBeInTheDocument();
    for (const technical of [/^Short name/u, /^Labels/u, /Purpose category/u, /Relevant for reporting/u, /Relevant for audits/u]) {
      expect(screen.queryByLabelText(technical)).toBeNull();
    }
    const panel = screen.getByRole("tabpanel");
    expect(panel.textContent).not.toMatch(/\btier [GTHK]\b|\bQ[0-4]\b|papaia-studio\.yaml|YAML/u);
    expect(within(panel).getByText(/Only you open the app/u)).toBeInTheDocument();
  });

  it("leads the missing-retention hint to the retention field, not into the code view (SK-8)", async () => {
    const routes = workspaceRoutes();
    routes["GET /api/v1/apps/app-1/drafts/d-1/publish-preview"] = {
      ...PREVIEW,
      check_report: { blocked: true, counts: { info: 0, warn: 0, block: 1 }, findings: [{ severity: "block", code: "manifest.retention_missing", file: "papaia-studio.yaml", line: null, message_key: "check.manifest.retention_missing", detail: null }] },
    };
    renderApp("/build/app-1", { routes });
    await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(screen.getByRole("tab", { name: "Settings" }));
    const hint = await screen.findByRole("button", { name: "Retention" });
    await userEvent.click(hint);
    expect(document.activeElement).toBe(document.querySelector("[data-manifest-path='metadata.retention_days'] input"));
    expect(document.activeElement).not.toBeNull();
    expect(screen.queryByRole("button", { name: "Simple mode" })).toBeNull();
  });

  it("shows the new name in the heading right after a rename", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(screen.getByRole("tab", { name: "Settings" }));
    const name = await screen.findByRole("textbox", { name: /^Name/u });
    await userEvent.clear(name);
    await userEvent.type(name, "Machine stops");
    await waitFor(() => {
      expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Machine stops");
    });
  });

  it("opens the submit dialog again after the fresh sign-in it asked for, at the step it left (GF-9)", async () => {
    window.localStorage.setItem("papaia-studio.submit.resume", JSON.stringify({ draftId: "d-1", step: "send", promote: true, at: Date.now() }));
    const routes = workspaceRoutes();
    routes["GET /api/v1/apps/app-1/drafts/d-1/publish-preview"] = {
      ...PREVIEW,
      check_report: { blocked: false, counts: { info: 0, warn: 0, block: 0 }, findings: [] },
      purpose_required: false,
      retention_required: false,
      data_sheet: { purpose: "Machine stops", retention_days: 30, data_classes: ["internal"], personal_data: false, reach: "private", audience_size: 1, llm_with_data: false, export_formats: [], egress_targets: [], sources: [] },
    };
    renderApp("/build/app-1", { routes });
    const dialog = await screen.findByRole("dialog", { name: "Submit the app" }, { timeout: 5000 });
    expect(await within(dialog).findByRole("button", { name: "Submit" })).toBeInTheDocument();
    expect(window.localStorage.getItem("papaia-studio.submit.resume")).toBeNull();
  });

  it("starts the submit dialog afresh when the kept place is for another draft or too old (GF-9)", async () => {
    window.localStorage.setItem("papaia-studio.submit.resume", JSON.stringify({ draftId: "d-1", step: "send", promote: true, at: Date.now() - 16 * 60 * 1000 }));
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    expect(screen.queryByRole("dialog", { name: "Submit the app" })).toBeNull();
  });

  it("keeps the code workspace reachable with ?mode=code", async () => {
    renderApp("/build/app-1?mode=code", { routes: workspaceRoutes() });
    expect(await screen.findByRole("button", { name: "Simple mode" })).toBeInTheDocument();
  });

  it("keeps the DOM order on phones and offers a link to the preview (A6)", async () => {
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    const jump = screen.getByRole("link", { name: "Go to the preview" });
    expect(jump).toHaveAttribute("href", "#simple-canvas");
    const workspace = present(container.querySelector(".simple-ws"));
    expect(workspace.firstElementChild).toBe(jump);
    expect(present(container.querySelector("#simple-canvas"))).toHaveClass("simple-ws__center");
    const css = readFileSync("src/features/builder/simple/simple.css", "utf8");
    expect(css).not.toMatch(/\.simple-ws__center \{ order:/u);
  });

  it("moves focus to the page heading when switching between simple and code mode (A1)", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    await userEvent.click(screen.getByRole("button", { name: "Code" }));
    const simple = await screen.findByRole("button", { name: "Simple mode" });
    await waitFor(() => {
      expect(document.activeElement?.tagName).toBe("H1");
    });
    await userEvent.click(simple);
    await screen.findByRole("heading", { level: 2, name: "Preview: Overview" }, { timeout: 5000 });
    await waitFor(() => {
      expect(document.activeElement?.tagName).toBe("H1");
    });
  });

  it("edits a block in the inspector and autosaves screens and the derived manifest in one commit", async () => {
    const { calls } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(within(outline).getByRole("button", { name: "Table: All reports" }));
    await userEvent.click(await screen.findByRole("switch", { name: /Allow download as CSV/u }));

    await waitFor(() => {
      expect(commits(calls)).toHaveLength(1);
    }, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    const commit = present(commits(calls)[0]);
    expect(commit).toMatchObject({ parent: "c2", source: "ui" });
    expect(commit.message).toMatch(/Table: Allow download as CSV changed/u);
    const byPath = new Map(commit.changes.map((c) => [c.path, decode(c.content_b64)]));
    expect([...byPath.keys()].sort()).toEqual(["app.screens.js", "app.screens.json", "papaia-studio.yaml"]);
    const saved = JSON.parse(present(byPath.get(SCREENS_PATH))) as Screens;
    expect(byPath.get(SCREENS_MODULE)).toBe(screensModule(saved));
    expect(saved.screens[0]?.blocks.find((b) => b.id === "t1")).toMatchObject({ export: true });
    const manifest = parse(present(byPath.get("papaia-studio.yaml"))) as { metadata: { name: string }; spec: { permissions: { kind: string }[] } };
    expect(manifest.metadata.name).toBe("Downtimes");
    expect(manifest.spec.permissions.map((p) => p.kind)).toEqual(expect.arrayContaining(["store", "export"]));
    expect(await screen.findByText("All changes saved")).toBeInTheDocument();
  });

  it("reorders blocks with the keyboard buttons and can undo it", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    const names = (): string[] => within(outline).getAllByRole("button", { name: /^(Heading|Key figure|Table):/u }).map((b) => b.textContent);
    expect(names()).toEqual([expect.stringMatching(/Downtimes/u), expect.stringMatching(/Open reports/u), expect.stringMatching(/All reports/u)]);
    await userEvent.click(within(outline).getByRole("button", { name: "Move Table: All reports up" }));
    expect(names()).toEqual([expect.stringMatching(/Downtimes/u), expect.stringMatching(/All reports/u), expect.stringMatching(/Open reports/u)]);
    expect(await screen.findByText("Table: All reports is now at position 2 of 3.")).toBeInTheDocument();
    const undo = screen.getByRole("button", { name: "Undo" });
    expect(undo).toHaveAttribute("aria-keyshortcuts", "Control+Z Meta+Z");
    await userEvent.click(undo);
    expect(names()).toEqual([expect.stringMatching(/Downtimes/u), expect.stringMatching(/Open reports/u), expect.stringMatching(/All reports/u)]);
    // Undo is announced with what it undid (B3).
    expect(await screen.findByText("Undone: Table moved")).toBeInTheDocument();
  });

  it("moves a block to another page with the keyboard (B12)", async () => {
    const twoPages: Screens = { ...SCREENS, screens: [...SCREENS.screens, { id: "second", title: "Details", blocks: [] }] };
    renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, twoPages) });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(within(outline).getByRole("button", { name: "Move Table: All reports to another page" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Details" }));
    const details = await screen.findByRole("list", { name: "Building blocks on “Details”" });
    expect(within(details).getByRole("button", { name: "Table: All reports" })).toBeInTheDocument();
    expect(within(outline).queryByRole("button", { name: "Table: All reports" })).toBeNull();
    expect(await screen.findByText("Table: All reports moved to the end of page “Details”.")).toBeInTheDocument();
  });

  it("stops saving and asks to reload when the draft changed elsewhere", async () => {
    const routes = { ...workspaceRoutes(), "POST /api/v1/apps/app-1/drafts/d-1/commits": json({ title: "parent is not head" }, 409) };
    renderApp("/build/app-1", { routes });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(within(outline).getByRole("button", { name: "Move Table: All reports up" }));
    expect(await screen.findByText(/Someone changed this app elsewhere/u, {}, { timeout: AUTOSAVE_DELAY_MS + 3000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });
});

describe("inline validation and the list of problems (M3)", () => {
  it("keeps the last valid column name while the field is empty and says so inline", async () => {
    const { calls } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const column = await screen.findByRole("listitem", { name: "Column Amount" });
    const name = within(column).getByRole("textbox", { name: /^Column name/u });
    await userEvent.clear(name);
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(within(column).getByText("Please fill this in. Until then, “Amount” stays in place.")).toBeInTheDocument();
    // The app keeps the valid name: nothing to save, nothing invalid, the light stays green.
    expect(screen.getByText("All changes saved")).toBeInTheDocument();
    expect(screen.getByText("Ready to submit")).toBeInTheDocument();
    await userEvent.type(name, "Cost");
    await waitFor(() => {
      expect(commits(calls)).toHaveLength(1);
    }, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    const saved = JSON.parse(decode(present(present(commits(calls)[0]).changes.find((c) => c.path === SCREENS_PATH)).content_b64)) as Screens;
    expect(saved.tables?.[0]?.columns.find((c) => c.name === "amount")?.label).toBe("Cost");
  });

  it("puts the field back when the person leaves it empty", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const name = within(await screen.findByRole("listitem", { name: "Column Amount" })).getByRole("textbox", { name: /^Column name/u });
    await userEvent.clear(name);
    await userEvent.tab();
    expect(name).toHaveValue("Amount");
    expect(name).not.toHaveAttribute("aria-invalid", "true");
  });

  it("lists what keeps the app from being saved, turns the light red and leads to the field", async () => {
    const { calls } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(within(outline).getByRole("button", { name: "Key figure: Open reports" }));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Calculation" }), "sum");
    const problems = await screen.findByRole("region", { name: "1 thing is still missing" });
    const link = within(problems).getByRole("button", { name: "Key figure: Open reports: “Value from column” is missing or does not fit" });
    expect(screen.getByText("1 thing missing")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit the app" })).toBeDisabled();
    expect(screen.getByText(/Not saved: something is still missing/u)).toBeInTheDocument();
    // Selecting something else, then the problem, leads back to the field.
    await userEvent.click(within(outline).getByRole("button", { name: "Table: All reports" }));
    await userEvent.click(link);
    const field = await screen.findByRole("combobox", { name: "Value from column" });
    await waitFor(() => {
      expect(field).toHaveFocus();
    });
    await userEvent.selectOptions(field, "amount");
    await waitFor(() => {
      expect(screen.queryByRole("region", { name: /still missing/u })).toBeNull();
    });
    await waitFor(() => {
      expect(commits(calls)).toHaveLength(1);
    }, { timeout: AUTOSAVE_DELAY_MS + 3000 });
  });

  it("maps validator paths to places in the workspace", async () => {
    const { screenProblems, targetOf } = await import("../../src/features/builder/simple/problems");
    expect(targetOf(SCREENS, "/screens/0/blocks/1/field")).toEqual({ kind: "block", screenId: "main", blockId: "k1", field: "field" });
    expect(targetOf(SCREENS, "/screens/0/blocks/2/columns/3/field")).toEqual({ kind: "block", screenId: "main", blockId: "t1", field: "columns", index: 3 });
    expect(targetOf(SCREENS, "/screens/0/title")).toEqual({ kind: "screen", screenId: "main", field: "title" });
    expect(targetOf(SCREENS, "/tables/0/columns/1/label")).toEqual({ kind: "table", table: "entries", column: "amount", field: "label" });
    expect(targetOf(SCREENS, "/tables/0/label")).toEqual({ kind: "table", table: "entries", field: "label" });
    expect(targetOf(SCREENS, "/sources/entries/table")).toEqual({ kind: "source", source: "entries" });
    expect(targetOf(SCREENS, "/screens/9/blocks/0")).toEqual({ kind: "app" });
    expect(screenProblems(SCREENS)).toEqual([]);
    const broken: Screens = { ...SCREENS, screens: [{ ...present(SCREENS.screens[0]), title: "", blocks: [{ id: "h1", type: "heading", text: "" }] }] };
    expect(screenProblems(broken).map((p) => p.target.kind)).toEqual(["screen", "block"]);
  });
});

describe("history, added blocks and new columns (M5, m1)", () => {
  it("lists saved steps after a reload, though only this session's steps can be undone", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    const history = await screen.findByText("Changes (2)", {}, { timeout: 5000 });
    await userEvent.click(history);
    const saved = screen.getByRole("list", { name: "Saved earlier" });
    expect(within(saved).getByText("Table: Title changed; Heading added")).toBeInTheDocument();
    expect(within(saved).getByText("App created")).toBeInTheDocument();
    expect(within(saved).queryByRole("button")).toBeNull();
    expect(screen.getByRole("link", { name: "Versions" })).toHaveAttribute("href", "/apps/app-1/versions");
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });

  it("keeps saved steps from before the editor opened and drops the platform's own entries", async () => {
    const { savedSteps } = await import("../../src/features/builder/simple/SimpleWorkspace");
    const items = [
      { sha: "c4", message: "newer, from this session", created_at: "2026-11-03T10:00:00Z" },
      { sha: "c3", message: "Heading added", created_at: "2026-11-02T10:00:00Z" },
      { sha: "c2", message: "Start draft main", created_at: "2026-11-01T11:00:00Z" },
      { sha: "c1", message: "Create app", created_at: "2026-11-01T10:00:00Z" },
    ];
    expect(savedSteps(items, "c3")).toEqual([
      { sha: "c3", at: "2026-11-02T10:00:00Z", label: "Heading added" },
      { sha: "c1", at: "2026-11-01T10:00:00Z", label: undefined },
    ]);
    expect(savedSteps(items, "unknown")).toEqual([]);
  });

  it("says a block was added, marks it as new and takes it back from the toast", async () => {
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(screen.getByRole("button", { name: "Add Form" }));
    const toasts = screen.getByRole("region", { name: "Notifications" });
    const toast = await within(toasts).findByText("Form: New entry added");
    expect(within(outline).getByRole("button", { name: "Form: New entry" })).toBeInTheDocument();
    expect(container.querySelector(".simple-outline__block--new")).not.toBeNull();
    await userEvent.click(within(present(toast.closest("li"))).getByRole("button", { name: "Undo" }));
    await waitFor(() => {
      expect(within(outline).queryByRole("button", { name: "Form: New entry" })).toBeNull();
    });
    // The step is gone as a whole, including the table the form had created.
    expect(screen.getByRole("button", { name: "Redo" })).toBeEnabled();
  });

  it("keeps each added block its own step, even when added quickly one after another", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(screen.getByRole("button", { name: "Add Heading" }));
    await userEvent.click(screen.getByRole("button", { name: "Add Heading" }));
    expect(within(outline).getAllByRole("button", { name: "Heading: New heading" })).toHaveLength(2);
    await userEvent.click(within(screen.getByRole("region", { name: "Status, undo and submit" })).getByRole("button", { name: "Undo" }));
    expect(within(outline).getAllByRole("button", { name: "Heading: New heading" })).toHaveLength(1);
  });

  it("three edits, undo three times, redo once: the state after the first edit (STU-10-A2)", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    const bar = screen.getByRole("region", { name: "Status, undo and submit" });
    // Accessible names of the blocks in order (the "new" marker is not part of the name).
    const names = (): string[] => {
      const seen: string[] = [];
      within(outline).getAllByRole("button", {
        name: (name) => {
          const block = /^(Heading|Key figure|Table): /u.test(name);
          if (block) seen.push(name);
          return block;
        },
      });
      return seen;
    };
    const start = names();
    await userEvent.click(screen.getByRole("button", { name: "Add Heading" }));
    const afterFirst = names();
    await userEvent.click(within(outline).getByRole("button", { name: "Move Table: All reports up" }));
    await userEvent.click(screen.getByRole("button", { name: "Add Heading" }));
    expect(names()).not.toEqual(afterFirst);
    for (let i = 0; i < 3; i += 1) await userEvent.click(within(bar).getByRole("button", { name: "Undo" }));
    expect(names()).toEqual(start);
    expect(within(bar).getByRole("button", { name: "Undo" })).toBeDisabled();
    await userEvent.click(within(bar).getByRole("button", { name: "Redo" }));
    expect(names()).toEqual(afterFirst);
    expect(afterFirst).not.toEqual(start);
    expect(within(bar).getByRole("button", { name: "Redo" })).toBeEnabled();
  });

  it("adds a new column to the forms that save into its table", () => {
    const withForm: Screens = { ...SCREENS, screens: [{ ...present(SCREENS.screens[0]), blocks: [{ id: "f1", type: "form", table: "entries", fields: [{ column: "title" }] }] }] };
    const next = addColumn(withForm, "entries", { name: "lent_to", label: "Lent to", type: "text" });
    expect(next.tables?.[0]?.columns.map((c) => c.name)).toEqual(["title", "amount", "lent_to"]);
    expect(next.screens[0]?.blocks[0]).toMatchObject({ fields: [{ column: "title" }, { column: "lent_to" }] });
    expect(validateScreens(next).ok).toBe(true);
    expect(addColumn(withForm, "missing", { name: "x", type: "text" })).toBe(withForm);
  });
});

describe("refused saves and personal data (B1)", () => {
  const refused = (): Record<string, unknown> => ({
    ...workspaceRoutes(),
    "POST /api/v1/apps/app-1/drafts/d-1/commits": json({ title: "denied", code: "qualification_required", reason_code: "qualification_required" }, 403),
  });

  it("shows a failed save in the bar that stays in view, next to undo and submit (M4)", async () => {
    renderApp("/build/app-1", { routes: refused() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    const bar = screen.getByRole("region", { name: "Status, undo and submit" });
    expect(within(bar).getByRole("button", { name: "Undo" })).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Submit the app" })).toBeInTheDocument();
    expect(within(bar).getByText("All changes saved")).toBeInTheDocument();
    await userEvent.click(within(outline).getByRole("button", { name: "Move Table: All reports up" }));
    const alert = await within(bar).findByText(/your qualification level is not high enough yet/u, {}, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    expect(alert.closest(".alert")).toHaveAttribute("role", "alert");
  });

  it("says why a save was refused, links to the qualification and keeps the other edits", async () => {
    const { calls } = renderApp("/build/app-1", { routes: refused() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(within(outline).getByRole("button", { name: "Move Table: All reports up" }));
    const alert = await screen.findByText(/your qualification level is not high enough yet/u, {}, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    const box = present(alert.closest<HTMLElement>(".alert"));
    expect(within(box).getByRole("link", { name: "Go to qualification" })).toHaveAttribute("href", "/qualification");
    expect(screen.getByText("Not saved: this change is not permitted for you")).toBeInTheDocument();
    // The edit is still on screen (nothing was thrown away).
    const names = within(outline).getAllByRole("button", { name: /^(Heading|Key figure|Table):/u }).map((b) => b.textContent);
    expect(names[1]).toMatch(/All reports/u);
    const before = commits(calls).length;
    await userEvent.click(within(box).getByRole("button", { name: /Take back only/u }));
    // Taking back the only unsaved step returns to the saved state: nothing left to save.
    expect(await screen.findByText("All changes saved")).toBeInTheDocument();
    expect(commits(calls).length).toBe(before);
  });

  it("holds navigation away while changes are not saved and lets the person choose", async () => {
    renderApp("/build/app-1", { routes: refused() });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Overview”" });
    await userEvent.click(within(outline).getByRole("button", { name: "Move Table: All reports up" }));
    await screen.findByText("Not saved: this change is not permitted for you", {}, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    await userEvent.click(present(within(screen.getByRole("main")).getAllByRole("link", { name: "My apps" })[0]));
    const dialog = await screen.findByRole("dialog", { name: "Changes not saved yet" });
    // Saving fails again: the dialog says so and keeps the person here.
    await userEvent.click(within(dialog).getByRole("button", { name: "Save and leave" }));
    expect(await within(dialog).findByText(/Saving is not possible/u)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog", { name: "Changes not saved yet" })).toBeNull();
    expect(screen.getByRole("list", { name: "Building blocks on “Overview”" })).toBeInTheDocument();
    // Leaving without saving goes on to the requested page.
    await userEvent.click(present(within(screen.getByRole("main")).getAllByRole("link", { name: "My apps" })[0]));
    await userEvent.click(within(await screen.findByRole("dialog", { name: "Changes not saved yet" })).getByRole("button", { name: "Leave without saving" }));
    expect(await screen.findByRole("heading", { level: 1, name: "My apps" })).toBeInTheDocument();
  });

  it("classifies refusals from the server and leaves other errors alone", async () => {
    const { ApiError } = await import("../../src/api/http");
    const { saveRefusalOf } = await import("../../src/features/builder/shareText");
    const tr = { t: (key: string) => key, core: () => "errors.generic" } as unknown as Parameters<typeof saveRefusalOf>[0];
    expect(saveRefusalOf(tr, new ApiError(403, { reason_code: "qualification_required" }))).toMatchObject({ action: "qualification", text: "simple.save.refusedQualification" });
    expect(saveRefusalOf(tr, new ApiError(403, { reason_code: "qualification_expired" }))).toMatchObject({ action: "qualification", text: "simple.save.refusedExpired" });
    expect(saveRefusalOf(tr, new ApiError(403, { reason_code: "something_new" }))).toMatchObject({ action: "none", text: "simple.save.refusedOther" });
    expect(saveRefusalOf(tr, new ApiError(500, { reason_code: "qualification_required" }))).toBeUndefined();
    expect(saveRefusalOf(tr, new ApiError(409, {}))).toBeUndefined();
    expect(saveRefusalOf(tr, new Error("offline"))).toBeUndefined();
  });

  it("lets a team builder mark a personal column in a private draft and says what sharing needs", async () => {
    renderApp("/build/app-1", { routes: workspaceRoutes() });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const boxes = await screen.findAllByRole("checkbox", { name: "Personal data" });
    expect(boxes[0]).toBeEnabled();
    // The consequence is said once a column is marked, and it matches the server's rule (SK-3).
    expect(screen.queryByText(/To use the app, even only for yourself/u)).toBeNull();
    await userEvent.click(present(boxes[0]));
    expect((await screen.findAllByText(/You can add personal columns to the draft\. To use the app, even only for yourself, you need level Q3\./u)).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: "View qualification" })[0]).toHaveAttribute("href", "/qualification");
  });

  it("suggests marking a column that names people, and never marks or unmarks by itself (SK-4)", async () => {
    const screens: Screens = { ...SCREENS, tables: [{ ...present(SCREENS.tables?.[0]), columns: [{ name: "visitor", label: "Name Besucher", type: "text" }, { name: "amount", label: "Amount", type: "decimal" }] }] };
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, screens) });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const boxes = await screen.findAllByRole("checkbox", { name: "Personal data" });
    expect(boxes[0]).not.toBeChecked();
    expect(screen.getAllByText("This sounds like data about people.")).toHaveLength(1);
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Mark as personal" }));
    expect((await screen.findAllByRole("checkbox", { name: "Personal data" }))[0]).toBeChecked();
    expect(screen.queryByText("This sounds like data about people.")).toBeNull();
  });

  it("asks for a reason before a column stops being personal and saves it as a declaration (N1)", async () => {
    const screens: Screens = { ...SCREENS, tables: [{ ...present(SCREENS.tables?.[0]), columns: [{ name: "visitor", label: "Name Besucher", type: "text", personal: true }, { name: "amount", label: "Amount", type: "decimal" }] }] };
    const { calls, container } = renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, screens) });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    // The table counts as personal while a column is, and nothing below it can be chosen (N2).
    const level = screen.getByRole("combobox", { name: /Protection level/u });
    expect(level).toHaveValue("personal");
    expect(within(level).getByRole("option", { name: "Internal" })).toBeDisabled();
    const box = present((await screen.findAllByRole("checkbox", { name: "Personal data" }))[0]);
    await userEvent.click(box);
    let dialog = await screen.findByRole("dialog", { name: "“Name Besucher” is not personal data?" });
    expect(within(dialog).getByText(/Without the mark the column counts as “Internal”/u)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    // Cancelling keeps the mark.
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(box).toBeChecked();
    await userEvent.click(box);
    dialog = await screen.findByRole("dialog", { name: "“Name Besucher” is not personal data?" });
    // A reason is needed.
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove with reason" }));
    expect(within(dialog).getByText("Please give a reason of at least 10 characters.")).toBeInTheDocument();
    expect(box).toBeChecked();
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Reason/u }), "Only the name of the meeting room");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove with reason" }));
    expect((await screen.findAllByRole("checkbox", { name: "Personal data" }))[0]).not.toBeChecked();
    expect(screen.getByText("Declared not personal: “Only the name of the meeting room”")).toBeInTheDocument();
    expect(screen.queryByText("This sounds like data about people.")).toBeNull();
    await waitFor(() => {
      expect(commits(calls).length).toBeGreaterThan(0);
    }, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    const last = present(commits(calls).at(-1));
    const saved = JSON.parse(decode(present(last.changes.find((c) => c.path === SCREENS_PATH)).content_b64)) as Screens;
    expect(saved.tables?.[0]?.columns[0]).toMatchObject({ name: "visitor", notPersonal: "Only the name of the meeting room" });
    expect(saved.tables?.[0]?.columns[0]?.personal).toBeUndefined();
    // The manifest carries the declaration for reviewers and the trail.
    const manifest = parse(decode(present(last.changes.find((c) => c.path === "papaia-studio.yaml")).content_b64)) as { spec: { store: { tables: { columns: Record<string, unknown>[] }[] } } };
    expect(manifest.spec.store.tables[0]?.columns[0]).toEqual({ name: "visitor", type: "text", not_personal: "Only the name of the meeting room" });
  });

  it("marks a new or renamed column that names people as personal by itself, in one step (N1)", async () => {
    const { container } = renderApp("/build/app-1", { routes: workspaceRoutes() });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const form = present(screen.getByText("New column in “Entries”").closest("form"));
    await userEvent.type(within(form).getByRole("textbox", { name: /Column name/u }), "Telefon");
    await userEvent.click(within(form).getByRole("button", { name: "Add column" }));
    const row = await screen.findByRole("listitem", { name: "Column Telefon" });
    expect(within(row).getByRole("checkbox", { name: "Personal data" })).toBeChecked();
    // Renaming "Title" to a name of a person marks it once the name is typed.
    const title = within(screen.getByRole("listitem", { name: "Column Title" })).getByRole("textbox", { name: /Column name/u });
    await userEvent.clear(title);
    await userEvent.type(title, "Vorname");
    await userEvent.tab();
    expect(within(await screen.findByRole("listitem", { name: "Column Vorname" })).getByRole("checkbox", { name: "Personal data" })).toBeChecked();
    expect(screen.getByRole("combobox", { name: /Protection level/u })).toHaveValue("personal");
    expect(await axe(container)).toHaveNoViolations();
    // Undo takes back the mark only together with the last key of the new name.
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(within(await screen.findByRole("listitem", { name: "Column Vornam" })).getByRole("checkbox", { name: "Personal data" })).not.toBeChecked();
  });

  it("asks for a reason before a personal table goes below personal (N1)", async () => {
    const screens: Screens = { ...SCREENS, tables: [{ ...present(SCREENS.tables?.[0]), class: "personal" }] };
    const { calls } = renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, screens) });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const level = screen.getByRole("combobox", { name: /Protection level/u });
    await userEvent.selectOptions(level, "internal");
    let dialog = await screen.findByRole("dialog", { name: "Classify “Entries” below “Personal”?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(level).toHaveValue("personal");
    await userEvent.selectOptions(level, "internal");
    dialog = await screen.findByRole("dialog", { name: "Classify “Entries” below “Personal”?" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Reason/u }), "Only machine numbers and amounts");
    await userEvent.click(within(dialog).getByRole("button", { name: "Classify with reason" }));
    expect(await screen.findByText("Declared not personal: “Only machine numbers and amounts”")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: /Protection level/u })).toHaveValue("internal");
    await waitFor(() => {
      expect(commits(calls).length).toBeGreaterThan(0);
    }, { timeout: AUTOSAVE_DELAY_MS + 3000 });
    const saved = JSON.parse(decode(present(present(commits(calls).at(-1)).changes.find((c) => c.path === SCREENS_PATH)).content_b64)) as Screens;
    expect(saved.tables?.[0]).toMatchObject({ class: "internal", notPersonal: "Only machine numbers and amounts" });
  });

  it("keeps the app from being submitted while a column that names people is undecided (N1)", async () => {
    const screens: Screens = { ...SCREENS, tables: [{ ...present(SCREENS.tables?.[0]), columns: [{ name: "visitor", label: "Name Besucher", type: "text" }, { name: "amount", label: "Amount", type: "decimal" }] }] };
    renderApp("/build/app-1", { routes: workspaceRoutes(BLOCK_DRAFT, screens) });
    const bar = await screen.findByRole("region", { name: "Status, undo and submit" });
    expect(await within(bar).findByText(/The column “Name Besucher” sounds like data about people\./u)).toBeInTheDocument();
    expect(within(bar).getByRole("button", { name: "Submit the app" })).toBeDisabled();
    // The way out without the mark: a declaration with a reason.
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    await userEvent.click(screen.getByRole("button", { name: "Not personal? Give a reason" }));
    const dialog = await screen.findByRole("dialog", { name: "“Name Besucher” is not personal data?" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Reason/u }), "Only the name of the meeting room");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove with reason" }));
    expect(await screen.findByText("Declared not personal: “Only the name of the meeting room”")).toBeInTheDocument();
    expect(within(bar).queryByText(/sounds like data about people/u)).toBeNull();
  });

  it("lets an author below the level declare a column that names people in a shared app, where the mark is locked (N1)", async () => {
    const shared = MANIFEST.replace("reach: private", "reach: team\n    groups: [purchasing]");
    const screens: Screens = { ...SCREENS, tables: [{ ...present(SCREENS.tables?.[0]), columns: [{ name: "visitor", label: "Name Besucher", type: "text" }, { name: "amount", label: "Amount", type: "decimal" }] }] };
    const routes = workspaceRoutes(BLOCK_DRAFT, screens);
    routes["GET /api/v1/apps/app-1/drafts/d-1/files"] = (req: Recorded) => {
      const path = new URL(req.url, "http://x").searchParams.get("path");
      return json({ path, content: path === SCREENS_PATH ? serialiseScreens(screens) : shared, head_commit_id: "c2" });
    };
    const { container } = renderApp("/build/app-1", { routes });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    expect((await screen.findAllByRole("checkbox", { name: "Personal data" }))[0]).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Mark as personal" })).toBeNull();
    expect(screen.getByRole("button", { name: "Not personal? Give a reason" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("does not offer the mark in a shared app below the level, but still allows removing it", async () => {
    const shared = MANIFEST.replace("reach: private", "reach: team\n    groups: [purchasing]");
    const screens: Screens = { ...SCREENS, tables: [{ ...present(SCREENS.tables?.[0]), columns: [{ name: "title", label: "Title", type: "text", personal: true }, { name: "amount", label: "Amount", type: "decimal" }] }] };
    const routes = workspaceRoutes(BLOCK_DRAFT, screens);
    routes["GET /api/v1/apps/app-1/drafts/d-1/files"] = (req: Recorded) => {
      const path = new URL(req.url, "http://x").searchParams.get("path");
      return json({ path, content: path === SCREENS_PATH ? serialiseScreens(screens) : shared, head_commit_id: "c2" });
    };
    renderApp("/build/app-1", { routes });
    await userEvent.click(await screen.findByRole("tab", { name: "Data" }));
    const boxes = await screen.findAllByRole("checkbox", { name: "Personal data" });
    expect(boxes[0]).toBeChecked();
    expect(boxes[0]).toBeEnabled();
    expect(boxes[1]).toBeDisabled();
    expect(screen.getAllByText(/This app is shared with others\. Only authors with level Q3 can add personal columns here\./u).length).toBeGreaterThan(0);
  });
});

describe("simple builder helpers", () => {
  it("chooses a starter from keywords and infers name and slug", () => {
    expect(chooseStarter("Tägliche Checkliste für den Stapler")).toMatchObject({ kind: "checklist", matched: true });
    expect(chooseStarter("Kennzahlen der Produktion als Dashboard")).toMatchObject({ kind: "dashboard", matched: true });
    // The purpose wins over a feature: capturing with a weekly evaluation is a form.
    expect(chooseStarter("Stillstände an Maschinen erfassen mit Wochenauswertung")).toMatchObject({ kind: "form", matched: true });
    expect(chooseStarter("Wochenauswertung der Stillstände")).toMatchObject({ kind: "dashboard", matched: true });
    expect(chooseStarter("something entirely different")).toMatchObject({ kind: "form", matched: false });
    expect(nameFrom("record machine downtimes, with a photo")).toBe("Record machine downtimes");
    // What people say before the name is not the name (M9).
    expect(nameFrom("Ich möchte eine Liste, wo wir Werkzeugausleihen erfassen")).toBe("Werkzeugausleihen erfassen");
    expect(nameFrom("Ich brauche eine Urlaubsliste für das Team")).toBe("Urlaubsliste für das Team");
    expect(nameFrom("I would like a list, where we track tool loans")).toBe("Track tool loans");
    expect(nameFrom("An app to record visitor badges")).toBe("Record visitor badges");
    expect(nameFrom("Liste")).toBe("Liste");
    expect(nameFrom("  ")).toBe("");
    expect(fieldsFrom("Gerät, Ausgeliehen von; Rückgabe am\nMenge, Notiz, Foto, Preis, gerät")).toEqual([
      { label: "Gerät", type: "text" },
      { label: "Ausgeliehen von", type: "text", personal: true },
      { label: "Rückgabe am", type: "date" },
      { label: "Menge", type: "integer" },
      { label: "Notiz", type: "longtext" },
      { label: "Foto", type: "photo" },
      { label: "Preis", type: "decimal" },
    ]);
    // The words of the number formats count here as well.
    expect(fieldsFrom("Umsatz, Stunden, Krankheitstage, Gewicht (kg), Saldo, Anteil, Kundennummer, Kunde, Monat, Wochentage, Mitarbeiter").map((f) => f.type)).toEqual([
      "decimal", "decimal", "decimal", "decimal", "decimal", "decimal", "text", "text", "date", "text", "text",
    ]);
    // Whole words and compound endings, not any part of a word (SK-10, CT-1).
    const types = (text: string): (string | undefined)[] => fieldsFrom(text).map((f) => f.type);
    expect(types("Urlaub von, Urlaub bis, Gültig ab, Uhrzeit Ankunft, Abfahrt, Genehmigt, Genehmigt am, Ausweis abgegeben?, Vorhanden")).toEqual([
      "date", "date", "date", "datetime", "datetime", "boolean", "date", "boolean", "boolean",
    ]);
    expect(types("Kostenstelle, Kostenart, Kosten, Plan, Ist, Soll, Budget, Ergebnis, Prüfergebnis, Monat, Stichtag, Postleitzahl, Kundennummer")).toEqual([
      "text", "text", "decimal", "decimal", "decimal", "decimal", "decimal", "decimal", "text", "date", "date", "text", "text",
    ]);
    // Counted days are whole numbers; order intake is an amount (N5).
    expect(types("Anzahl Tage, Auftragseingang, Personalkosten, Umsatz")).toEqual(["integer", "decimal", "decimal", "decimal"]);
    // People are personal data; things with a name are not (SK-4).
    const personal = (text: string): string[] => fieldsFrom(text).filter((f) => f.personal === true).map((f) => f.label);
    expect(personal("Name, Vorname, Nachname, Name Besucher, Mitarbeiter, Telefon, E-Mail, Geburtsdatum, Adresse, Genehmigt von, Vertretung")).toEqual([
      "Name", "Vorname", "Nachname", "Name Besucher", "Mitarbeiter", "Telefon", "E-Mail", "Geburtsdatum", "Adresse", "Genehmigt von", "Vertretung",
    ]);
    expect(personal("Gerätename, Dateiname, Firmenname, Anzahl Besucher, Raum, Uhrzeit, Kostenstelle")).toEqual([]);
    expect(fieldsFrom("Genehmigt von")[0]?.type).toBe("text");
    expect(uniqueSlug("Purchase requests", ["purchase-requests", "purchase-requests-2"])).toBe("purchase-requests-3");
    expect(randomSlug("Mein Dashboard", () => 0)).toBe("mein-dashboard-aaaaa");
    expect(randomSlug("x".repeat(60)).length).toBeLessThanOrEqual(40);
    // "ist" in a sentence is not an actual figure (CT-1).
    expect(types("Was ist passiert, Plan Kosten, Ist-Wert")).toEqual(["text", "decimal", "decimal"]);
  });

  it("derives permissions and store from the screens and keeps the rest of the manifest", () => {
    const text = present(syncManifest(MANIFEST, SCREENS));
    const manifest = parse(text) as { metadata: { slug: string }; spec: { sdk: string; permissions: { kind: string; tables?: string[] }[]; store: { tables: { name: string }[] } } };
    expect(manifest.metadata.slug).toBe("downtimes");
    expect(manifest.spec.sdk).toBe("^0.2");
    expect(manifest.spec.permissions).toEqual(derivedSpec(SCREENS).permissions);
    expect(manifest.spec.store.tables.map((t) => t.name)).toEqual(["entries"]);
    expect(syncManifest("metadata: [unclosed", SCREENS)).toBeUndefined();
  });

  it("builds the new app's files from the template and refuses an incomplete template", () => {
    const key = (p: string): string => `${TEMPLATE_KEY}${p}`;
    const manifest = "# Example comment\napiVersion: papaia-studio/v1\nkind: App\nmetadata:\n  slug: block-app\n  name: Defect report\n  description: Example.\n  team: example-team\n  purpose: Example purpose\n  labels: [template]\nspec:\n  runtime: static\n  entry: index.html\n  visibility:\n    reach: private\n  permissions: []\n";
    const bundle = Object.fromEntries([...REQUIRED_TEMPLATE_FILES, "README.md", "fixtures/gateway.json", SCREENS_PATH].map((p) => [key(p), p === "index.html" ? '<html lang="de"><title>Mängelmeldung</title>' : p]));
    expect(() => templateFiles(bundle)).toThrow(BlockTemplateIncompleteError);
    const template = templateFiles({ ...bundle, [key("papaia-studio.yaml")]: manifest });
    expect(template.has("README.md") || template.has("fixtures/gateway.json") || template.has(SCREENS_PATH)).toBe(false);
    const screens = fromRuntime(starterScreens("form", { title: "Defects", locale: "de" }));
    const files = new Map(blockAppFiles(template, screens, { slug: "defects", name: "Defects <1>", team: "t", description: "" }, "en").map((f) => [f.path, decode(f.content_base64)]));
    expect(files.get("index.html")).toBe('<html lang="en"><title>Defects &#60;1&#62;</title>');
    expect(files.get(SCREENS_MODULE)).toBe(screensModule(screens));
    const text = present(adaptManifest(manifest, screens, { slug: "defects", name: "Defects", team: "t", description: "Record defects" }));
    expect(text).not.toContain("Example comment");
    const parsed = parse(text) as { metadata: Record<string, unknown>; spec: { permissions: { kind: string }[] } };
    expect(parsed.metadata).toMatchObject({ slug: "defects", name: "Defects", team: "t", description: "Record defects", purpose: "Record defects", labels: ["blocks"] });
    // Photo capture is a media permission, never spec.media.
    expect(parsed.spec.permissions).toContainEqual({ kind: "media", capture: ["photo"], class: "internal" });
    expect(parsed.spec).not.toHaveProperty("media");
  });

  it("never names a column id and shows custom blocks as a labelled placeholder", () => {
    const table = { name: "t", columns: [{ name: "title", type: "text" as const }] };
    expect(newColumn(table, "ID", "text").name).toBe("id_2");
    const withCustom: Screens = { ...SCREENS, screens: [{ id: "main", title: "Main", blocks: [{ id: "map", type: "custom", module: "custom/map.js" }] }] };
    const modules = placeholderModules(withCustom, (m) => `Custom code ${m}`);
    const element = document.createElement("div");
    const fn = modules["custom/map.js"];
    expect(typeof fn).toBe("function");
    (fn as (e: HTMLElement) => void)(element);
    expect(element.textContent).toBe("Custom code custom/map.js");
  });

  it("checks against the real validator: JSON Pointer paths, reserved id, one view with one set of params", () => {
    const reserved = { ...SCREENS, tables: [{ ...present(SCREENS.tables?.[0]), columns: [{ name: "id", type: "text" }] }] };
    const r1 = validateScreens(reserved);
    expect(r1.ok).toBe(false);
    if (!r1.ok) expect(r1.errors.map((e) => e.path)).toContain("/tables/0/columns/0/name");
    const twoParams = {
      version: 1,
      sources: { a: { kind: "view", view: "kpis", params: { site: { value: "A" } } }, b: { kind: "view", view: "kpis", params: { site: { value: "B" } } } },
      screens: [{ id: "main", title: "M", blocks: [{ id: "k1", type: "kpi", source: "a", label: "A" }, { id: "k2", type: "kpi", source: "b", label: "B" }] }],
    };
    expect(validateScreens(twoParams).ok).toBe(false);
  });

  it("derives one read tool permission from blocks on tool sources", () => {
    const withTool = ensureToolSource(SCREENS, "dms", "search_documents");
    expect(ensureToolSource(withTool.screens, "dms", "search_documents").id).toBe(withTool.id);
    const first = present(withTool.screens.screens[0]);
    const screens: Screens = {
      ...withTool.screens,
      screens: [{ ...first, blocks: [...first.blocks, { id: "docs", type: "documents", source: withTool.id, titleField: "title", searchArg: "query" }] }],
    };
    expect(validateScreens(screens).ok).toBe(true);
    expect(derivedSpec(screens).permissions).toContainEqual({ kind: "tool", connector: "dms", tools: ["search_documents"] });
    expect(derivedSpec(withTool.screens).permissions.some((p) => (p as { kind?: string }).kind === "tool")).toBe(false);
  });

  it("adds and moves blocks", () => {
    const texts = { heading: "H", text: "T", kpi: "K", chart: "C", table: "Tb", form: "F", checklist: "Cl", item: "I", entries: "E", submit: "S", status: "St", statusGood: "Good", statusOther: "Other", statusHigh: "High", accepted: "Accepted", done: "Done" };
    const added = addBlock(SCREENS, "main", "form", texts, 1);
    expect(added.screens.screens[0]?.blocks[1]).toMatchObject({ id: added.id, type: "form", table: "entries" });
    // A new chart groups by a choice column, not by the first (free text) column.
    const withChoice: Screens = { ...SCREENS, tables: [{ name: "entries", label: "Entries", class: "internal", columns: [{ name: "title", label: "Title", type: "text" }, { name: "area", label: "Area", type: "choice", options: ["A", "B"] }] }] };
    const chart = addBlock(withChoice, "main", "chart", texts, 1);
    expect(chart.screens.screens[0]?.blocks[1]).toMatchObject({ type: "chart", x: "area", aggregate: "count" });
    const moved = moveBlock(SCREENS, "t1", 0);
    expect(moved.screens[0]?.blocks.map((b) => b.id)).toEqual(["t1", "h1", "k1"]);
  });

  it("puts a new app into the author's department, not into a technical group", () => {
    const options = { teams: [{ name: "papaia-studio-q3", display_name: "papaia-studio-q3" }, { name: "purchasing", display_name: "purchasing" }] } as unknown as Parameters<typeof defaultTeam>[0];
    expect(defaultTeam(options, ["papaia-studio-q3", "purchasing"], "purchasing")).toBe("purchasing");
    expect(defaultTeam(options, undefined, null)).toBe("papaia-studio-q3");
    expect(defaultTeam(undefined, ["papaia-studio-q3", "purchasing"], "purchasing")).toBe("purchasing");
    expect(defaultTeam(undefined, ["x"], "sales")).toBe("x");
  });

  it("shows a waiting submission instead of the submit button and lets the owner withdraw it", async () => {
    const pending = {
      id: "r-7", app_id: "app-1", number: 1, status: "pending_review", commit_sha: "c2", created_at: "2026-11-18T09:00:00Z",
      promoted_at: null, reviewed: false, sampled: false, risk: "H", tier: "H", data_class: "internal", digest: "d", approved_scopes: [],
      diff: [{ kind: "visibility", op: "changed", subject: "reach", tier: "H", before: "private", after: "team" }],
    };
    let withdrawn = false;
    const routes = {
      ...workspaceRoutes(),
      "GET /api/v1/apps/app-1/releases": () => json({ items: withdrawn ? [{ ...pending, status: "withdrawn" }] : [pending], next_page_token: null }),
      "POST /api/v1/apps/app-1/releases/r-7:withdraw": () => {
        withdrawn = true;
        return json({ ...pending, status: "withdrawn" });
      },
    };
    const { calls } = renderApp("/build/app-1", { routes });
    expect(await screen.findByText(/^Submitted on .+, waiting for approval$/u, undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText("Then usable by: your team")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Submit the app" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Withdraw submission" }));
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/releases/r-7:withdraw"))).toBe(true);
    expect(await screen.findByRole("button", { name: "Submit the app" })).toBeInTheDocument();
  });
});

describe("outline names", () => {
  it("shows full block names: long names wrap instead of being cut off", () => {
    const css = readFileSync(join(process.cwd(), "src/features/builder/simple/simple.css"), "utf8");
    const rule = /\.simple-outline__block-name span \{([^}]*)\}/u.exec(css)?.[1] ?? "";
    expect(rule).toContain("white-space: normal");
    expect(rule).not.toMatch(/ellipsis|nowrap/u);
  });
});
