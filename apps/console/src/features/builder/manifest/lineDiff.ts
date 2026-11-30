/**
 * Line diff of the unsaved manifest against the saved one, in the shape the
 * server's code diff uses (`FileDiff`), so the console's `DiffView` shows
 * what the form changed before the author saves.
 */
import type { FileDiff } from "../../../api/types";

type Op = " " | "+" | "-";
interface Line {
  readonly op: Op;
  readonly text: string;
}

/** Longest-common-subsequence edit script (manifests are small; capped for safety). */
function script(a: readonly string[], b: readonly string[]): Line[] {
  const n = a.length;
  const m = b.length;
  if (n * m > 4_000_000) {
    return [...a.map((text) => ({ op: "-" as const, text })), ...b.map((text) => ({ op: "+" as const, text }))];
  }
  const width = m + 1;
  const table = new Uint32Array((n + 1) * width);
  const at = (i: number, j: number): number => table[i * width + j] ?? 0;
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      table[i * width + j] = a[i] === b[j] ? at(i + 1, j + 1) + 1 : Math.max(at(i + 1, j), at(i, j + 1));
    }
  }
  const out: Line[] = [];
  let i = 0;
  let j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) {
      out.push({ op: " ", text: a[i] ?? "" });
      i += 1;
      j += 1;
    } else if (j >= m || (i < n && at(i + 1, j) >= at(i, j + 1))) {
      out.push({ op: "-", text: a[i] ?? "" });
      i += 1;
    } else {
      out.push({ op: "+", text: b[j] ?? "" });
      j += 1;
    }
  }
  return out;
}

/** Number of added plus removed lines between two texts. */
export function changedLines(before: string, after: string): number {
  return script(before.split("\n"), after.split("\n")).filter((l) => l.op !== " ").length;
}

/** Unified diff with `context` unchanged lines around each change. */
export function lineDiff(path: string, before: string, after: string, context = 2): FileDiff {
  const lines = script(before.split("\n"), after.split("\n"));
  const changed = lines.map((l) => l.op !== " ");
  const hunks: { header: string; lines: Line[] }[] = [];
  let oldLine = 1;
  let newLine = 1;
  let open: { oldStart: number; newStart: number; lines: Line[] } | undefined;
  const close = (): void => {
    if (open === undefined) return;
    const oldCount = open.lines.filter((l) => l.op !== "+").length;
    const newCount = open.lines.filter((l) => l.op !== "-").length;
    hunks.push({ header: `@@ -${String(open.oldStart)},${String(oldCount)} +${String(open.newStart)},${String(newCount)} @@`, lines: open.lines });
    open = undefined;
  };
  lines.forEach((line, index) => {
    const near = changed.slice(Math.max(0, index - context), index + context + 1).some(Boolean);
    if (near) {
      open ??= { oldStart: oldLine, newStart: newLine, lines: [] };
      open.lines.push(line);
    } else {
      close();
    }
    if (line.op !== "+") oldLine += 1;
    if (line.op !== "-") newLine += 1;
  });
  close();
  return { path, status: "modified", binary: false, hunks };
}
