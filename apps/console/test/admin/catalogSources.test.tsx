/** Catalog sources (ADR-0116): https only, proposed and removed with four eyes like clearances. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CatalogSourcesPage, parseKeys, sourceSpec, validUrl } from "../../src/features/admin/catalogSources/CatalogSourcesPage";
import { NAVIGATION } from "../../src/layout/navigation";
import { axe, json, renderWithProviders, type Rendered, sessionWith } from "../utils";

const KEY = "A".repeat(43) + "=";
const DOCS = [{ collection: "app-catalogs", name: "acme", spec: { url: "https://apps.example.com/index.json", title: "Acme Apps", publisher: "Acme GmbH", keys: [{ public_key: KEY }] }, version: 1, content_hash: "h", updated_at: "2026-12-20T08:00:00Z" }];
const STATE = {
  key: "acme",
  title: "Acme Apps",
  url: "https://apps.example.com/index.json",
  publisher: "Acme GmbH",
  key_ids: ["0123456789abcdef"],
  license_key: false,
  private_network: false,
  available: true,
  problem: null,
  catalog_id: "acme-apps",
  serial: 4,
  signed_with: "0123456789abcdef",
  apps: 3,
  received_via: "fetch",
  verified_at: "2026-12-30T08:00:00Z",
  checked_at: "2026-12-31T08:00:00Z",
  fetch_problem: "catalog_signature_unknown_key",
  problem_at: "2026-12-31T08:00:00Z",
  next_fetch_at: "2026-12-31T08:30:00Z",
  requested_at: null,
};
const FORM = { url: " https://apps.example.com/index.json ", title: " Acme ", publisher: " Acme GmbH ", keys: `${KEY}\n`, licenseKeyRef: "", privateNetwork: false };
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
      "GET /api/v1/app-catalog/sources": [STATE],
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
    expect(sourceSpec("acme", FORM)).toEqual({ url: "https://apps.example.com/index.json", title: "Acme", publisher: "Acme GmbH", keys: [{ public_key: KEY }] });
    expect(sourceSpec("Acme", FORM)).toBeNull();
  });

  it("needs a publisher and at least one valid key; the address is optional", () => {
    expect(sourceSpec("acme", { ...FORM, publisher: "" })).toBeNull();
    expect(sourceSpec("acme", { ...FORM, keys: "not-a-key" })).toBeNull();
    expect(sourceSpec("acme", { ...FORM, url: "" })).toMatchObject({ title: "Acme" });
    expect(sourceSpec("acme", { ...FORM, url: "" })).not.toHaveProperty("url");
    expect(sourceSpec("acme", { ...FORM, licenseKeyRef: "secret" })).toBeNull();
    expect(sourceSpec("acme", { ...FORM, licenseKeyRef: "env:PAPAIA_STUDIO_SECRET_X", privateNetwork: true })).toMatchObject({ license_key_ref: "env:PAPAIA_STUDIO_SECRET_X", private_network: true });
    expect(parseKeys(`${KEY} 2027-12-31`)).toEqual([{ public_key: KEY, not_after: "2027-12-31" }]);
    expect(parseKeys(`${KEY} tomorrow`)).toBeNull();
    expect(parseKeys("")).toBeNull();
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
    const table = await screen.findByRole("table", { name: "App catalogs" });
    const row = await within(table).findByRole("row", { name: /acme/u });
    expect(row).toHaveTextContent("https://apps.example.com/index.json");
    expect(row).toHaveTextContent("Acme Apps");
    expect(await screen.findByRole("table", { name: "Proposed changes to app catalogs" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("shows the verified copy, the last problem, and fetches now or imports a file", async () => {
    const { calls, container } = open({
      "POST /api/v1/app-catalog/sources/acme:refresh": { ...STATE, requested_at: "2026-12-31T09:00:00Z" },
      "POST /api/v1/app-catalog/sources/acme:import": { ...STATE, received_via: "import", fetch_problem: null },
    });
    const table = await screen.findByRole("table", { name: "Verified copies of the app catalogs" });
    const row = await within(table).findByRole("row", { name: /acme/u });
    expect(row).toHaveTextContent("Signed by Acme GmbH, verified");
    expect(row).toHaveTextContent("3 apps, serial 4");
    expect(row).toHaveTextContent("signed with a key that is not configured here");
    await userEvent.click(within(row).getByRole("button", { name: "Fetch now: “acme”" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/api/v1/app-catalog/sources/acme:refresh"))).toBe(true);
    });
    const input = container.querySelector<HTMLInputElement>('input[type="file"]');
    if (input === null) throw new Error("no file input");
    await userEvent.upload(input, new File(["PK"], "acme.zip", { type: "application/zip" }));
    await waitFor(() => {
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/api/v1/app-catalog/sources/acme:import"))).toBe(true);
    });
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
