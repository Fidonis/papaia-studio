/** Catalog sources (ADR-0116): https only, proposed and removed with four eyes like clearances. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CatalogSourcesPage, sourceSpec, validUrl } from "../../src/features/admin/catalogSources/CatalogSourcesPage";
import { NAVIGATION } from "../../src/layout/navigation";
import { axe, json, renderWithProviders, type Rendered, sessionWith } from "../utils";

const DOCS = [{ collection: "app-catalogs", name: "acme", spec: { url: "https://apps.example.com/index.json", title: "Acme Apps" }, version: 1, content_hash: "h", updated_at: "2026-12-20T08:00:00Z" }];
const change = (id: string, name: string, extra: Record<string, unknown> = {}): Record<string, unknown> => ({
  id,
  collection: "app-catalogs",
  name,
  diff: "+url: https://x.example.com/index.json\n",
  status: "pending",
  is_own: false,
  removal: false,
  proposed_at: "2026-12-21T09:00:00Z",
  decided_at: null,
  waiting_for: [],
  ...extra,
});

function open(routes: Record<string, unknown> = {}, roles: readonly string[] = ["platform_admin"]): Rendered {
  return renderWithProviders(<CatalogSourcesPage />, {
    session: sessionWith(roles),
    path: "/admin/catalog-sources",
    pattern: "/admin/catalog-sources",
    routes: {
      "GET /api/v1/me": { four_eyes: "on" },
      "GET /api/v1/config/app-catalogs": DOCS,
      "GET /api/v1/config-changes": { items: [], next_page_token: null },
      ...routes,
    },
  });
}

describe("the form of a catalog source", () => {
  it("accepts only https addresses of an index.json without credentials", () => {
    expect(validUrl("https://apps.example.com/index.json")).toBe(true);
    expect(validUrl("http://apps.example.com/index.json")).toBe(false);
    expect(validUrl("https://user:pw@apps.example.com/index.json")).toBe(false);
    expect(validUrl("https://apps.example.com/catalog")).toBe(false);
    expect(sourceSpec("acme", " https://apps.example.com/index.json ", " Acme ")).toEqual({ url: "https://apps.example.com/index.json", title: "Acme" });
    expect(sourceSpec("Acme", "https://apps.example.com/index.json", "Acme")).toBeNull();
  });

  it("is a page of the administration for platform administrators", () => {
    const item = NAVIGATION.flatMap((s) => s.items).find((i) => i.id === "catalog-sources");
    expect(item?.to).toBe("/admin/catalog-sources");
    expect(item?.roles).toEqual(["platform_admin"]);
  });
});

describe("catalog sources", () => {
  it("lists the sources and what waits, without accessibility violations", async () => {
    const { container } = open({ "GET /api/v1/config-changes": { items: [change("c-1", "beta")], next_page_token: null } });
    const table = await screen.findByRole("table", { name: "Catalog sources" });
    const row = await within(table).findByRole("row", { name: /acme/u });
    expect(row).toHaveTextContent("https://apps.example.com/index.json");
    expect(row).toHaveTextContent("Acme Apps");
    expect(await screen.findByRole("table", { name: "Proposed changes to catalog sources" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("proposes a removal that waits for an approval", async () => {
    const { calls } = open({
      "DELETE /api/v1/config/app-catalogs/acme": json({ collection: "app-catalogs", name: "acme", changed: true, diff: "-url", status: "pending_confirmation", change_id: "c-3" }, 202),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Remove: “acme”" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("/api/v1/config/app-catalogs/acme"))).toBe(true);
    });
  });

  it("does not let the proposer approve while four eyes are on", async () => {
    open({ "GET /api/v1/config-changes": { items: [change("c-2", "beta", { is_own: true })], next_page_token: null } });
    expect(await screen.findByRole("button", { name: "Approve: “beta”" })).toBeDisabled();
  });
});
