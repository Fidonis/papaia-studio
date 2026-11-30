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
 */
import { deriveManifestSpec } from "@papaia-studio/blocks";

import { get, isRecord } from "../manifest/model";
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
  const { permissions, store } = derivedSpec(screens);
  const result = editManifest(text, (editor) => {
    if (!same(get(data, ["spec", "permissions"]) ?? [], permissions)) editor.set(["spec", "permissions"], permissions);
    if (store === undefined) editor.delete(["spec", "store"]);
    else if (!same(get(data, ["spec", "store"]), store)) editor.set(["spec", "store"], store, { flowMaps: true });
    editor.delete(["spec", "media"]);
    const queries = get(data, ["spec", "assistant", "queries"]);
    if (queries !== undefined) {
      const kept = keptQueries(queries, permissions, store);
      if (kept.length === 0) editor.delete(["spec", "assistant"]);
      else if (!same(kept, queries)) editor.set(["spec", "assistant", "queries"], kept as Value[]);
    }
  });
  return result?.text;
}
