// Packaging: the block-app template, the vendoring script, the vetted files
// and the built runtime stay in step with the sources.
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

import { describe, expect, it } from "vitest";
import { parse } from "yaml";

import { deriveManifestSpec, screensModule, starterScreens, validateScreens, VERSION } from "../src/index.js";
import { PACKAGE_ROOT, readJson, REPO_ROOT } from "./helpers.js";

const TEMPLATE = join(REPO_ROOT, "templates", "block-app");

function sha384(path: string): string {
  return createHash("sha384").update(readFileSync(path)).digest("hex");
}

describe("block-app template", () => {
  const screens = readJson(join(TEMPLATE, "app.screens.json"));

  it("is the form starter and valid", () => {
    expect(screens).toEqual(starterScreens("form"));
    expect(validateScreens(screens).ok).toBe(true);
  });

  it("has the derived permissions and store in its manifest", () => {
    const manifest = parse(readFileSync(join(TEMPLATE, "papaia-studio.yaml"), "utf8")) as { spec: Record<string, unknown> };
    const derived = deriveManifestSpec(starterScreens("form"));
    expect(manifest.spec["permissions"]).toEqual(derived.permissions);
    expect(manifest.spec["store"]).toEqual(derived.store);
  });

  it("the vendoring script writes the same screens module as the runtime", async () => {
    const script = (await import(pathToFileURL(join(REPO_ROOT, "templates", "scripts", "vendor-blocks.mjs")).href)) as {
      screensModuleSource(screens: unknown): string;
    };
    expect(script.screensModuleSource(screens)).toBe(screensModule(screens));
  });
});

describe("vetted libraries", () => {
  const vetted = parse(readFileSync(join(REPO_ROOT, "packages", "core", "src", "papaia_studio_core", "vetted", "libraries.yaml"), "utf8")) as {
    name: string;
    version: string;
    files: { path: string; sha384: string }[];
  }[];
  const cases: [string, string, string][] = [
    ["preact", "10.24.3", "preact/dist/preact.module.js"],
    ["htm", "3.1.1", "htm/dist/htm.module.js"],
  ];

  it.each(cases)("%s@%s from npm is the vetted file", (name, version, npmPath) => {
    const library = vetted.find((l) => l.name === name && l.version === version);
    expect(library).toBeDefined();
    const file = library?.files.find((f) => f.path.endsWith(".js"));
    const candidates = [join(PACKAGE_ROOT, "node_modules", npmPath), join(REPO_ROOT, "node_modules", npmPath)];
    const installed = candidates.find((p) => existsSync(p));
    expect(installed).toBeDefined();
    expect(sha384(installed ?? "")).toBe(file?.sha384);
    expect(sha384(join(REPO_ROOT, "templates", "vendor-libs", `${name}@${version}`, file?.path ?? ""))).toBe(file?.sha384);
  });

  it("package.json pins the vetted versions", () => {
    const pkg = readJson(join(PACKAGE_ROOT, "package.json")) as { dependencies: Record<string, string> };
    expect(pkg.dependencies).toEqual({ htm: "3.1.1", preact: "10.24.3" });
  });
});

describe("version", () => {
  it("matches package.json", () => {
    expect(VERSION).toBe((readJson(join(PACKAGE_ROOT, "package.json")) as { version: string }).version);
  });
});

// The body of a skipped describe still runs while tests are collected, so the
// files are read only when the build exists.
const built = existsSync(join(PACKAGE_ROOT, "dist", "blocks.js"));
describe.runIf(built)("built runtime", () => {
  const code = built ? readFileSync(join(PACKAGE_ROOT, "dist", "blocks.js"), "utf8") : "";
  const css = built ? readFileSync(join(PACKAGE_ROOT, "dist", "blocks.css"), "utf8") : "";

  it("imports only the vetted files", () => {
    const imports = [...code.matchAll(/^import .* from "([^"]+)";$/gmu)].map((m) => m[1]);
    expect(imports.sort()).toEqual(["../htm@3.1.1/htm.module.js", "../preact@10.24.3/preact.module.js"]);
  });

  it("contains nothing the check pipeline blocks", () => {
    expect(code).not.toMatch(/\bimport\s*\(/u);
    expect(code).not.toMatch(/\beval\s*\(|new Function\b/u);
    expect(code).not.toMatch(/https?:\/\//u);
    expect(code).not.toMatch(/\\u[0-9a-fA-F{]/u);
    expect(code).not.toMatch(/innerHTML|outerHTML|insertAdjacentHTML|document\.write/u);
    expect(code).not.toMatch(/\.style\s*=|setAttribute\(\s*["']style/u);
    expect(css).not.toMatch(/url\(|@import/u);
  });
});
