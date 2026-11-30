/**
 * The vendored kit in the console (PLT-83, S-24): the page list `ui/pages.yaml`
 * names every client route, its title keys are messages of the console, and
 * the console takes its class names from `@papaia/kit` (`classes`).
 */
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";

import { classes, KIT_VERSION } from "@papaia/kit";
import type { RouteObject } from "react-router";
import { describe, expect, it } from "vitest";
import { parse } from "yaml";

import { routes } from "../src/App";
import { CATALOGS } from "../src/i18n";

/** The repository root, found from the working directory (vitest runs from the console or the root). */
function repositoryRoot(): string {
  for (let dir = process.cwd(); ; dir = dirname(dir)) {
    if (existsSync(join(dir, "kit.lock")) && existsSync(join(dir, "apps/console/package.json"))) return dir;
    if (dirname(dir) === dir) throw new Error(`repository root not found above ${process.cwd()}`);
  }
}

const REPO = repositoryRoot();
const SRC = join(REPO, "apps/console/src");

interface Row {
  readonly path?: string;
  readonly state?: string;
  readonly title_key: string;
  readonly primary_action_key?: string;
}

const part = parse(readFileSync(join(REPO, "ui/pages.yaml"), "utf-8")) as { pages: Row[] };
const paths = part.pages.flatMap((row) => (row.path === undefined ? [] : [row.path]));

/** The redirect of old drafts links and the development style guide are routes, not pages. */
const NOT_PAGES = new Set(["/drafts", "/styleguide"]);
/** Pages the router does not render: the service worker's offline page, the kit's specimen and the gateway's help. */
const STATIC_PAGES = new Set(["/offline.html", "/_kit/specimen", "/help"]);
/** Old addresses of S-25: the gateway answers them with `308`, the router no longer has them. */
const OLD_PATHS = ["/my-apps", "/builder", "/inbox", "/admin/catalog", "/admin/kill-switches", "/admin/halt", "/admin/connections", "/admin/connect", "/admin/data-flows"];

const snake = (segment: string): string => segment.replace(/[A-Z]/gu, (c) => `_${c.toLowerCase()}`);
const camel = (segment: string): string => segment.replace(/_([a-z0-9])/gu, (_m, c: string) => c.toUpperCase());

/** Every route path of the table, `:param` as `{param}` in the kit's form, without a trailing `/*`. */
function routePaths(table: readonly RouteObject[], prefix = ""): string[] {
  return table.flatMap((route) => {
    if (route.path === "*") return [];
    const own = route.index === true ? prefix || "/" : route.path === undefined ? prefix : `${prefix.replace(/\/$/u, "")}/${route.path.replace(/^\//u, "")}`;
    const here = route.path === undefined && route.index !== true ? [] : [own];
    return [...here, ...routePaths(route.children ?? [], own)];
  }).map((path) => path.replace(/\/\*$/u, "").replace(/:([A-Za-z]+)/gu, (_m, name: string) => `{${snake(name)}}`));
}

function lookup(key: string): unknown {
  return key.split(".").reduce<unknown>((node, segment) => (typeof node === "object" && node !== null ? (node as Record<string, unknown>)[camel(segment)] : undefined), CATALOGS.de);
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? sources(path) : /\.tsx?$/u.test(name) ? [path] : [];
  });
}

describe("ui/pages.yaml", () => {
  it("lists every page route of the console and nothing else", () => {
    const pages = [...new Set(routePaths(routes))].filter((path) => !NOT_PAGES.has(path)).sort();
    expect(paths.filter((path) => !STATIC_PAGES.has(path)).sort()).toEqual(pages);
  });

  it("names a German message of the console for every page it renders", () => {
    const missing = part.pages.filter((row) => !STATIC_PAGES.has(row.path ?? "") && typeof lookup(row.title_key) !== "string");
    expect(missing.map((row) => row.title_key)).toEqual([]);
  });

  it("names a German message of the console for every primary action", () => {
    const actions = part.pages.flatMap((row) => (row.primary_action_key === undefined ? [] : [row.primary_action_key]));
    expect(actions.length).toBeGreaterThan(0);
    expect(actions.filter((key) => typeof lookup(key) !== "string")).toEqual([]);
  });

  it("has no route at an old address of S-25", () => {
    const old = routePaths(routes).filter((path) => OLD_PATHS.some((prefix) => path === prefix || path.startsWith(`${prefix}/`)));
    expect(old).toEqual([]);
  });

  it("has the addresses of S-25", () => {
    const all = new Set(routePaths(routes));
    for (const path of ["/apps", "/apps/{app_id}", "/apps/{app_id}/versions", "/run/{app_id}", "/build/new", "/build/{draft_id}", "/tasks", "/tasks/{task_id}", "/admin/emergency-stop", "/admin/integrations", "/admin/data-paths"]) {
      expect(all.has(path), path).toBe(true);
    }
  });
});

describe("@papaia/kit", () => {
  it("is the version of the stamp in the entry document", () => {
    const index = readFileSync(join(REPO, "apps/console/index.html"), "utf-8");
    expect(index).toContain(`<meta name="papaia-kit" content="${KIT_VERSION}" />`);
  });

  it("gives the class of texts hidden for screen readers", () => {
    expect(classes.srOnly).toBe("pk-sr-only");
    const own = sources(SRC).filter((path) => readFileSync(path, "utf-8").includes('"visually-hidden"'));
    expect(own).toEqual([]);
  });
});
