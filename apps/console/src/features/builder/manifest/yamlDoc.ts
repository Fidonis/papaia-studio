/**
 * Node-level edits of `papaia-studio.yaml` that keep the file human-reviewable.
 *
 * The manifest is reviewed as text (code diff, capability diff), so a change
 * made in the settings form must change exactly the nodes it means to change
 * and keep the author's comments, key order, quoting and flow/block style.
 * The `yaml` package's Document API gives us that: the file is parsed into a
 * document with comments attached to nodes, the form mutates single nodes in
 * place, and the document is written back.
 *
 * Writing back reproduces untouched parts byte for byte only when the
 * stringifier options match how the file is formatted (flow padding,
 * sequence indentation, indent width). {@link openManifest} therefore tries
 * the plausible option sets and keeps the one that round-trips the original
 * exactly. When none does (unusual hand formatting), edits still work but the
 * first one normalises the formatting, and `reformats` tells the form to say
 * so before the author saves.
 *
 * The server validates every saved file again; nothing here is trusted.
 */
import {
  type Document,
  isMap,
  isScalar,
  isSeq,
  LineCounter,
  parseDocument,
  type ParsedNode,
  Scalar,
  YAMLMap,
  YAMLSeq,
  type ToStringOptions,
} from "yaml";

/** A key path into the manifest, e.g. `["spec", "permissions", 0, "view"]`. */
export type Path = readonly (string | number)[];

/** JSON-like value the form writes. `undefined` removes the key. */
export type Value = string | number | boolean | null | readonly Value[] | { readonly [key: string]: Value | undefined };

/** A YAML syntax problem (the form is disabled until the file parses). */
export interface SyntaxProblem {
  readonly message: string;
  readonly line: number | null;
}

const BASE_OPTIONS: ToStringOptions = { lineWidth: 0, minContentWidth: 0 };

/** Stringifier variants tried in order; the first that round-trips the source wins. */
const VARIANTS: readonly ToStringOptions[] = [
  { flowCollectionPadding: false, indentSeq: true, indent: 2 },
  { flowCollectionPadding: true, indentSeq: true, indent: 2 },
  { flowCollectionPadding: false, indentSeq: false, indent: 2 },
  { flowCollectionPadding: true, indentSeq: false, indent: 2 },
  { flowCollectionPadding: false, indentSeq: true, indent: 4 },
  { flowCollectionPadding: true, indentSeq: true, indent: 4 },
];

/** An opened manifest: the parsed document plus how to write it back. */
export interface ManifestDocument {
  readonly doc: Document.Parsed;
  readonly lines: LineCounter;
  readonly options: ToStringOptions;
  /** True when writing back changes formatting outside the edited nodes. */
  readonly reformats: boolean;
  readonly crlf: boolean;
  readonly problems: readonly SyntaxProblem[];
}

function parse(source: string): { doc: Document.Parsed; lines: LineCounter } {
  const lines = new LineCounter();
  const doc = parseDocument(source, { lineCounter: lines, keepSourceTokens: false, uniqueKeys: true, prettyErrors: false });
  return { doc, lines };
}

/** Parses manifest text and picks the stringifier options that reproduce it. */
export function openManifest(text: string): ManifestDocument {
  const crlf = text.includes("\r\n");
  const source = crlf ? text.replaceAll("\r\n", "\n") : text;
  const { doc, lines } = parse(source);
  const problems: SyntaxProblem[] = doc.errors.map((e) => ({ message: e.message, line: lines.linePos(e.pos[0]).line }));
  if (problems.length > 0) {
    return { doc, lines, options: { ...BASE_OPTIONS, ...VARIANTS[0] }, reformats: false, crlf, problems };
  }
  for (const variant of VARIANTS) {
    const options = { ...BASE_OPTIONS, ...variant };
    if (doc.toString(options) === source) return { doc, lines, options, reformats: false, crlf, problems };
  }
  return { doc, lines, options: { ...BASE_OPTIONS, ...VARIANTS[0] }, reformats: true, crlf, problems };
}

/** The manifest as plain data (for reading form values). */
export function manifestData(manifest: ManifestDocument): unknown {
  return manifest.problems.length > 0 ? undefined : manifest.doc.toJS({ maxAliasCount: 0 });
}

function isPlainScalar(value: unknown): value is string | number | boolean | null {
  return value === null || ["string", "number", "boolean"].includes(typeof value);
}

/**
 * A new node for `value`. Lists of scalars are written in flow style
 * (`[a, b]`) like the templates do; `flowMaps` also writes small mappings of
 * scalars in flow style (store columns: `{name: title, type: text}`).
 */
function toNode(doc: Document, value: Value, flowMaps: boolean): unknown {
  if (isPlainScalar(value)) return doc.createNode(value);
  if (Array.isArray(value)) {
    const seq = new YAMLSeq(doc.schema);
    for (const item of value as readonly Value[]) seq.items.push(toNode(doc, item, flowMaps));
    seq.flow = (value as readonly Value[]).every(isPlainScalar);
    return seq;
  }
  const map = new YAMLMap(doc.schema);
  const entries = Object.entries(value as Record<string, Value | undefined>).filter(([, v]) => v !== undefined) as [string, Value][];
  for (const [key, item] of entries) map.add(doc.createPair(key, toNode(doc, item, flowMaps)));
  map.flow = flowMaps && entries.every(([, v]) => isPlainScalar(v) || (Array.isArray(v) && (v as readonly Value[]).every(isPlainScalar)));
  return map;
}

/**
 * Mutations the form performs. Each touches only the node at its path:
 * scalars are updated in place (keeping their quoting and comments), lists
 * of scalars are reconciled item by item, new keys are appended to their
 * mapping.
 */
export class ManifestEditor {
  constructor(private readonly doc: Document) {}

  /** Sets a value; `undefined` deletes the key. */
  set(path: Path, value: Value | undefined, options: { readonly flowMaps?: boolean } = {}): void {
    if (value === undefined) {
      this.delete(path);
      return;
    }
    const node = this.doc.getIn(path, true);
    if (isScalar(node) && isPlainScalar(value)) {
      if (node.value !== value) {
        // An emptied field was written quoted (""); the next value starts plain again
        // (the stringifier still quotes it when plain would not read back the same).
        if (node.value === "" || node.value === null) node.type = Scalar.PLAIN;
        node.value = value;
        // A plain scalar that would now read as another type is quoted by the stringifier.
        if (typeof value !== "string" && node.type !== Scalar.PLAIN) node.type = Scalar.PLAIN;
      }
      return;
    }
    if (isSeq(node) && Array.isArray(value) && (value as readonly Value[]).every(isPlainScalar)) {
      this.reconcileList(node, value as readonly (string | number | boolean | null)[]);
      return;
    }
    this.ensureParent(path);
    this.doc.setIn(path, toNode(this.doc, value, options.flowMaps ?? false));
  }

  /** Removes a key or list item; a mapping that becomes empty is removed as well (up to `keep`). */
  delete(path: Path, keep = 1): void {
    if (!this.doc.hasIn(path)) return;
    this.doc.deleteIn(path);
    for (let end = path.length - 1; end > keep; end -= 1) {
      const parent = this.doc.getIn(path.slice(0, end), true);
      if ((isMap(parent) || isSeq(parent)) && parent.items.length === 0 && typeof path[end - 1] === "string") {
        this.doc.deleteIn(path.slice(0, end));
      } else {
        break;
      }
    }
  }

  /** Appends an item to the list at `path` (creating the list when missing). */
  append(path: Path, value: Value, options: { readonly flowMaps?: boolean } = {}): void {
    const node = this.doc.getIn(path, true);
    const item = toNode(this.doc, value, options.flowMaps ?? false);
    if (isSeq(node)) {
      node.items.push(item);
      return;
    }
    this.ensureParent(path);
    const seq = new YAMLSeq(this.doc.schema);
    seq.items.push(item);
    this.doc.setIn(path, seq);
  }

  /** Removes the item at `index` of the list at `path`; an emptied list is removed. */
  removeAt(path: Path, index: number): void {
    const node = this.doc.getIn(path, true);
    if (!isSeq(node)) return;
    node.items.splice(index, 1);
    if (node.items.length === 0) this.delete(path);
  }

  private ensureParent(path: Path): void {
    // `setIn` creates missing parents as block mappings, which is what we want;
    // a scalar `null` parent (`spec:` with nothing under it) is replaced by a mapping.
    for (let end = 1; end < path.length; end += 1) {
      const parent = this.doc.getIn(path.slice(0, end), true);
      if (isScalar(parent) && (parent.value === null || parent.value === "")) {
        this.doc.setIn(path.slice(0, end), new YAMLMap(this.doc.schema));
      }
    }
  }

  private reconcileList(seq: YAMLSeq, values: readonly (string | number | boolean | null)[]): void {
    const pool = [...seq.items];
    seq.items = values.map((value) => {
      const index = pool.findIndex((item) => isScalar(item) && item.value === value);
      if (index >= 0) return pool.splice(index, 1)[0];
      return this.doc.createNode(value);
    });
  }
}

/** Result of {@link editManifest}. */
export interface EditResult {
  readonly text: string;
  readonly reformats: boolean;
}

/**
 * Applies `mutate` to the manifest `text` and returns the new text. Returns
 * `undefined` when the text does not parse (the form never rewrites a broken
 * file; the author fixes it in the code view first).
 */
export function editManifest(text: string, mutate: (editor: ManifestEditor) => void): EditResult | undefined {
  const manifest = openManifest(text);
  if (manifest.problems.length > 0) return undefined;
  mutate(new ManifestEditor(manifest.doc));
  const out = manifest.doc.toString(manifest.options);
  return { text: manifest.crlf ? out.replaceAll("\n", "\r\n") : out, reformats: manifest.reformats };
}

interface Located {
  readonly path: Path;
  readonly line: number;
}

function collect(node: unknown, path: Path, lines: LineCounter, out: Located[]): void {
  if (isMap(node)) {
    for (const pair of node.items) {
      const key = isScalar(pair.key) ? pair.key.value : undefined;
      if (typeof key !== "string") continue;
      const range = (pair.key as ParsedNode).range;
      const at = [...path, key];
      out.push({ path: at, line: lines.linePos(range[0]).line });
      collect(pair.value, at, lines, out);
    }
  } else if (isSeq(node)) {
    node.items.forEach((item, index) => {
      const range = (item as ParsedNode | null)?.range;
      const at = [...path, index];
      if (range !== undefined) out.push({ path: at, line: lines.linePos(range[0]).line });
      collect(item, at, lines, out);
    });
  }
}

/**
 * The deepest key path that starts on `line` (1-based), or the last one
 * before it. Used to show a server finding ("papaia-studio.yaml:14") next
 * to the form field it is about.
 */
export function pathAtLine(manifest: ManifestDocument, line: number): Path | undefined {
  const all: Located[] = [];
  collect(manifest.doc.contents, [], manifest.lines, all);
  let best: Located | undefined;
  for (const entry of all) {
    if (entry.line > line) continue;
    if (best === undefined || entry.line > best.line || (entry.line === best.line && entry.path.length > best.path.length)) best = entry;
  }
  return best?.path;
}

/** True when `path` equals `prefix` or lies below it. */
export function startsWith(path: Path, prefix: Path): boolean {
  return prefix.length <= path.length && prefix.every((part, i) => path[i] === part);
}
