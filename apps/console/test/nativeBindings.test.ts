/**
 * The native binding check of the image installs (scripts/native-bindings.mjs):
 * after `npm ci`, every installed package that loads platform code from an
 * optional dependency (rolldown, lightningcss) has the binding of this platform
 * on disk. npm skips an optional dependency it cannot fetch or unpack without
 * failing, so without the check the build stops later at "Cannot find native
 * binding".
 */
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterEach, describe, expect, it } from "vitest";

import { currentPlatform, missingBindings, platformMatches } from "../scripts/native-bindings.mjs";

const dirs: string[] = [];
afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

const X64_MUSL = { os: "linux", cpu: "x64", libc: "musl" } as const;
const ARM64_MUSL = { os: "linux", cpu: "arm64", libc: "musl" } as const;

type Meta = Record<string, unknown>;

/** A tree with a lockfile of `packages` and the paths in `installed` on disk. */
function tree(packages: Record<string, Meta>, installed: readonly string[]): string {
  const root = mkdtempSync(join(tmpdir(), "native-bindings-"));
  dirs.push(root);
  writeFileSync(join(root, "package-lock.json"), JSON.stringify({ lockfileVersion: 3, packages: { "": { name: "root" }, ...packages } }));
  for (const path of installed) {
    mkdirSync(join(root, path), { recursive: true });
    writeFileSync(join(root, path, "package.json"), "{}");
  }
  return root;
}

const binding = (cpu: string, libc: string): Meta => ({ version: "1.0.0", optional: true, os: ["linux"], cpu: [cpu], libc: [libc] });

/** A bundler with bindings for linux x64 and arm64, glibc and musl. */
function bundler(): Record<string, Meta> {
  const names = ["x64-gnu", "x64-musl", "arm64-gnu", "arm64-musl"].map((s) => `@b/binding-linux-${s}`);
  return {
    "node_modules/bundler": { version: "1.0.0", optionalDependencies: Object.fromEntries(names.map((n) => [n, "1.0.0"])) },
    "node_modules/@b/binding-linux-x64-gnu": binding("x64", "glibc"),
    "node_modules/@b/binding-linux-x64-musl": binding("x64", "musl"),
    "node_modules/@b/binding-linux-arm64-gnu": binding("arm64", "glibc"),
    "node_modules/@b/binding-linux-arm64-musl": binding("arm64", "musl"),
    "node_modules/fsevents": { version: "2.0.0", optional: true, os: ["darwin"] },
    "node_modules/watcher": { version: "1.0.0", optionalDependencies: { fsevents: "2.0.0" } },
  };
}

describe("native bindings", () => {
  it("passes when the binding of this platform is installed", () => {
    const root = tree(bundler(), ["node_modules/bundler", "node_modules/@b/binding-linux-x64-musl"]);
    expect(missingBindings(root, X64_MUSL)).toEqual([]);
  });

  it("names the binding npm left out (the release build failure on linux/amd64)", () => {
    const root = tree(bundler(), ["node_modules/bundler", "node_modules/@b/binding-linux-arm64-musl"]);
    expect(missingBindings(root, X64_MUSL)).toEqual(["node_modules/bundler needs node_modules/@b/binding-linux-x64-musl (not installed)"]);
    expect(missingBindings(root, ARM64_MUSL)).toEqual([]);
  });

  it("refuses a lockfile without a binding for this platform", () => {
    const packages = bundler();
    delete packages["node_modules/@b/binding-linux-x64-musl"];
    packages["node_modules/bundler"] = {
      version: "1.0.0",
      optionalDependencies: { "@b/binding-linux-x64-gnu": "1.0.0", "@b/binding-linux-arm64-musl": "1.0.0" },
    };
    const root = tree(packages, ["node_modules/bundler", "node_modules/@b/binding-linux-x64-gnu"]);
    expect(missingBindings(root, X64_MUSL)).toEqual(["node_modules/bundler has no binding for linux-x64-musl in package-lock.json"]);
  });

  it("does not ask for bindings of packages that are not installed", () => {
    const root = tree(bundler(), []);
    expect(missingBindings(root, X64_MUSL)).toEqual([]);
  });

  it("leaves out packages without any binding for this operating system", () => {
    const root = tree(bundler(), ["node_modules/watcher", "node_modules/bundler", "node_modules/@b/binding-linux-x64-musl"]);
    expect(missingBindings(root, X64_MUSL)).toEqual([]);
  });

  it("resolves a nested binding like node does", () => {
    const root = tree(
      {
        "node_modules/a/node_modules/bundler": { version: "2.0.0", optionalDependencies: { "@b/x": "2.0.0" } },
        "node_modules/a/node_modules/@b/x": { version: "2.0.0", optional: true, os: ["linux"], cpu: ["x64"] },
        "node_modules/@b/x": { version: "1.0.0", optional: true, os: ["linux"], cpu: ["x64"] },
      },
      ["node_modules/a/node_modules/bundler", "node_modules/@b/x"],
    );
    expect(missingBindings(root, X64_MUSL)).toEqual(["node_modules/a/node_modules/bundler needs node_modules/a/node_modules/@b/x (not installed)"]);
  });

  it("follows npm's os, cpu and libc lists", () => {
    expect(platformMatches({}, X64_MUSL)).toBe(true);
    expect(platformMatches({ os: ["!win32"], cpu: ["x64"] }, X64_MUSL)).toBe(true);
    expect(platformMatches({ os: ["!linux"] }, X64_MUSL)).toBe(false);
    expect(platformMatches({ os: ["linux"], libc: ["glibc"] }, X64_MUSL)).toBe(false);
    expect(platformMatches({ os: ["linux"], cpu: ["arm64"] }, X64_MUSL)).toBe(false);
  });

  it("refuses a tree without a lockfile v2 or v3", () => {
    const root = mkdtempSync(join(tmpdir(), "native-bindings-"));
    dirs.push(root);
    writeFileSync(join(root, "package-lock.json"), JSON.stringify({ lockfileVersion: 1, dependencies: {} }));
    expect(() => missingBindings(root, X64_MUSL)).toThrow(/lockfile/u);
  });

  it("names the platform it runs on", () => {
    const here = currentPlatform();
    expect(here.os).toBe(process.platform);
    expect(here.cpu).toBe(process.arch);
    if (process.platform === "linux") expect(["glibc", "musl"]).toContain(here.libc);
    else expect(here.libc).toBeUndefined();
  });
});
