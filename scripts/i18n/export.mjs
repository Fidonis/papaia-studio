#!/usr/bin/env node
/**
 * Export the console texts for the glossary word check (PLT-27, STU-30-A4).
 *
 * The console catalogues are TypeScript objects (`apps/console/src/i18n/*.ts`
 * and `apps/console/src/features/**\/i18n/*.ts`, one file per language:
 * `de.ts`/`en.ts` or `<name>.de.ts`/`<name>.en.ts`). The kit's word check reads
 * the normalised catalog export `i18n/export/{de,en}.json` (entries
 * `{key, text, kind}`), so this script writes it from the catalogue sources.
 *
 * The files are parsed, never run. Every string, template and nested object
 * of a top-level `const` becomes one entry; spreads and references to other
 * catalogues are left out because they are exported where they are written.
 * A value of any other form fails the export, so no text is dropped silently.
 *
 * Key: `<file stem>:<const>.<path>`, for example
 * `features/admin/i18n/suite:suiteAdmin.tabs.overview`. The file stem is the
 * catalogue path below `apps/console/src` without the language part, and the
 * const name loses its `De`/`En` suffix, so the German and the English entry of
 * one text share a key and every finding names its source file.
 *
 * Kind (stages W2, W3, W5 of the word check) follows the last key segment:
 * `title`/`heading` -> title, `nav*` -> nav, `tab`/`tabs.*` -> tab,
 * `action`/`button`/`cta`/`submit`/... -> button, everything else -> text.
 *
 * Output is sorted by key and byte-stable; `--check` fails when the files in
 * `i18n/export/` differ from a fresh export.
 *
 *   node scripts/i18n/export.mjs            write i18n/export/{de,en}.json
 *   node scripts/i18n/export.mjs --check    fail when the export is stale
 *   node scripts/i18n/export.mjs --root DIR use another repository root
 */
/* eslint-disable @typescript-eslint/explicit-module-boundary-types -- plain ESM run by node; parameter and return types are in the JSDoc */
import { existsSync, readFileSync, readdirSync, writeFileSync, mkdirSync, renameSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

export const LANGUAGES = ["de", "en"];
export const SOURCE_ROOT = "apps/console/src";
export const EXPORT_DIR = "i18n/export";

const CATALOGUE_NAME = /^(?:([a-z][A-Za-z0-9]*)\.)?(de|en)\.ts$/u;
const SEGMENT = /^[A-Za-z0-9_-]{1,64}$/u;
const MAX_KEY = 200;
const MAX_TEXT = 20_000;

export class ExportError extends Error {}

/**
 * Every catalogue file below `apps/console/src`, as posix paths relative to the root.
 * @param {string} root repository root
 * @returns {string[]}
 */
export function catalogueFiles(root) {
  const base = join(root, SOURCE_ROOT);
  const found = [];
  const top = join(base, "i18n");
  if (existsSync(top)) {
    for (const name of readdirSync(top)) {
      if (CATALOGUE_NAME.test(name)) {
        found.push(`${SOURCE_ROOT}/i18n/${name}`);
      }
    }
  }
  const features = join(base, "features");
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isSymbolicLink()) {
        continue;
      }
      if (entry.isDirectory()) {
        walk(path);
      } else if (entry.isFile() && dirname(path).endsWith(`${sep}i18n`) && CATALOGUE_NAME.test(entry.name)) {
        found.push(relative(root, path).split(sep).join("/"));
      }
    }
  };
  if (existsSync(features)) {
    walk(features);
  }
  return found.sort();
}

/**
 * `{ stem, lang }` of a catalogue path: `apps/console/src/i18n/user.de.ts` -> `i18n/user`, `de`.
 * @param {string} path catalogue path relative to the root
 * @returns {{ stem: string, lang: string }}
 */
export function catalogueStem(path) {
  const rel = path.slice(SOURCE_ROOT.length + 1);
  const slash = rel.lastIndexOf("/");
  const match = CATALOGUE_NAME.exec(rel.slice(slash + 1));
  if (match === null) {
    throw new ExportError(`${path}: not a catalogue file name`);
  }
  const dir = rel.slice(0, slash);
  return { stem: match[1] === undefined ? dir : `${dir}/${match[1]}`, lang: match[2] };
}

/**
 * Kind of an entry from its key path (see the header).
 * @param {string[]} path key segments
 * @returns {"title" | "nav" | "tab" | "button" | "text"}
 */
export function kindOf(path) {
  const last = path[path.length - 1] ?? "";
  const parent = path[path.length - 2] ?? "";
  if (/^(?:title|heading)$|[a-z](?:Title|Heading)$/u.test(last)) {
    return "title";
  }
  if (/^nav(?:[A-Z_]|$)/u.test(last) || parent === "nav") {
    return "nav";
  }
  if (last === "tab" || parent === "tabs") {
    return "tab";
  }
  if (/^(?:action|button|cta|submit|confirm|cancel)$|[a-z](?:Action|Button|Cta)$/u.test(last)) {
    return "button";
  }
  return "text";
}

function unwrap(node) {
  let current = node;
  while (
    ts.isAsExpression(current) ||
    ts.isSatisfiesExpression(current) ||
    ts.isParenthesizedExpression(current) ||
    ts.isTypeAssertionExpression(current) ||
    ts.isNonNullExpression(current)
  ) {
    current = current.expression;
  }
  return current;
}

function constName(name) {
  if (name === "de" || name === "en") {
    return "";
  }
  return name.replace(/(?:De|En)$/u, "");
}

function propertyName(node, where) {
  if (ts.isIdentifier(node) || ts.isStringLiteral(node) || ts.isNumericLiteral(node)) {
    return node.text;
  }
  throw new ExportError(`${where}: computed or private property name`);
}

/**
 * Entries `{ key, text, kind }` of one catalogue source text.
 * @param {string} path catalogue path relative to the root
 * @param {string} source TypeScript source
 * @returns {{ key: string, text: string, kind: string }[]}
 */
export function parseCatalogue(path, source) {
  const { stem } = catalogueStem(path);
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
  const entries = [];
  const where = (node) => `${path}:${file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1}`;

  const leaf = (segments, text, node) => {
    const key = `${stem}:${segments.join(".")}`;
    if (key.length > MAX_KEY) {
      throw new ExportError(`${where(node)}: key longer than ${MAX_KEY} characters`);
    }
    if (text.length > MAX_TEXT) {
      throw new ExportError(`${where(node)}: text longer than ${MAX_TEXT} characters`);
    }
    entries.push({ key, text, kind: kindOf(segments) });
  };

  const value = (segments, raw) => {
    const node = unwrap(raw);
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      leaf(segments, node.text, node);
    } else if (ts.isTemplateExpression(node)) {
      // Substitutions stay as `${...}`; the word check treats them as placeholders.
      leaf(segments, node.getText(file).slice(1, -1), node);
    } else if (ts.isObjectLiteralExpression(node)) {
      object(segments, node);
    } else if (ts.isArrayLiteralExpression(node)) {
      node.elements.forEach((element, index) => value([...segments, String(index)], element));
    } else if (ts.isIdentifier(node) || ts.isPropertyAccessExpression(node) || ts.isCallExpression(node)) {
      // A reference to another catalogue object: exported where it is written.
    } else {
      throw new ExportError(`${where(node)}: unsupported catalogue value (${ts.SyntaxKind[node.kind]})`);
    }
  };

  const object = (segments, node) => {
    for (const property of node.properties) {
      if (ts.isSpreadAssignment(property) || ts.isShorthandPropertyAssignment(property)) {
        continue;
      }
      if (!ts.isPropertyAssignment(property)) {
        throw new ExportError(`${where(property)}: unsupported catalogue member (${ts.SyntaxKind[property.kind]})`);
      }
      const name = propertyName(property.name, where(property));
      if (!SEGMENT.test(name)) {
        throw new ExportError(`${where(property)}: key segment ${JSON.stringify(name)} is not [A-Za-z0-9_-]`);
      }
      value([...segments, name], property.initializer);
    }
  };

  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement)) {
      continue;
    }
    for (const declaration of statement.declarationList.declarations) {
      if (!ts.isIdentifier(declaration.name) || declaration.initializer === undefined) {
        continue;
      }
      const name = constName(declaration.name.text);
      const prefix = name === "" ? [] : [name];
      const init = unwrap(declaration.initializer);
      if (ts.isObjectLiteralExpression(init)) {
        object(prefix, init);
      } else if (ts.isCallExpression(init)) {
        for (const argument of init.arguments) {
          const arg = unwrap(argument);
          if (ts.isObjectLiteralExpression(arg)) {
            object(prefix, arg);
          }
        }
      }
    }
  }
  return entries;
}

/** `{ de: [...], en: [...] }`: every catalogue's entries, sorted by key. */
function exportCatalogues(root) {
  const out = Object.fromEntries(LANGUAGES.map((lang) => [lang, new Map()]));
  for (const path of catalogueFiles(root)) {
    const { lang } = catalogueStem(path);
    const source = readFileSync(join(root, path), "utf8");
    for (const entry of parseCatalogue(path, source)) {
      if (out[lang].has(entry.key)) {
        throw new ExportError(`${path}: key ${entry.key} defined twice`);
      }
      out[lang].set(entry.key, entry);
    }
  }
  return Object.fromEntries(
    LANGUAGES.map((lang) => [lang, [...out[lang].values()].sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))]),
  );
}

/**
 * The text of `i18n/export/<lang>.json` for every language.
 * @param {string} root repository root
 * @returns {Record<string, string>}
 */
export function renderExport(root) {
  const catalogues = exportCatalogues(root);
  return Object.fromEntries(LANGUAGES.map((lang) => [lang, `${JSON.stringify(catalogues[lang], null, 2)}\n`]));
}

/**
 * Paths of `i18n/export/` that differ from a fresh export (empty when current).
 * @param {string} root repository root
 * @returns {string[]}
 */
export function staleFiles(root) {
  const rendered = renderExport(root);
  return LANGUAGES.filter((lang) => {
    const path = join(root, EXPORT_DIR, `${lang}.json`);
    return !existsSync(path) || readFileSync(path, "utf8") !== rendered[lang];
  }).map((lang) => `${EXPORT_DIR}/${lang}.json`);
}

/**
 * Write `i18n/export/{de,en}.json` (each file replaced atomically).
 * @param {string} root repository root
 * @returns {Record<string, string>} the written texts
 */
export function writeExport(root) {
  const rendered = renderExport(root);
  mkdirSync(join(root, EXPORT_DIR), { recursive: true });
  for (const lang of LANGUAGES) {
    const path = join(root, EXPORT_DIR, `${lang}.json`);
    const temp = `${path}.tmp`;
    writeFileSync(temp, rendered[lang], "utf8");
    renameSync(temp, path);
  }
  return rendered;
}

function parseArgs(argv) {
  const args = { check: false, root: resolve(dirname(fileURLToPath(import.meta.url)), "..", "..") };
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === "--check") {
      args.check = true;
    } else if (argv[i] === "--root" && i + 1 < argv.length) {
      args.root = resolve(argv[i + 1]);
      i += 1;
    } else {
      throw new ExportError(`unknown argument ${JSON.stringify(argv[i])} (use --check, --root DIR)`);
    }
  }
  return args;
}

/**
 * Command line: 0 done or current, 1 stale, 2 usage or catalogue error.
 * @param {string[]} argv arguments after the script
 * @returns {number} exit code
 */
export function main(argv) {
  try {
    const args = parseArgs(argv);
    if (args.check) {
      const stale = staleFiles(args.root);
      if (stale.length > 0) {
        console.error(`i18n export is stale: ${stale.join(", ")}; run node scripts/i18n/export.mjs`);
        return 1;
      }
      console.log("i18n export: current");
      return 0;
    }
    const rendered = writeExport(args.root);
    const counts = LANGUAGES.map((lang) => `${lang} ${JSON.parse(rendered[lang]).length}`).join(", ");
    console.log(`i18n export: wrote ${EXPORT_DIR} (${counts} entries)`);
    return 0;
  } catch (error) {
    if (error instanceof ExportError) {
      console.error(`error: ${error.message}`);
      return 2;
    }
    throw error;
  }
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = main(process.argv.slice(2));
}
