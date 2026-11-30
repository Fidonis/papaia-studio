/**
 * Page header of every console route (UXB-P11, S-24): the route table is the
 * one source of the title and the breadcrumb the gateway renders into the
 * first byte of a console document.
 *
 * Every route of the router carries a {@link PageHandle} in `handle`. The
 * build writes `dist/routes.json` from the router table with
 * {@link routesDocument} (`scripts/routes-json.ts`) and fails on a route
 * without a title key; the gateway image takes the file with the Vite
 * manifest (ADR-0084).
 */
import type { RouteObject } from "react-router";

import { interpolate, type Messages, type MessageKey } from "../i18n";
import { LOCALES, type Locale } from "../i18n/locale";

/** Format of `routes.json`; the gateway refuses any other. */
export const ROUTES_FORMAT = "papaia-studio.console-routes/1";

/** One breadcrumb above the heading: a page further up, always with a link. */
export interface CrumbDef {
  readonly key: MessageKey;
  /** Pattern of the target, with the parameters of the current route (`/my-apps/:appId`). */
  readonly href: string;
  /** Show the name of the route's object instead of the text, when the gateway may read it. */
  readonly named?: true;
}

/**
 * The object a route names (an app or its draft): the gateway reads its name
 * with the person's rights; without the right it keeps the generic title.
 */
export interface ObjectDef {
  readonly kind: "app";
  /** Route parameter that holds the object's id. */
  readonly param: string;
  /** Title with the placeholder `{name}`; without it the title stays generic. */
  readonly titleKey?: MessageKey;
}

/** `handle` of a route: the page header the frame shows for it. */
export interface PageHandle {
  readonly title: MessageKey;
  readonly crumbs?: readonly CrumbDef[];
  readonly object?: ObjectDef;
}

/** A route's page header; used in the route table. */
export function page(title: MessageKey, options: Omit<PageHandle, "title"> = {}): PageHandle {
  return { title, ...options };
}

/** One row of `routes.json`. */
export interface RouteRow {
  readonly pattern: string;
  readonly title_key: string;
  readonly breadcrumb_keys: readonly { readonly key: string; readonly href: string; readonly named?: true }[];
  readonly object?: { readonly kind: "app"; readonly param: string; readonly title_key?: string };
}

/** `routes.json`: the rows and the texts of their keys in every language. */
export interface RoutesDocument {
  readonly format: typeof ROUTES_FORMAT;
  readonly routes: readonly RouteRow[];
  readonly messages: Readonly<Record<Locale, Readonly<Record<string, string>>>>;
}

function isHandle(value: unknown): value is PageHandle {
  return typeof value === "object" && value !== null && typeof (value as { title?: unknown }).title === "string";
}

function join(base: string, path: string): string {
  if (path.startsWith("/")) return path;
  const joined = `${base.replace(/\/$/u, "")}/${path}`;
  return joined === "" ? "/" : joined;
}

function params(pattern: string): Set<string> {
  return new Set([...pattern.matchAll(/:([A-Za-z][A-Za-z0-9]*)/gu)].map((m) => m[1] ?? ""));
}

/**
 * Rows of every page of `routes`, in router order. Layout routes (no path,
 * not an index) only pass their path on. Throws on a page without a title key,
 * a crumb or object parameter the pattern lacks, and a pattern twice.
 */
export function routeRows(routes: readonly RouteObject[], base = "/"): RouteRow[] {
  const rows: RouteRow[] = [];
  for (const route of routes) {
    const isPage = route.index === true || route.path !== undefined;
    const pattern = route.path === undefined ? base : join(base, route.path);
    if (route.children !== undefined) rows.push(...routeRows(route.children, pattern));
    if (!isPage) continue;
    const handle: unknown = route.handle;
    if (!isHandle(handle)) throw new Error(`route ${pattern} has no title key (handle: page(...))`);
    const known = params(pattern);
    for (const crumb of handle.crumbs ?? []) {
      for (const name of params(crumb.href)) {
        if (!known.has(name)) throw new Error(`route ${pattern}: breadcrumb ${crumb.href} names :${name}`);
      }
    }
    if (handle.object !== undefined && !known.has(handle.object.param)) {
      throw new Error(`route ${pattern}: object parameter :${handle.object.param} is not in the path`);
    }
    rows.push({
      pattern,
      title_key: handle.title,
      breadcrumb_keys: (handle.crumbs ?? []).map((c) => ({ key: c.key, href: c.href, ...(c.named ? { named: true as const } : {}) })),
      ...(handle.object === undefined
        ? {}
        : {
            object: {
              kind: handle.object.kind,
              param: handle.object.param,
              ...(handle.object.titleKey === undefined ? {} : { title_key: handle.object.titleKey }),
            },
          }),
    });
  }
  const seen = new Set<string>();
  for (const row of rows) {
    if (seen.has(row.pattern)) throw new Error(`route ${row.pattern} is in the table twice`);
    seen.add(row.pattern);
  }
  return rows;
}

function lookup(catalog: Messages, key: string): string | undefined {
  let node: unknown = catalog;
  for (const part of key.split(".")) {
    if (typeof node !== "object" || node === null) return undefined;
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === "string" ? node : undefined;
}

/**
 * `routes.json` of `routes`: the rows and, per language, the text of every
 * key they name. Throws when a key has no text, or a named title lacks `{name}`.
 */
export function routesDocument(routes: readonly RouteObject[], catalogs: Readonly<Record<Locale, Messages>>): RoutesDocument {
  const rows = routeRows(routes);
  const keys = new Set<string>();
  const named = new Set<string>();
  for (const row of rows) {
    keys.add(row.title_key);
    for (const crumb of row.breadcrumb_keys) keys.add(crumb.key);
    if (row.object?.title_key !== undefined) named.add(row.object.title_key);
  }
  const messages = {} as Record<Locale, Record<string, string>>;
  for (const locale of LOCALES) {
    const texts: Record<string, string> = {};
    for (const key of [...keys, ...named].sort()) {
      const text = lookup(catalogs[locale], key);
      if (text === undefined) throw new Error(`message ${key} has no ${locale} text`);
      if (named.has(key) && interpolate(text, { name: "\u0000" }) === text) {
        throw new Error(`message ${key} (${locale}) has no {name}`);
      }
      texts[key] = text;
    }
    messages[locale] = texts;
  }
  return { format: ROUTES_FORMAT, routes: rows, messages };
}
