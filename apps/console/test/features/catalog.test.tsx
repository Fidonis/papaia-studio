/**
 * Catalog: URL filters, sorting, cards and the details drawer.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AppCard, runnerPath } from "../../src/features/catalog/AppCard";
import { appKinds } from "../../src/features/catalog/kinds";
import { activeFacets, apiFilters, EMPTY_QUERY, isFiltered, MAX_QUERY_LENGTH, paramsFrom, queryFrom, sortApps } from "../../src/features/catalog/filters";
import { APP, CATALOG_APP, page } from "../fixtures";
import { axe, renderApp, renderWithProviders } from "../utils";

describe("catalog filters", () => {
  it("round-trips through the URL, trims and bounds input", () => {
    const query = queryFrom(new URLSearchParams(`q=%20purchase%20&department=Finance&tier=T&unknown=x&team=${"a".repeat(300)}`));
    expect(query.q).toBe("purchase");
    expect(query.team).toHaveLength(MAX_QUERY_LENGTH);
    expect(paramsFrom({ ...query, team: "" }).toString()).toBe("q=purchase&department=Finance&tier=T");
    expect(activeFacets(query)).toEqual(["department", "team", "tier"]);
    expect(isFiltered(EMPTY_QUERY)).toBe(false);
    expect(isFiltered(query)).toBe(true);
    expect(apiFilters({ ...EMPTY_QUERY, q: "x" })).toEqual({ q: "x" });
  });

  it("sorts by name with the locale or by last update", () => {
    const apps = [
      { name: "Zebra", updated_at: "2026-01-01T00:00:00Z" },
      { name: "Äpfel", updated_at: "2026-03-01T00:00:00Z" },
      { name: "Birne", updated_at: "2026-02-01T00:00:00Z" },
    ];
    expect(sortApps(apps, "name", "de").map((a) => a.name)).toEqual(["Äpfel", "Birne", "Zebra"]);
    expect(sortApps(apps, "updated", "de").map((a) => a.name)).toEqual(["Äpfel", "Birne", "Zebra"]);
    // relevance keeps the server's ranking
    expect(sortApps(apps, "relevance", "de").map((a) => a.name)).toEqual(["Zebra", "Äpfel", "Birne"]);
  });

  it("no longer reads the free-text purpose facet from the URL", () => {
    const query = queryFrom(new URLSearchParams("purpose=Invoices&tier=T"));
    expect(Object.keys(query)).not.toContain("purpose");
    expect(apiFilters(query)).toEqual({ tier: "T" });
  });
});

describe("AppCard", () => {
  it("shows tier, data class, owner and version and opens the app by slug", async () => {
    const { container } = renderWithProviders(
      <ul>
        <li>
          <AppCard app={CATALOG_APP} onDetails={() => undefined} />
        </li>
      </ul>,
    );
    const card = await screen.findByRole("article", { name: "Purchase requests" });
    expect(within(card).getByRole("link", { name: "Open Purchase requests" })).toHaveAttribute("href", runnerPath("purchase-requests"));
    expect(within(card).getByText("Max Muster")).toBeInTheDocument();
    expect(within(card).getByText(/Version 3/u)).toBeInTheDocument();
    // People who use apps read who checked it, not the tier's letter (M6).
    expect(within(card).getByText("Medium risk")).toBeInTheDocument();
    expect(within(card).queryByText(/Tier T/u)).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("marks show-only and voice apps the server names, and guesses nothing", async () => {
    const app = { ...CATALOG_APP, features: ["voice", "display", "something_new"] } as unknown as typeof CATALOG_APP;
    const { container } = renderWithProviders(<AppCard app={app} onDetails={() => undefined} />);
    const facts = await screen.findByRole("list", { name: /Purchase requests/u });
    expect(within(facts).getByText("Show only")).toBeInTheDocument();
    expect(within(facts).getByText("By voice")).toBeInTheDocument();
    expect(within(facts).getAllByRole("listitem")).toHaveLength(4);
    expect(await axe(container)).toHaveNoViolations();
    expect(appKinds(CATALOG_APP)).toEqual([]);
    expect(appKinds({ ...CATALOG_APP, features: "voice" } as unknown as typeof CATALOG_APP)).toEqual([]);
  });

  it("encodes slugs in runner links", () => {
    expect(runnerPath("a b")).toBe("/a/a%20b");
  });
});

describe("catalog page", () => {
  const ROUTES = {
    "GET /api/v1/apps/facets": { departments: ["Finance"], data_sources: [], purposes: [], teams: [], tiers: ["T"], data_classes: ["internal"] },
    "GET /api/v1/apps/catalog": page([CATALOG_APP]),
    "GET /api/v1/apps/similar": { items: [], legacy_tools: 0 },
  };

  it("lists the person's own drafts, marked, in the catalog, the search and the overview (SK-9)", async () => {
    const mine = page([
      { ...APP, id: "d-1", name: "Besucherliste", state: "draft", current_release_id: null },
      { ...APP, id: "d-2", name: "Urlaubsantrag", state: "in_review", current_release_id: null },
      // Live already: the catalog lists it as that version.
      { ...APP, id: "d-3", name: "Purchase requests", state: "in_review", current_release_id: "r1" },
    ]);
    const routes = { ...ROUTES, "GET /api/v1/apps": mine, "GET /api/v1/me": { sub: "u-erika", tenant: "default", roles: [], groups: [], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } } };
    const catalog = renderApp("/catalog", { routes });
    const drafts = await screen.findByRole("region", { name: "Your drafts" });
    expect(within(drafts).getByRole("link", { name: "Besucherliste" })).toHaveAttribute("href", "/build/d-1");
    expect(within(drafts).getByText("Draft")).toBeInTheDocument();
    expect(within(drafts).queryByRole("link", { name: "Purchase requests" })).toBeNull();
    expect(await axe(catalog.container)).toHaveNoViolations();
    catalog.unmount();

    renderApp("/catalog?q=besucher", { routes }).unmount();
    const search = renderApp("/search?q=urlaub", { routes });
    const found = await screen.findByRole("region", { name: "Your drafts" });
    expect(within(found).getByRole("link", { name: "Urlaubsantrag" })).toHaveAttribute("href", "/build/d-2");
    expect(within(found).queryByRole("link", { name: "Besucherliste" })).toBeNull();
    search.unmount();

    renderApp("/", { routes: { ...routes, "GET /api/v1/me/apps": { favourites: [], recent: [] }} });
    expect(await screen.findByRole("link", { name: "Besucherliste" })).toHaveAttribute("href", "/build/d-1");
  });

  it("opens the details drawer with plain-language meanings", async () => {
    renderApp("/catalog", { routes: ROUTES });
    await userEvent.click(await screen.findByRole("button", { name: "Details of Purchase requests" }));
    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByText("What does this mean?")).toBeInTheDocument();
    expect(within(drawer).getByText(/Tier T: for a team/u)).toBeInTheDocument();
  });

  it("shows active filters as removable chips", async () => {
    renderApp("/catalog?department=Finance", { routes: ROUTES });
    const chip = await screen.findByRole("button", { name: /Remove filter: Department/u });
    await userEvent.click(chip);
    expect(screen.queryByRole("button", { name: /Remove filter: Department/u })).toBeNull();
  });

  it("searches while typing, after a short pause", async () => {
    const { calls } = renderApp("/catalog", { routes: ROUTES });
    await userEvent.type(await screen.findByRole("searchbox", { name: "Search term" }), "bingo weih");
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes("/api/v1/apps/catalog?") && c.url.includes("q=bingo+weih"))).toBe(true);
    });
    // one request for the final text, not one per letter
    expect(calls.filter((c) => c.url.includes("/api/v1/apps/catalog?q=")).length).toBeLessThanOrEqual(2);
    // On phones the order sits in the filter drawer, not above the results (F8).
    expect(screen.queryByRole("combobox", { name: "Sort" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Filters" }));
    const drawer = await screen.findByRole("dialog", { name: "Filter the app catalog" });
    expect(within(drawer).getByRole("option", { name: "Best matches" })).toBeInTheDocument();
  });

  it("shows readable data sources and no purpose filter", async () => {
    renderApp("/catalog", { routes: { ...ROUTES, "GET /api/v1/apps/facets": { ...ROUTES["GET /api/v1/apps/facets"], data_sources: ["invoice-kpis"], purposes: ["Long purpose sentence"] } } });
    await userEvent.click(await screen.findByRole("button", { name: "Filters" }));
    expect(await screen.findByRole("option", { name: "Invoice kpis" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Purpose" })).toBeNull();
    expect(screen.queryByRole("option", { name: "Long purpose sentence" })).toBeNull();
  });

  it("offers a correction and tips when a search finds nothing", async () => {
    const { calls } = renderApp("/catalog?q=bngo", {
      routes: { ...ROUTES, "GET /api/v1/apps/catalog": page([]), "GET /api/v1/apps/catalog/suggestion": { suggestion: "Bingo" } },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Bingo" }));
    expect(screen.getByText("Tips for finding an app")).toBeInTheDocument();
    await waitFor(() => {
      expect(calls.some((c) => c.url.includes("/api/v1/apps/catalog?q=Bingo"))).toBe(true);
    });
    expect(screen.getByRole("searchbox", { name: "Search term" })).toHaveValue("Bingo");
  });

  it("explains an empty filtered result", async () => {
    renderApp("/catalog?q=nothing", { routes: { ...ROUTES, "GET /api/v1/apps/catalog": page([]) } });
    expect(await screen.findByText("No matching app")).toBeInTheDocument();
  });

  it("shows favourites and recently used apps at the top and stars an app", async () => {
    const mine = { id: CATALOG_APP.id, slug: CATALOG_APP.slug, name: CATALOG_APP.name, team: "Purchasing" };
    const { calls } = renderApp("/catalog", {
      routes: {
        ...ROUTES,
        "GET /api/v1/me/apps": { favourites: [], recent: [mine] },
        [`PUT /api/v1/me/favourites/${CATALOG_APP.id}`]: new Response(null, { status: 204 }),
      },
    });
    const recent = await screen.findByRole("region", { name: "Recently used" });
    expect(within(recent).getByRole("link", { name: "Purchase requests" })).toHaveAttribute("href", runnerPath(CATALOG_APP.slug));
    expect(screen.queryByRole("region", { name: "Favourites" })).toBeNull();
    const star = await screen.findByRole("button", { name: "Favourite: Purchase requests" });
    expect(star).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(star);
    await waitFor(() => {
      expect(calls.some((c) => c.method === "PUT" && c.url.endsWith(`/api/v1/me/favourites/${CATALOG_APP.id}`))).toBe(true);
    });
  });

  it("hides the personal strips while a search narrows the list", async () => {
    const mine = { id: CATALOG_APP.id, slug: CATALOG_APP.slug, name: CATALOG_APP.name, team: "Purchasing" };
    renderApp("/catalog?q=purchase", { routes: { ...ROUTES, "GET /api/v1/me/apps": { favourites: [mine], recent: [] } } });
    expect(await screen.findByRole("button", { name: "Favourite: Purchase requests" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("region", { name: "Favourites" })).toBeNull();
  });
});
