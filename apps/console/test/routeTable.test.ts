/**
 * The route table is the one source of every page's title and breadcrumb
 * (UXB-P11, S-24): the build writes `dist/routes.json` from it and fails on a
 * page without a title key; the gateway renders the first byte from that file.
 */
import { matchRoutes, type RouteObject } from "react-router";
import { describe, expect, it } from "vitest";

import { CATALOGS } from "../src/i18n";
import { page, ROUTES_FORMAT, routeRows, routesDocument } from "../src/lib/routeTable";
import { routes } from "../src/routes";

/** Every page path of the router, joined from the nested route objects. */
function routerPaths(table: readonly RouteObject[], base = "/"): string[] {
  const out: string[] = [];
  for (const route of table) {
    const path = route.path === undefined ? base : route.path.startsWith("/") ? route.path : `${base.replace(/\/$/u, "")}/${route.path}`;
    if (route.children !== undefined) out.push(...routerPaths(route.children, path));
    if (route.index === true || route.path !== undefined) out.push(path);
  }
  return out;
}

/** A concrete path for a pattern: every parameter and the splat filled in. */
function sample(pattern: string): string {
  return pattern.replace(/:[A-Za-z][A-Za-z0-9]*/gu, "x-1").replace(/\*$/u, "deeper/page");
}

const doc = routesDocument(routes, CATALOGS);

describe("routes.json", () => {
  it("has a row for every path of the router, in the format the gateway reads", () => {
    expect(doc.format).toBe(ROUTES_FORMAT);
    const patterns = doc.routes.map((r) => r.pattern);
    for (const path of routerPaths(routes)) expect(patterns).toContain(path);
    expect(patterns).toHaveLength(new Set(patterns).size);
    // Feature areas mounted through the convention (ADR-0020) are in the file too.
    expect(patterns).toEqual(expect.arrayContaining(["/admin/integrations/catalog", "/apps/:appId", "/me/data", "/build/developers", "/search", "/*"]));
  });

  it("names for every row the title the router shows on that path", () => {
    for (const row of doc.routes) {
      const matches = matchRoutes(routes, sample(row.pattern));
      const leaf = matches?.[matches.length - 1];
      expect(leaf?.route.handle, row.pattern).toMatchObject({ title: row.title_key });
    }
  });

  it("carries the German and English text of every key it names", () => {
    const keys = new Set(doc.routes.flatMap((r) => [r.title_key, ...r.breadcrumb_keys.map((c) => c.key), ...(r.object?.title_key === undefined ? [] : [r.object.title_key])]));
    for (const locale of ["de", "en"] as const) {
      expect(Object.keys(doc.messages[locale]).sort()).toEqual([...keys].sort());
      for (const text of Object.values(doc.messages[locale])) expect(text.trim()).not.toBe("");
    }
    expect(doc.messages.de["myApps.title"]).toBe("Meine Apps");
    expect(doc.messages.en["routes.builderNamed"]).toBe("Edit {name}");
  });

  it("names objects only through a route parameter and links crumbs above the page", () => {
    const manage = doc.routes.find((r) => r.pattern === "/apps/:appId");
    expect(manage).toEqual({
      pattern: "/apps/:appId",
      title_key: "routes.app",
      breadcrumb_keys: [{ key: "myApps.title", href: "/apps" }],
      object: { kind: "app", param: "appId", title_key: "routes.appNamed" },
    });
    for (const row of doc.routes) {
      for (const crumb of row.breadcrumb_keys) expect(crumb.href.startsWith("/") && !crumb.href.startsWith("//")).toBe(true);
    }
  });

  it("fails on a page without a title key", () => {
    expect(() => routeRows([{ path: "/x", handle: page("catalog.title") }, { path: "/y" }])).toThrow(/route \/y has no title key/u);
    expect(() => routeRows([{ path: "/", children: [{ index: true }] }])).toThrow(/route \/ has no title key/u);
  });

  it("fails on a crumb or object parameter the path does not have, and on a pattern twice", () => {
    expect(() => routeRows([{ path: "/a", handle: page("catalog.title", { crumbs: [{ key: "myApps.title", href: "/b/:id" }] }) }])).toThrow(/names :id/u);
    expect(() => routeRows([{ path: "/a", handle: page("catalog.title", { object: { kind: "app", param: "appId" } }) }])).toThrow(/:appId/u);
    expect(() => routeRows([{ path: "/a", handle: page("catalog.title") }, { path: "a", handle: page("catalog.title") }])).toThrow(/twice/u);
  });

  it("fails on a key without text in one language and on a named title without {name}", () => {
    const table: RouteObject[] = [{ path: "/a", handle: page("catalog.title") }];
    const en = { ...CATALOGS.en, catalog: { ...CATALOGS.en.catalog, title: undefined } } as unknown as typeof CATALOGS.en;
    expect(() => routesDocument(table, { ...CATALOGS, en })).toThrow(/catalog\.title has no en text/u);
    const named: RouteObject[] = [{ path: "/a/:appId", handle: page("routes.app", { object: { kind: "app", param: "appId", titleKey: "routes.builder" } }) }];
    expect(() => routesDocument(named, CATALOGS)).toThrow(/routes\.builder \(de\) has no \{name\}/u);
  });
});
