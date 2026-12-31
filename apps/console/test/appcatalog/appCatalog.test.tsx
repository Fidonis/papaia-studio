/** Ready-made apps from catalogs (ADR-0116): cards, filters, taking an app over, its origin. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AppCatalogPage } from "../../src/features/appcatalog/AppCatalogPage";
import { CatalogOriginBlock } from "../../src/features/appcatalog/CatalogOrigin";
import { matches, needsOf } from "../../src/features/appcatalog/requirements";
import { NAVIGATION } from "../../src/layout/navigation";
import { axe, json, renderWithProviders, sessionWith } from "../utils";

const NONE = { connectors: {}, views: [], flow: [], models: [], egress: [], data_classes: ["internal"], personal_data: false, media: [], exports: [] };
const entry = (id: string, name: string, categories: string[], requires: Record<string, unknown> = {}, taken: unknown[] = []): Record<string, unknown> => ({
  id,
  name,
  summary: `${name}: kurz erklärt.`,
  description: "",
  vendor: "Fidonis",
  version: "1.0.0",
  categories,
  icon: "wrench",
  sha256: "a".repeat(64),
  size: 1000,
  requires: { ...NONE, ...requires },
  taken_over: taken,
});
const LISTING = {
  catalogs: [
    {
      key: "fidonis-micro-apps",
      kind: "builtin",
      id: "fidonis-micro-apps",
      name: "Fidonis Mikro-Apps",
      publisher: "Fidonis",
      available: true,
      problem: null,
      trust: "image",
      apps: [
        entry("defect-report", "Mängelmeldung", ["Instandhaltung"], { media: ["photo"] }),
        entry("leave-request", "Urlaubsantrag mit Genehmigung", ["Personal"], { flow: ["leave-request"], personal_data: true, data_classes: ["employee"] }, [{ app_id: "a-1", app_name: "Urlaub Team Nord", version: "0.9.0", update_available: true }]),
      ],
    },
    { key: "acme", kind: "remote", id: null, name: "Acme", publisher: null, available: false, problem: "catalog_not_fetched", apps: [] },
    {
      key: "vendor",
      kind: "remote",
      id: "vendor-apps",
      name: "Vendor Apps",
      publisher: "Vendor GmbH",
      available: true,
      problem: null,
      url: "https://apps.vendor.example/index.json",
      trust: "signature",
      signed_by: "Vendor GmbH",
      key_id: "0123456789abcdef",
      serial: 2,
      received_via: "fetch",
      verified_at: "2026-12-30T08:00:00Z",
      fetch_problem: "catalog_unreachable",
      apps: [{ ...entry("visitor", "Besucher", ["Empfang"]), vendor: "Vendor GmbH", license: "commercial", vendor_contact: "sales@vendor.example" }],
    },
  ],
};
const ROUTES = {
  "GET /api/v1/me": { groups: ["controlling"] },
  "GET /api/v1/builder/manifest-options": { teams: [{ name: "controlling" }] },
  "GET /api/v1/app-catalog": LISTING,
};

function open(routes: Record<string, unknown> = {}) {
  return renderWithProviders(<AppCatalogPage />, { session: sessionWith([]), path: "/build/catalog", pattern: "/build/catalog", routes: { ...ROUTES, ...routes } });
}

describe("needs in plain words", () => {
  it("names Flow processes, personal data and models", () => {
    const keys = needsOf({ ...NONE, flow: ["leave-request"], models: ["default"], personal_data: true }).map((n) => n.key);
    expect(keys).toEqual(["appCatalog.needs.flow", "appCatalog.needs.model", "appCatalog.needs.personal"]);
  });

  it("searches name, summary, vendor and categories", () => {
    const app = { name: "Mängelmeldung", summary: "Schäden melden", vendor: "Fidonis", categories: ["Instandhaltung"] };
    expect(matches(app, "schäden")).toBe(true);
    expect(matches(app, "instand")).toBe(true);
    expect(matches(app, "urlaub")).toBe(false);
  });

  it("is reachable from the sidebar for everyone with the build right", () => {
    const item = NAVIGATION.flatMap((s) => s.items).find((i) => i.id === "app-catalog");
    expect(item?.to).toBe("/build/catalog");
    expect(item?.minLevel).toBe(1);
  });
});

describe("the catalog page", () => {
  it("shows cards with vendor, version and needs, and has no accessibility violations", async () => {
    const { container } = open();
    const card = await screen.findByRole("listitem", { name: "Urlaubsantrag mit Genehmigung" });
    expect(card).toHaveTextContent("Fidonis · version 1.0.0");
    expect(card).toHaveTextContent("uses the Flow process “leave-request”");
    expect(card).toHaveTextContent("personal data");
    expect(within(card).getByRole("link", { name: /Taken over as “Urlaub Team Nord”/u })).toHaveAttribute("href", "/apps/a-1");
    expect(card).toHaveTextContent("Upgrade available");
    expect(screen.getByText("The catalog has not been fetched or imported yet.")).toBeInTheDocument();
    expect(screen.getByText("Shipped with Studio, verified by the image")).toBeInTheDocument();
    expect(screen.getByText("Signed by Vendor GmbH, verified")).toBeInTheDocument();
    expect(screen.getByText("Showing the last verified copy")).toBeInTheDocument();
    const visitor = screen.getByRole("listitem", { name: "Besucher" });
    expect(within(visitor).getByText("Commercially licensed")).toBeInTheDocument();
    expect(within(visitor).getByRole("link", { name: "sales@vendor.example" })).toHaveAttribute("href", "mailto:sales@vendor.example");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("filters by area and search", async () => {
    open();
    await screen.findByRole("listitem", { name: "Mängelmeldung" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Area" }), "Personal");
    expect(screen.queryByRole("listitem", { name: "Mängelmeldung" })).toBeNull();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Area" }), "");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search" }), "mängel");
    expect(screen.queryByRole("listitem", { name: "Urlaubsantrag mit Genehmigung" })).toBeNull();
    expect(screen.getByRole("listitem", { name: "Mängelmeldung" })).toBeInTheDocument();
  });

  it("takes an app over as a draft of the person's team and shows the check result", async () => {
    const { calls } = open({
      "POST /api/v1/app-catalog/fidonis-micro-apps/apps/defect-report:install": json(
        { import_id: "i", commit_sha: "c", files_added: 3, files_replaced: 0, files_removed: 0, manifest_generated: false, entry: "index.html", report: { blocked: false, counts: {}, findings: [] }, fixes: [], app: { id: "a-9", name: "Mängelmeldung" }, draft: "main", origin: {} },
        201,
      ),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Take over: “Mängelmeldung”" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/apps/defect-report:install"))).toBe(true);
    });
    const sent = calls.find((c) => c.method === "POST");
    expect(sent?.body).toEqual({ team: "controlling" });
    expect(await screen.findByText(/is your draft\. The check found nothing/u)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the app" })).toHaveAttribute("href", "/apps/a-9");
  });
});

describe("the origin of an app", () => {
  const ORIGIN = { catalog_id: "fidonis-micro-apps", catalog_name: "Fidonis Mikro-Apps", entry_id: "defect-report", version: "1.2.0", bundle_sha256: "b".repeat(64), base_commit: "c".repeat(40), modified: true, latest_version: "1.3.0", update_available: true };

  it("says where the app came from, whether it was adapted, and offers the update", async () => {
    const { container, calls } = renderWithProviders(<CatalogOriginBlock appId="a-1" canUpdate />, {
      session: sessionWith([]),
      routes: {
        "GET /api/v1/apps/a-1/catalog-origin": ORIGIN,
        "POST /api/v1/apps/a-1/catalog-origin:update": json({ ...ORIGIN, origin: ORIGIN }, 201),
      },
    });
    expect(await screen.findByText(/From the catalog Fidonis Mikro-Apps, version 1\.2\.0/u)).toBeInTheDocument();
    expect(screen.getByText("adapted")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole("button", { name: "Take over version 1.3.0" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/catalog-origin:update"))).toBe(true);
    });
  });

  it("shows nothing for apps that did not come from a catalog", async () => {
    const { container, calls } = renderWithProviders(<CatalogOriginBlock appId="a-2" />, {
      session: sessionWith([]),
      routes: { "GET /api/v1/apps/a-2/catalog-origin": json({ code: "not_found" }, 404) },
    });
    await waitFor(() => {
      expect(calls.some((c) => c.url.endsWith("/apps/a-2/catalog-origin"))).toBe(true);
    });
    expect(container).toHaveTextContent("");
  });
});
