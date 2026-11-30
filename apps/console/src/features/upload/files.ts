/**
 * Collecting what a person drops or picks for an import (contract §4 M5).
 *
 * The server is the authority on every limit and path rule (zip bombs,
 * traversal, symlinks, duplicates); the console only refuses what certainly
 * fails, before uploading megabytes for nothing, and says why in the same
 * words. It never drops or renames files itself: the server strips a single
 * top-level folder and drops `.git/`, `node_modules/` and `__MACOSX/` with an
 * info finding, so the author sees what happened.
 */
import type { ImportPayload } from "../../api/contract02";

/** Limits of the import route; the server enforces them again. */
export const IMPORT_LIMITS = {
  archiveBytes: 10 * 1024 * 1024,
  expandedBytes: 25 * 1024 * 1024,
  entries: 500,
} as const;

export type SelectionProblem = "empty" | "too_large" | "too_many_files" | "mixed";

/** A file with the relative path the server should store it under. */
export interface PickedFile {
  readonly path: string;
  readonly file: File;
}

/** What the person picked, ready to upload, or why it cannot be. */
export type Selection =
  | { readonly ok: true; readonly payload: ImportPayload; readonly label: string; readonly count: number; readonly bytes: number }
  | { readonly ok: false; readonly problem: SelectionProblem };

function isArchive(file: File): boolean {
  return file.name.toLowerCase().endsWith(".zip") || file.type === "application/zip" || file.type === "application/x-zip-compressed";
}

/** Relative path of a picked file: the folder path from a directory pick, else the bare name. */
export function relativePath(file: File): string {
  // Empty for files not picked through a directory input (and in older test DOMs).
  const rel: string | undefined = (file as Partial<Pick<File, "webkitRelativePath">>).webkitRelativePath;
  return rel === undefined || rel === "" ? file.name : rel;
}

/**
 * Turns picked files into an upload. One ZIP archive is sent as `archive`;
 * anything else (a folder, several files, one HTML file) is sent as `files`.
 * A ZIP mixed with other files is refused: the person meant one or the other.
 */
export function selectionOf(files: readonly PickedFile[]): Selection {
  if (files.length === 0) return { ok: false, problem: "empty" };
  const archives = files.filter((f) => isArchive(f.file));
  if (archives.length > 0) {
    const [only] = archives;
    if (archives.length > 1 || files.length > 1 || only === undefined) return { ok: false, problem: "mixed" };
    if (only.file.size > IMPORT_LIMITS.archiveBytes) return { ok: false, problem: "too_large" };
    return {
      ok: true,
      payload: { kind: "archive", archive: only.file, filename: only.file.name },
      label: only.file.name,
      count: 1,
      bytes: only.file.size,
    };
  }
  if (files.length > IMPORT_LIMITS.entries) return { ok: false, problem: "too_many_files" };
  const bytes = files.reduce((sum, f) => sum + f.file.size, 0);
  if (bytes > IMPORT_LIMITS.expandedBytes) return { ok: false, problem: "too_large" };
  const first = files[0]?.path ?? "";
  const top = first.includes("/") ? first.split("/")[0] ?? first : first;
  return {
    ok: true,
    payload: { kind: "files", files: files.map((f) => ({ path: f.path, file: f.file })) },
    label: files.length === 1 ? first : top,
    count: files.length,
    bytes,
  };
}

/** Files of an `<input type="file">` (with or without `webkitdirectory`). */
export function pickedFromList(list: FileList | readonly File[] | null): PickedFile[] {
  if (list === null) return [];
  return Array.from(list, (file) => ({ path: relativePath(file), file }));
}

interface EntryLike {
  readonly isFile: boolean;
  readonly isDirectory: boolean;
  readonly name: string;
  readonly fullPath: string;
  file?(success: (file: File) => void, failure?: (error: unknown) => void): void;
  createReader?(): { readEntries(success: (entries: EntryLike[]) => void, failure?: (error: unknown) => void): void };
}

async function readAll(entry: EntryLike, out: PickedFile[], budget: { left: number }): Promise<void> {
  if (budget.left <= 0) return;
  if (entry.isFile && entry.file !== undefined) {
    const read = entry.file.bind(entry);
    const file = await new Promise<File>((resolve, reject) => {
      read(resolve, reject);
    });
    budget.left -= 1;
    out.push({ path: entry.fullPath.replace(/^\/+/u, ""), file });
    return;
  }
  if (entry.isDirectory && entry.createReader !== undefined) {
    const reader = entry.createReader();
    // readEntries returns batches; an empty batch ends the directory.
    for (;;) {
      const batch = await new Promise<EntryLike[]>((resolve, reject) => {
        reader.readEntries(resolve, reject);
      });
      if (batch.length === 0) break;
      for (const child of batch) await readAll(child, out, budget);
    }
  }
}

/**
 * Files of a drop. Dropped folders are walked through the entries API (all
 * evergreen browsers); the walk stops one file after the entry limit, which
 * is enough to refuse the selection without reading a huge tree.
 */
export async function pickedFromDrop(transfer: DataTransfer): Promise<PickedFile[]> {
  const items = Array.from(transfer.items);
  // The DOM typing of FileSystemEntry splits files and directories into
  // subtypes; the walk only needs the shared shape below.
  const entries: EntryLike[] = [];
  for (const item of items) {
    const entry = item.webkitGetAsEntry() as unknown as EntryLike | null;
    if (entry !== null) entries.push(entry);
  }
  if (entries.length === 0) return pickedFromList(transfer.files);
  const out: PickedFile[] = [];
  const budget = { left: IMPORT_LIMITS.entries + 1 };
  for (const entry of entries) await readAll(entry, out, budget);
  return out;
}
