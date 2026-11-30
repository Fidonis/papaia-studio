/**
 * Deep merge of message catalogs.
 *
 * Why: release 0.2 adds keys inside namespaces that already exist
 * (`worksCouncil.feed`, `adminArea.catalog.pendingCreation`, ...). Feature
 * folders keep their own catalog files (contract §0.3) and are merged into
 * the shared catalog here, instead of growing the shared files. A key that
 * both sides define is a programming error (one text would silently win), so
 * the merge refuses it.
 */
type Tree = Readonly<Record<string, unknown>>;

function isTree(value: unknown): value is Tree {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** `base` with every key of `extra` added; throws when a key exists on both sides as text. */
export function extend<A extends object, B extends object>(base: A, extra: B, path = ""): A & B {
  const out: Record<string, unknown> = { ...(base as Tree) };
  for (const [key, value] of Object.entries(extra as Tree)) {
    const at = path === "" ? key : `${path}.${key}`;
    const existing = out[key];
    if (existing === undefined) {
      out[key] = value;
    } else if (isTree(existing) && isTree(value)) {
      out[key] = extend(existing, value, at);
    } else {
      throw new Error(`message key defined twice: ${at}`);
    }
  }
  return out as A & B;
}
