/**
 * Handover from papaia Data (S-15): the landing page creates the private
 * draft only after Data confirmed the analysis for the person, shows
 * `STUDIO-DATA-003` with the way back when Data refuses, and the builder
 * names the origin and keeps the metric bindings read-only.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Draft } from "../../src/api/types";
import { REQUIRED_TEMPLATE_FILES } from "../../src/features/builder/simple/bundle";
import { SCREENS_PATH, type Screens, serialiseScreens } from "../../src/features/builder/simple/model";
import { safeReturnUrl } from "../../src/features/handover/DataOrigin";
import { draftPath } from "../../src/features/handover/HandoverPage";
import { axe, json, type Recorded, renderApp } from "../utils";

const TEMPLATE_KEY = "../../../../../../templates/block-app/";
vi.mock("../../src/features/builder/templateBundles/block-app", async (importOriginal) => {
  const real = (await importOriginal<{ default: Record<string, string> }>()).default;
  const vendored = Object.fromEntries(REQUIRED_TEMPLATE_FILES.filter((p) => p.startsWith("vendor/")).map((p) => [`${TEMPLATE_KEY}${p}`, `// ${p}\n`]));
  return { default: { ...vendored, ...real } };
});

const HANDOVER = "0b9d6f43-2c61-4c3e-9a51-d8e7a0f1c2b3";
const DRAFT_ID = "5d0c2f7a-8e41-4b9a-a6c3-2f1e0d9b8a77";
const RETURN = "https://data.example.com/analyses/nach-region/versions/3";
const FROM = "data:analysis:nach-region~3";
const BANNER = {
  title: "Auftragswert nach Region",
  dataset: { id: "auftraege", version: 2 },
  analysis: { id: "nach-region", version: 3 },
  metrics: 1,
  return_url: RETURN,
  from: FROM,
};
const SCREENS: Screens = {
  version: 1,
  sources: {
    m1: { kind: "data", metric: { id: "auftragswert", version: 1 }, dimensions: ["region"] },
    m2: { kind: "data", metric: { id: "auftragswert", version: 1 } },
  },
  screens: [
    {
      id: "main",
      title: "Auftragswert nach Region",
      blocks: [
        { id: "b1", type: "chart", source: "m1", title: "auftragswert", chart: "bar", x: "region" },
        { id: "b2", type: "kpi", source: "m2", label: "auftragswert" },
      ],
    },
  ],
};
const ME = { sub: "u-anna", tenant: "default", roles: [], groups: ["vertrieb"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } };
const OPTIONS = {
  author: { level: "Q2", state: "active", attribute_names: [] },
  teams: [{ name: "vertrieb", display_name: "Vertrieb" }],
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
const APP_OUT = {
  id: DRAFT_ID,
  slug: "auftragswert-nach-region",
  name: "Auftragswert nach Region",
  team: "vertrieb",
  description: "",
  reach: "private",
  status: "draft",
  owner: "u-anna",
  created_at: "2026-11-23T10:00:00Z",
  updated_at: "2026-11-23T10:00:00Z",
};

function decode(b64: string): string {
  return new TextDecoder().decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));
}

function landingRoutes(open: unknown): Record<string, unknown> {
  return {
    "GET /api/v1/me": ME,
    "GET /api/v1/builder/manifest-options": OPTIONS,
    [`POST /gw/v1/handovers/${HANDOVER}:open`]: open,
    [`POST /api/v1/handovers/${HANDOVER}:draft`]: json(APP_OUT, 201),
  };
}

describe("handover landing page", () => {
  it("creates the private draft with the bound metrics once Data confirmed the analysis", async () => {
    const { calls } = renderApp(`/handover/${HANDOVER}?from=${encodeURIComponent(FROM)}`, {
      routes: landingRoutes({ id: HANDOVER, draft_id: DRAFT_ID, state: "checked", banner: BANNER, screens: SCREENS }),
    });
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.includes(":draft"))).toBe(true);
    });
    const draft = calls.find((c) => c.url.includes(":draft"));
    const body = draft?.body as { slug: string; name: string; team: string; files: { path: string; content_base64: string }[] };
    expect(body.name).toBe("Auftragswert nach Region");
    expect(body.team).toBe("vertrieb");
    const screens = JSON.parse(decode(body.files.find((f) => f.path === SCREENS_PATH)?.content_base64 ?? "")) as Screens;
    expect(screens.sources).toEqual(SCREENS.sources);
    // The landing check came first; the draft followed.
    const order = calls.filter((c) => c.method === "POST").map((c) => c.url);
    expect(order[0]).toContain(":open");
    expect(order[1]).toContain(":draft");
  });

  it("opens an existing draft without creating another", async () => {
    const { calls } = renderApp(`/handover/${HANDOVER}`, {
      routes: landingRoutes({ id: HANDOVER, draft_id: DRAFT_ID, state: "drafted", banner: BANNER }),
    });
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes(":open"))).toBe(true);
    });
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes(`/api/v1/apps/${DRAFT_ID}/drafts/current`))).toBe(true);
    });
    expect(calls.some((c) => c.url.includes(":draft"))).toBe(false);
  });

  it("shows STUDIO-DATA-003 with the way back when Data refuses, and creates nothing", async () => {
    const { calls, container } = renderApp(`/handover/${HANDOVER}`, {
      routes: landingRoutes(json({ title: "Forbidden", status: 403, code: "STUDIO-DATA-003", error: "forbidden_or_not_found", return_url: RETURN, from: FROM }, 403)),
    });
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("No draft created")).toBeTruthy();
    expect(within(alert).getByText("Data returns no values for this metric that you may see.")).toBeTruthy();
    const back = within(alert).getByRole("link", { name: /Back to Data/u });
    expect(back.getAttribute("href")).toBe(RETURN);
    expect(back.getAttribute("rel")).toBe("noopener noreferrer");
    expect(calls.some((c) => c.url.includes(":draft"))).toBe(false);
    expect(await axe(container)).toHaveNoViolations();
  });

  it("offers a retry when Data cannot be reached", async () => {
    let attempts = 0;
    const { calls } = renderApp(`/handover/${HANDOVER}`, {
      routes: landingRoutes(() => {
        attempts += 1;
        return attempts === 1
          ? json({ title: "Unavailable", status: 503, code: "STUDIO-DATA-001", error: "upstream_unavailable", return_url: RETURN }, 503)
          : json({ id: HANDOVER, draft_id: DRAFT_ID, state: "checked", banner: BANNER, screens: SCREENS });
      }),
    });
    await screen.findByText("Data cannot be reached right now");
    expect(calls.some((c) => c.url.includes(":draft"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes(":draft"))).toBe(true);
    });
  });

  it("names Data when the gateway answers a bare unavailable", async () => {
    renderApp(`/handover/${HANDOVER}`, { routes: landingRoutes(json({ title: "Unavailable", status: 503, code: "unavailable" }, 503)) });
    const alert = await screen.findByRole("alert");
    expect(alert.querySelector("[data-pk-part=what]")?.textContent).toBe("Data is currently not reachable.");
  });

  it("says plainly when the handover is not the person's", async () => {
    renderApp(`/handover/${HANDOVER}`, { routes: landingRoutes(json({ title: "Not found", status: 404 }, 404)) });
    expect(await screen.findByText("This handover does not exist, or it is not for you.")).toBeTruthy();
  });
});

describe("draft from Data in the builder", () => {
  const DRAFT: Draft = {
    id: "d-1",
    app_id: DRAFT_ID,
    app_name: "Auftragswert nach Region",
    app_slug: "auftragswert-nach-region",
    commit_id: "c1",
    head_commit_id: "c1",
    console_url: null,
    updated_at: "2026-11-23T10:00:00Z",
    files: [
      { path: "papaia-studio.yaml", size: 300, sha256: "a".repeat(64) },
      { path: SCREENS_PATH, size: 900, sha256: "c".repeat(64) },
    ],
  };
  const MANIFEST = "apiVersion: papaia-studio/v1\nkind: App\nmetadata:\n  slug: auftragswert-nach-region\n  name: Auftragswert nach Region\n  team: vertrieb\nspec:\n  sdk: \"^0.2\"\n  visibility:\n    reach: private\n  permissions: []\n";

  function builderRoutes(origin: unknown): Record<string, unknown> {
    return {
      "GET /api/v1/me": ME,
      "GET /api/v1/builder/manifest-options": OPTIONS,
      [`GET /api/v1/apps/${DRAFT_ID}/drafts/current`]: DRAFT,
      [`GET /api/v1/apps/${DRAFT_ID}/drafts/d-1/files`]: (req: Recorded) => {
        const path = new URL(req.url, "http://x").searchParams.get("path");
        return json({ path, content: path === SCREENS_PATH ? serialiseScreens(SCREENS) : MANIFEST, head_commit_id: "c1" });
      },
      [`GET /api/v1/apps/${DRAFT_ID}/handover`]: origin,
      [`GET /api/v1/apps/${DRAFT_ID}/commits`]: { items: [], next_page_token: null },
    };
  }

  it("names dataset, version and metrics and leads back to Data (via /build/{id}?from=)", async () => {
    renderApp(draftPath(DRAFT_ID, FROM), {
      routes: builderRoutes({ ...BANNER, bindings: [{ source: "m1", metric: { id: "auftragswert", version: 1 } }, { source: "m2", metric: { id: "auftragswert", version: 1 } }] }),
    });
    const banner = await screen.findByRole("region", { name: "Origin of this draft" });
    expect(within(banner).getByText("Taken over from Data: auftraege, version 2, 1 metric")).toBeTruthy();
    expect(within(banner).getByRole("link", { name: /Back to Data/u }).getAttribute("href")).toBe(RETURN);
  });

  it("keeps the metric binding read-only with the way to change it in Data", async () => {
    renderApp(`/build/${DRAFT_ID}`, { routes: builderRoutes({ ...BANNER, bindings: [] }) });
    const outline = await screen.findByRole("list", { name: "Building blocks on “Auftragswert nach Region”" });
    await userEvent.click(within(outline).getByRole("button", { name: "Key figure: auftragswert" }));
    const binding = await screen.findByTestId("data-binding");
    expect(within(binding).getByText("Metric from Data")).toBeTruthy();
    expect(within(binding).getByText("auftragswert, version 1")).toBeTruthy();
    expect(within(binding).getByText("This binding is read-only.")).toBeTruthy();
    expect(within(binding).getByRole("link", { name: /Change in Data/u }).getAttribute("href")).toBe(RETURN);
    expect(within(binding).queryByRole("combobox")).toBeNull();
    // The calculation is Data's: no aggregation or value field for a bound key figure.
    expect(screen.queryByRole("combobox", { name: "Calculation" })).toBeNull();
    expect(screen.getByRole("textbox", { name: /Label/u })).toBeTruthy();
  });

  it("shows no banner for an app that did not come from Data", async () => {
    const { calls } = renderApp(`/build/${DRAFT_ID}`, { routes: builderRoutes(json({ title: "Not found", status: 404 }, 404)) });
    await screen.findAllByText("Auftragswert nach Region");
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes("/handover"))).toBe(true);
    });
    expect(screen.queryByRole("region", { name: "Origin of this draft" })).toBeNull();
  });

  it("accepts only https as the way back", () => {
    expect(safeReturnUrl(RETURN)).toBe(RETURN);
    expect(safeReturnUrl("javascript:alert(1)")).toBeUndefined();
    expect(safeReturnUrl("http://data.example.com/")).toBeUndefined();
    expect(safeReturnUrl("not a url")).toBeUndefined();
  });
});
