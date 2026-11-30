/**
 * Minimal, line-preserving edits of `metadata` fields in a `papaia-studio.yaml`.
 *
 * Why not parse and re-serialise the YAML: the manifest is reviewed as text
 * (capability diff, code diff), so an edit must change exactly the lines it
 * means to change and keep the author's comments and formatting. The console
 * only ever edits a handful of scalar fields under the top-level `metadata`
 * mapping (slug, name, team, description, purpose, retention_days); for
 * anything else the author edits the file.
 *
 * The edit is deliberately conservative. It returns `undefined` (and the
 * caller falls back to asking the author to edit the file) when the document
 * does not have a block-style top-level `metadata:` mapping. The server
 * validates the result against the manifest schema on save, so a malformed
 * edit can never reach a release.
 */

import { get } from "./manifest/model";
import { editManifest, manifestData, openManifest } from "./manifest/yamlDoc";

/** Metadata fields the console may set. */
export type MetadataField = "slug" | "name" | "team" | "description" | "purpose" | "retention_days";

export type MetadataValues = Partial<Readonly<Record<MetadataField, string | number>>>;

const KEY = /^(?<indent> +)(?<key>[A-Za-z_][A-Za-z0-9_]*)\s*:(?<rest>.*)$/u;

/**
 * YAML scalar for `value`. Strings are written double-quoted with JSON
 * escaping (a JSON string is a valid YAML double-quoted scalar), so no input
 * can start a new mapping, a comment or an anchor.
 */
export function yamlScalar(value: string | number): string {
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new RangeError("not a finite number");
    return String(value);
  }
  return JSON.stringify(value);
}

interface Block {
  /** Index of the `metadata:` line. */
  readonly start: number;
  /** Index after the last line of the block. */
  readonly end: number;
  readonly indent: string;
}

function metadataBlock(lines: readonly string[]): Block | undefined {
  const start = lines.findIndex((l) => /^metadata\s*:\s*(#.*)?$/u.test(l));
  if (start < 0) return undefined;
  let end = start + 1;
  let indent: string | undefined;
  while (end < lines.length) {
    const line = lines[end] ?? "";
    if (line.trim() === "" || line.trimStart().startsWith("#")) {
      end += 1;
      continue;
    }
    const lead = /^( *)/u.exec(line)?.[1] ?? "";
    if (lead.length === 0) break;
    indent ??= lead;
    end += 1;
  }
  // Trailing blank or comment lines belong to whatever follows.
  while (end > start + 1 && ((lines[end - 1] ?? "").trim() === "" || (lines[end - 1] ?? "").trimStart().startsWith("#"))) end -= 1;
  return { start, end, indent: indent ?? "  " };
}

/** Line range of `key` inside the block (its line plus folded or literal continuation lines). */
function fieldRange(lines: readonly string[], block: Block, key: string): { start: number; end: number } | undefined {
  for (let i = block.start + 1; i < block.end; i += 1) {
    const match = KEY.exec(lines[i] ?? "");
    if (match?.groups?.["indent"] !== block.indent || match.groups["key"] !== key) continue;
    let end = i + 1;
    while (end < block.end) {
      const line = lines[end] ?? "";
      const lead = /^( *)/u.exec(line)?.[1] ?? "";
      if (line.trim() !== "" && lead.length <= block.indent.length) break;
      end += 1;
    }
    return { start: i, end };
  }
  return undefined;
}

/**
 * Sets metadata fields. Returns the new document, or `undefined` when the
 * document has no block-style `metadata` mapping the function can edit.
 */
export function setMetadata(source: string, values: MetadataValues): string | undefined {
  const newline = source.includes("\r\n") ? "\r\n" : "\n";
  const lines = source.split(/\r?\n/u);
  // exactOptionalPropertyTypes: a present key always carries a value.
  const entries = Object.entries(values) as [MetadataField, string | number][];
  for (const [key, value] of entries) {
    const block = metadataBlock(lines);
    if (block === undefined) return undefined;
    const line = `${block.indent}${key}: ${yamlScalar(value)}`;
    const range = fieldRange(lines, block, key);
    if (range === undefined) {
      lines.splice(block.end, 0, line);
    } else {
      lines.splice(range.start, range.end - range.start, line);
    }
  }
  return lines.join(newline);
}

/** Reads a plain scalar metadata field (for display only; the server is the source of truth). */
export function readMetadata(source: string, key: MetadataField): string | undefined {
  const lines = source.split(/\r?\n/u);
  const block = metadataBlock(lines);
  if (block === undefined) return undefined;
  const range = fieldRange(lines, block, key);
  if (range === undefined) return undefined;
  const raw = (KEY.exec(lines[range.start] ?? "")?.groups?.["rest"] ?? "").trim();
  if (raw.startsWith('"')) {
    try {
      return JSON.parse(raw.replace(/\s+#.*$/u, "")) as string;
    } catch {
      return undefined;
    }
  }
  if (raw.startsWith("'")) return raw.replace(/\s+#.*$/u, "").slice(1, -1).replaceAll("''", "'");
  return raw.replace(/\s+#.*$/u, "");
}

/** Who can run the app, smallest audience first (manifest `spec.visibility.reach`). */
export const REACHES = ["private", "testgroup", "team", "department", "org"] as const;
export type Reach = (typeof REACHES)[number];

function isReach(value: unknown): value is Reach {
  return typeof value === "string" && (REACHES as readonly string[]).includes(value);
}

/** The manifest's reach; `private` when the file does not say (the schema default). */
export function readReach(source: string): Reach {
  const reach = get(manifestData(openManifest(source)), ["spec", "visibility", "reach"]);
  return isReach(reach) ? reach : "private";
}

/** The groups the manifest shares with (`spec.visibility.groups`). */
export function readGroups(source: string): string[] {
  const groups = get(manifestData(openManifest(source)), ["spec", "visibility", "groups"]);
  return Array.isArray(groups) ? groups.filter((g): g is string => typeof g === "string") : [];
}

/**
 * Sets who can use the app. `team` and `department` share with `groups`;
 * every other reach drops the groups (and a test group's user list stays
 * only for `testgroup`, the schema allows it nowhere else). Node-level edit:
 * the rest of the file is untouched. `undefined` when the file does not parse.
 */
export function setReach(source: string, reach: Reach, groups: readonly string[] = []): string | undefined {
  return editManifest(source, (editor) => {
    editor.set(["spec", "visibility", "reach"], reach);
    if ((reach === "team" || reach === "department") && groups.length > 0) editor.set(["spec", "visibility", "groups"], [...groups]);
    else editor.delete(["spec", "visibility", "groups"], 2);
    if (reach !== "testgroup") editor.delete(["spec", "visibility", "users"], 2);
  })?.text;
}
