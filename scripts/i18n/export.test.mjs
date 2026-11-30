/**
 * Tests of the console text export (scripts/i18n/export.mjs), run with
 * `node --test scripts/i18n/` (`make test-i18n`).
 */
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  ExportError,
  catalogueFiles,
  catalogueStem,
  kindOf,
  main,
  parseCatalogue,
  renderExport,
  staleFiles,
  writeExport,
} from "./export.mjs";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
const roots = [];

after(() => {
  for (const root of roots) {
    rmSync(root, { recursive: true, force: true });
  }
});

function write(root, rel, body) {
  mkdirSync(dirname(join(root, rel)), { recursive: true });
  writeFileSync(join(root, rel), body, "utf8");
}

/** A console tree with a top-level catalogue, a named one and a feature catalogue. */
function tree() {
  const root = mkdtempSync(join(tmpdir(), "i18n-export-"));
  roots.push(root);
  write(
    root,
    "apps/console/src/i18n/de.ts",
    `import { userDe } from "./user.de";
const base = {
  ...userDe,
  common: { save: "Speichern", title: "Start" },
  items: { one: "{count} Eintrag", other: "{count} Einträge" },
  hint: \`Zeile \${"eins"}\`,
  list: ["a", 'b'],
} as const;
export const de = extend(base, { tour: tourDe });
`,
  );
  write(
    root,
    "apps/console/src/i18n/en.ts",
    `const base = {
  common: { save: "Save", title: "Start" },
  items: { one: "{count} entry", other: "{count} entries" },
  hint: \`Line \${"one"}\`,
  list: ["a", "b"],
};
export const en: Messages = extend(base, {});
`,
  );
  write(root, "apps/console/src/i18n/user.de.ts", 'export const userDe = { userArea: { nav: { apps: "Apps" } } };\n');
  write(root, "apps/console/src/i18n/user.en.ts", 'export const userEn = { userArea: { nav: { apps: "Apps" } } };\n');
  write(root, "apps/console/src/i18n/kit.ts", 'export const notACatalogue = { a: "b" };\n');
  write(root, "apps/console/src/features/admin/i18n/de.ts", 'export const adminDe = { kill: { title: "Notabschaltung" } };\n');
  write(root, "apps/console/src/features/admin/i18n/en.ts", 'export const adminEn = { kill: { title: "Kill switches" } };\n');
  write(root, "apps/console/src/features/admin/AdminPage.de.ts", 'export const x = { a: "not in an i18n folder" };\n');
  return root;
}

test("catalogue files are the language files of the i18n folders", () => {
  assert.deepEqual(catalogueFiles(tree()), [
    "apps/console/src/features/admin/i18n/de.ts",
    "apps/console/src/features/admin/i18n/en.ts",
    "apps/console/src/i18n/de.ts",
    "apps/console/src/i18n/en.ts",
    "apps/console/src/i18n/user.de.ts",
    "apps/console/src/i18n/user.en.ts",
  ]);
});

test("stems drop the language so both languages share a key", () => {
  assert.deepEqual(catalogueStem("apps/console/src/i18n/de.ts"), { stem: "i18n", lang: "de" });
  assert.deepEqual(catalogueStem("apps/console/src/i18n/release02.en.ts"), { stem: "i18n/release02", lang: "en" });
  assert.deepEqual(catalogueStem("apps/console/src/features/admin/i18n/suite.de.ts"), {
    stem: "features/admin/i18n/suite",
    lang: "de",
  });
});

test("the export carries every literal text with its file stem, sorted by key", () => {
  const de = JSON.parse(renderExport(tree()).de);
  assert.deepEqual(
    de.map((entry) => entry.key),
    [
      "features/admin/i18n:admin.kill.title",
      "i18n/user:user.userArea.nav.apps",
      "i18n:base.common.save",
      "i18n:base.common.title",
      "i18n:base.hint",
      "i18n:base.items.one",
      "i18n:base.items.other",
      "i18n:base.list.0",
      "i18n:base.list.1",
    ],
  );
  const byKey = Object.fromEntries(de.map((entry) => [entry.key, entry]));
  assert.deepEqual(byKey["features/admin/i18n:admin.kill.title"], {
    key: "features/admin/i18n:admin.kill.title",
    text: "Notabschaltung",
    kind: "title",
  });
  assert.equal(byKey["i18n:base.hint"].text, 'Zeile ${"eins"}');
  assert.equal(byKey["i18n/user:user.userArea.nav.apps"].kind, "nav");
});

test("German and English exports have the same keys", () => {
  const rendered = renderExport(tree());
  const keys = (lang) => JSON.parse(rendered[lang]).map((entry) => entry.key);
  assert.deepEqual(keys("de"), keys("en"));
});

test("the export is deterministic: two runs give the same bytes", () => {
  const root = tree();
  assert.deepEqual(renderExport(root), renderExport(root));
  assert.deepEqual(renderExport(REPO), renderExport(REPO));
});

test("--check passes on a current export and detects a stale one", () => {
  const root = tree();
  assert.equal(main(["--root", root, "--check"]), 1);
  writeExport(root);
  assert.deepEqual(staleFiles(root), []);
  assert.equal(main(["--root", root, "--check"]), 0);
  const before = readFileSync(join(root, "i18n/export/de.json"), "utf8");
  write(root, "apps/console/src/features/admin/i18n/de.ts", 'export const adminDe = { kill: { title: "Not-Aus" } };\n');
  assert.deepEqual(staleFiles(root), ["i18n/export/de.json"]);
  assert.equal(main(["--root", root, "--check"]), 1);
  assert.equal(readFileSync(join(root, "i18n/export/de.json"), "utf8"), before);
  assert.equal(main(["--root", root]), 0);
  assert.equal(main(["--root", root, "--check"]), 0);
});

test("the repository's export is current", () => {
  assert.deepEqual(staleFiles(REPO), []);
});

test("a value the export cannot read fails instead of dropping text", () => {
  assert.throws(
    () => parseCatalogue("apps/console/src/i18n/de.ts", 'const base = { a: (n) => "x" + n };\n'),
    (error) => error instanceof ExportError && /unsupported catalogue value/u.test(error.message),
  );
  assert.throws(
    () => parseCatalogue("apps/console/src/i18n/de.ts", 'const base = { [k]: "x" };\n'),
    ExportError,
  );
  assert.throws(
    () => parseCatalogue("apps/console/src/i18n/de.ts", 'const base = { "a b": "x" };\n'),
    ExportError,
  );
});

test("a key defined twice in one language fails", () => {
  const root = tree();
  write(root, "apps/console/src/features/admin/i18n/de.ts", 'export const adminDe = { a: "x" };\nexport const admin = { a: "y" };\n');
  assert.throws(() => renderExport(root), /defined twice/u);
});

test("unknown arguments are a usage error", () => {
  assert.equal(main(["--write"]), 2);
});

test("kinds follow the last key segment", () => {
  assert.equal(kindOf(["a", "title"]), "title");
  assert.equal(kindOf(["a", "pageTitle"]), "title");
  assert.equal(kindOf(["base", "nav", "audit"]), "nav");
  assert.equal(kindOf(["a", "navLabel"]), "nav");
  assert.equal(kindOf(["a", "tabs", "views"]), "tab");
  assert.equal(kindOf(["a", "saveAction"]), "button");
  assert.equal(kindOf(["a", "intro"]), "text");
  assert.equal(kindOf(["a", "subtitles"]), "text");
});
