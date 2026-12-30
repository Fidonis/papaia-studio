/**
 * Reading the parsed manifest for the form, and the context every form
 * section receives. Values are read from the plain data of the YAML
 * document; anything of an unexpected shape reads as "not set" (the schema
 * check and the server report the problem).
 */
import { createContext, useContext } from "react";

import type { ManifestOptions } from "../../../api/types";
import type { ManifestEditor, Path } from "./yamlDoc";

export type Data = Readonly<Record<string, unknown>>;

export const MANIFEST_PATH = "papaia-studio.yaml";

export function isRecord(value: unknown): value is Data {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The value at `path`, or `undefined`. */
export function get(data: unknown, path: Path): unknown {
  let node: unknown = data;
  for (const part of path) {
    if (typeof part === "number") node = Array.isArray(node) ? (node as unknown[])[part] : undefined;
    else node = isRecord(node) ? node[part] : undefined;
    if (node === undefined) return undefined;
  }
  return node;
}

/** A scalar at `path` as text for an input (`""` when missing). */
export function text(data: unknown, path: Path): string {
  const value = get(data, path);
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean" ? String(value) : "";
}

export function flag(data: unknown, path: Path): boolean {
  return get(data, path) === true;
}

export function items(data: unknown, path: Path): readonly unknown[] {
  const value = get(data, path);
  return Array.isArray(value) ? value : [];
}

export function strings(data: unknown, path: Path): string[] {
  return items(data, path).filter((v): v is string => typeof v === "string");
}

/** Permissions with their index in `spec.permissions`. */
export function permissions(data: unknown, kinds?: readonly string[]): { readonly index: number; readonly value: Data }[] {
  return items(data, ["spec", "permissions"])
    .map((value, index) => ({ index, value }))
    .filter((p): p is { index: number; value: Data } => isRecord(p.value) && (kinds === undefined || kinds.includes(String(p.value["kind"]))));
}

/** Names of the declared store tables. */
export function tableNames(data: unknown): string[] {
  return items(data, ["spec", "store", "tables"])
    .map((t) => (isRecord(t) && typeof t["name"] === "string" ? t["name"] : undefined))
    .filter((n): n is string => n !== undefined);
}

/** Tables covered by a store permission. */
export function storeTables(data: unknown): Set<string> {
  return new Set(permissions(data, ["store"]).flatMap((p) => items(p.value, ["tables"]).filter((t): t is string => typeof t === "string")));
}

/** Stable DOM marker of a field, used to move focus from the issue summary. */
export function pathKey(path: Path): string {
  return path.map(String).join(".");
}

/** Everything a section needs: the data, a way to edit it and the messages for fields. */
export interface FormContext {
  readonly data: unknown;
  readonly edit: (mutate: (editor: ManifestEditor) => void) => void;
  /** Message for the field at exactly `path` (client check first, then server finding). */
  readonly issue: (path: Path) => string | undefined;
  readonly options: ManifestOptions | undefined;
  /**
   * Directory groups the author is not in, for table rights (`options.teams` holds only the
   * author's own). `id` is the path: that is what sign-ins carry, not the id a share names.
   */
  readonly otherGroups?: readonly { readonly id: string; readonly label: string }[];
  /** Paths of the files in the draft (for prompt and test-table pickers). */
  readonly files: readonly string[];
  readonly readOnly: boolean;
  /**
   * Plain mode (the simple builder, M6): technical settings (slug, tags,
   * purpose category, audit flags) stay out of the form, and choices say
   * what happens instead of naming review tiers and qualification levels.
   */
  readonly plain?: boolean;
}

export const ManifestFormContext = createContext<FormContext | null>(null);

export function useForm(): FormContext {
  const value = useContext(ManifestFormContext);
  if (value === null) throw new Error("useForm outside the manifest form");
  return value;
}
