/**
 * Keeps `papaia-studio.yaml` in step with `app.screens.json` (ADR-0058 §3).
 *
 * The data parts of the manifest are derived, not written: the block
 * runtime's `deriveManifestSpec` turns the screens into `spec.permissions`
 * and `spec.store`, so a block app requests exactly what its blocks use.
 * Metadata (name, team, purpose, reach) stays the author's and is edited in
 * the settings form. The edit goes through the YAML document helpers, so
 * comments, key order and formatting of everything else survive, and a part
 * that did not change is not rewritten at all.
 *
 * The manifest has no `spec.media`: photo capture is a `media` permission.
 * When the runtime reports `media` separately and the permissions do not
 * already carry it, it is added as `{kind: media, ...media}`; a stray
 * `spec.media` key is removed.
 *
 * Questions offered to assistants (`spec.assistant`, ADR-0072) stay the
 * owner's choice; one whose view or table the screens no longer use is
 * dropped, because it could not be answered (and would not pass the checks).
 *
 * Which new entries may wait on a device (`spec.offline`) follows the forms that
 * say so: `offline: true` adds the table, `false` takes it out, and a table no
 * form says anything about stays as somebody wrote it (ADR-0104).
 *
 * Who may use a table (`grants`, ADR-0076, ADR-0093) cannot be derived either:
 * it is chosen when the app is shared. A table that still exists keeps its
 * grants, matched by name; the grants of a removed table go with it. Whether its
 * entries are assigned to people (ADR-0104) decides what "own entries" means.
 */
import { deriveManifestSpec } from "@papaia-studio/blocks";

import { get, isRecord, items } from "../manifest/model";
import { editManifest, manifestData, openManifest, type Value } from "../manifest/yamlDoc";
import { type Screens, toRuntime } from "./model";

/** What the manifest's data parts must be for `screens`. */
export function derivedSpec(screens: Screens): { permissions: Value[]; store: Value | undefined } {
  const derived = deriveManifestSpec(toRuntime(screens));
  const permissions = [...(derived.permissions as unknown as Value[])];
  if (derived.media !== undefined && !permissions.some((p) => isRecord(p) && p["kind"] === "media")) {
    permissions.push({ kind: "media", ...(derived.media as Record<string, Value>) });
  }
  return { permissions, store: derived.store as unknown as Value | undefined };
}

/** Assistant queries whose source the new permissions still cover. */
export function keptQueries(queries: unknown, permissions: readonly Value[], store: Value | undefined): unknown[] {
  if (!Array.isArray(queries)) return [];
  const granted: readonly unknown[] = permissions;
  const views = new Set(granted.filter(isRecord).filter((p) => p["kind"] === "view").map((p) => String(p["view"])));
  const allowed = new Set(
    granted
      .filter(isRecord)
      .filter((p) => p["kind"] === "store")
      .flatMap((p) => (Array.isArray(p["tables"]) ? p["tables"].map(String) : [])),
  );
  const declared = new Set(
    (isRecord(store) && Array.isArray(store["tables"]) ? store["tables"] : [])
      .filter(isRecord)
      .map((t) => String(t["name"])),
  );
  return (queries as unknown[]).filter((q) => {
    const source = isRecord(q) ? q["source"] : undefined;
    if (!isRecord(source)) return false;
    if (typeof source["view"] === "string") return views.has(source["view"]);
    const table = source["table"];
    return typeof table === "string" && allowed.has(table) && declared.has(table);
  });
}

/**
 * Grants that fit whether entries are assigned (ADR-0104). Once they are, "own
 * entries" covers those assigned to a person, and the owners may assign unless
 * the file already says who does. Without it both words mean nothing and go.
 */
export function fittedGrants(grants: readonly unknown[], assigned: boolean): Value[] {
  const records = grants.filter(isRecord);
  const named = records.some((g) => g["assign"] === true);
  return records.map((grant) => {
    const { rows, assign, ...rest } = grant;
    const owner = isRecord(grant["who"]) && grant["who"]["kind"] === "owner";
    const scope = rows === "own" || rows === "involved" ? (assigned ? "involved" : "own") : rows;
    const assigns = assigned && (assign === true || (!named && owner && grant["read"] === true && scope === undefined));
    return { ...rest, ...(assigns ? { assign: true } : {}), ...(scope === undefined ? {} : { rows: scope }) } as Value;
  });
}

/** `store` with the grants the manifest declares today for tables of the same name. */
export function withGrants(store: Value | undefined, current: unknown): Value | undefined {
  if (!isRecord(store) || !Array.isArray(store["tables"])) return store;
  const grants = new Map<unknown, unknown>(items(current, ["tables"]).filter(isRecord).map((t) => [t["name"], t["grants"]]));
  const tables = (store["tables"] as unknown[]).map((table) => {
    const kept = isRecord(table) ? grants.get(table["name"]) : undefined;
    return isRecord(table) && Array.isArray(kept) && kept.length > 0 ? { ...table, grants: fittedGrants(kept, isRecord(table["assignment"])) } : table;
  });
  return { ...store, tables } as Value;
}

/** Offline tables of the manifest after the forms had their say; only tables that still exist. */
export function offlineTables(screens: Screens, current: unknown, store: Value | undefined): readonly string[] {
  const existing = new Set((isRecord(store) && Array.isArray(store["tables"]) ? store["tables"] : []).filter(isRecord).map((t) => String(t["name"])));
  const forms = screens.screens.flatMap((s) => s.blocks).flatMap((b) => (b.type === "form" ? [b] : []));
  const on = forms.filter((f) => f.offline === true).map((f) => f.table);
  const off = new Set(forms.filter((f) => f.offline === false).map((f) => f.table));
  const written = Array.isArray(current) ? current.map(String).filter((name) => !off.has(name)) : [];
  return [...new Set([...written, ...on])].filter((name) => existing.has(name));
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/**
 * `text` with `spec.permissions` and `spec.store` replaced by what the
 * screens need. `undefined` when the manifest does not parse (the author
 * repairs it in the code view; the simple builder never rewrites a broken
 * file).
 */
export function syncManifest(text: string, screens: Screens): string | undefined {
  const manifest = openManifest(text);
  if (manifest.problems.length > 0) return undefined;
  const data = manifestData(manifest);
  const { permissions, store: derived } = derivedSpec(screens);
  const store = withGrants(derived, get(data, ["spec", "store"]));
  const result = editManifest(text, (editor) => {
    if (!same(get(data, ["spec", "permissions"]) ?? [], permissions)) editor.set(["spec", "permissions"], permissions);
    if (store === undefined) editor.delete(["spec", "store"]);
    else if (!same(get(data, ["spec", "store"]), store)) editor.set(["spec", "store"], store, { flowMaps: true });
    editor.delete(["spec", "media"]);
    const waiting = get(data, ["spec", "offline", "tables"]);
    const offline = offlineTables(screens, waiting, store);
    if (offline.length === 0) {
      if (waiting !== undefined) editor.delete(["spec", "offline"]);
    } else if (!same(waiting, offline)) editor.set(["spec", "offline"], { tables: [...offline] });
    const queries = get(data, ["spec", "assistant", "queries"]);
    if (queries !== undefined) {
      const kept = keptQueries(queries, permissions, store);
      if (kept.length === 0) editor.delete(["spec", "assistant"]);
      else if (!same(kept, queries)) editor.set(["spec", "assistant", "queries"], kept as Value[]);
    }
  });
  return result?.text;
}
