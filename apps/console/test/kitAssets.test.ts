/**
 * The kit's stylesheet, fonts, symbols and scripts come from the vendored
 * wheel named in kit.lock (scripts/kit-assets.mjs): every copied file matches
 * the wheel's `dist/SHA256SUMS`, and a wheel that differs from kit.lock is
 * refused before anything is written.
 */
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

import { afterEach, describe, expect, it } from "vitest";

import { copyKitAssets, readKitLock } from "../scripts/kit-assets.mjs";

/** The repository root, found from the working directory (vitest runs from the console or the root). */
function repositoryRoot(): string {
  for (let dir = process.cwd(); ; dir = dirname(dir)) {
    if (existsSync(join(dir, "kit.lock")) && existsSync(join(dir, "apps/console/package.json"))) return dir;
    if (dirname(dir) === dir) throw new Error(`repository root not found above ${process.cwd()}`);
  }
}

const REPO = repositoryRoot();

const sha256 = (path: string): string => createHash("sha256").update(readFileSync(path)).digest("hex");

const dirs: string[] = [];
function scratch(): string {
  const dir = mkdtempSync(join(tmpdir(), "kit-assets-"));
  dirs.push(dir);
  return dir;
}

afterEach(() => {
  for (const dir of dirs.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe("kit assets", () => {
  it("copies css, fonts, icons and js of the locked wheel, each checked against SHA256SUMS", () => {
    const out = scratch();
    const { version, files } = copyKitAssets({ repo: REPO, out });
    const lock = readKitLock(REPO);
    expect(version).toBe(lock.version);
    expect(files).toContain("css/papaia-kit.css");
    expect(files).toContain("icons/sprite.svg");
    expect(files).toContain("js/theme-sync.js");
    expect(files.some((f) => f.startsWith("fonts/") && f.endsWith(".woff2"))).toBe(true);
    expect(files.every((f) => /^(css|fonts|icons|js)\//u.test(f))).toBe(true);
    for (const file of files) expect(existsSync(join(out, version, file))).toBe(true);
    const sums = readFileSync(join(out, version, "SHA256SUMS"), "utf-8");
    for (const file of files) expect(sums).toContain(`${sha256(join(out, version, file))}  ${file}\n`);
  });

  it("refuses a wheel that is not the one in kit.lock", () => {
    const lock = readFileSync(join(REPO, "kit.lock"), "utf-8");
    const lockText = lock.replace(/sha256 = "[0-9a-f]{64}"/u, `sha256 = "${"0".repeat(64)}"`);
    const out = scratch();
    expect(() => copyKitAssets({ repo: REPO, out, lockText })).toThrow(/does not match its sha256 in kit\.lock/u);
    expect(existsSync(join(out, readKitLock(REPO).version))).toBe(false);
  });

  it("refuses a kit.lock without a wheel", () => {
    expect(() => copyKitAssets({ repo: REPO, out: scratch(), lockText: 'version = "0.1.0"\n' })).toThrow(/kit\.lock/u);
  });
});
