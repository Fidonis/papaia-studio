#!/usr/bin/env node
/**
 * Copies the kit's stylesheet, fonts, symbols and scripts from the vendored
 * wheel (kit.lock) to public/_kit/<version>/, which the console serves as
 * /_kit/<version>/ (PLT-83, S-24). Runs before `vite` and `vite build`.
 *
 * The wheel's sha256 is checked against kit.lock before it is read, and every
 * copied file against the wheel's own dist/SHA256SUMS. Only the folders css/,
 * fonts/, icons/ and js/ of papaia_kit/_data/dist/ are copied; older version
 * folders are removed. The wheel is a ZIP archive: entries are read from its
 * central directory (stored or deflated, no ZIP64), with Node's zlib only.
 *
 * Usage: node scripts/kit-assets.mjs [--out <dir>]   (default: public/_kit)
 */
import { createHash } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { inflateRawSync } from "node:zlib";

/** The console folder; resolved on use, so tests that pass every path need no file URL. */
const consoleRoot = () => fileURLToPath(new URL("..", import.meta.url));
const DIST = "papaia_kit/_data/dist/";
const FOLDERS = ["css", "fonts", "icons", "js"];
const MAX_ENTRY = 4 * 1024 * 1024;

/** Version, wheel path and sha256 of the wheel in kit.lock. */
// eslint-disable-next-line @typescript-eslint/explicit-module-boundary-types -- plain ESM; types in kit-assets.d.mts
export function readKitLock(repo = resolve(consoleRoot(), "../.."), lockText = readFileSync(join(repo, "kit.lock"), "utf-8")) {
  const version = /^version = "(\d+\.\d+\.\d+)"$/mu.exec(lockText)?.[1];
  const wheel = /^path = "(vendor\/papaia-kit\/\d+\.\d+\.\d+\/papaia_kit-\d+\.\d+\.\d+-py3-none-any\.whl)"$/mu.exec(lockText)?.[1];
  const sha256 = /^path = "[^"]+\.whl"\nsha256 = "([0-9a-f]{64})"$/mu.exec(lockText)?.[1];
  if (version === undefined || wheel === undefined || sha256 === undefined || !wheel.includes(`/${version}/`)) {
    throw new Error("kit-assets: kit.lock names no wheel of its version with a sha256");
  }
  return { version, wheel, sha256 };
}

/** The entries of a ZIP archive below `prefix`, as name -> bytes. */
function readZip(zip, prefix) {
  const eocd = zip.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
  if (eocd < 0) throw new Error("kit-assets: the wheel is not a ZIP archive");
  const count = zip.readUInt16LE(eocd + 10);
  let at = zip.readUInt32LE(eocd + 16);
  const out = new Map();
  for (let i = 0; i < count; i += 1) {
    if (zip.readUInt32LE(at) !== 0x02014b50) throw new Error("kit-assets: broken central directory");
    const method = zip.readUInt16LE(at + 10);
    const packedSize = zip.readUInt32LE(at + 20);
    const size = zip.readUInt32LE(at + 24);
    const nameLength = zip.readUInt16LE(at + 28);
    const skip = nameLength + zip.readUInt16LE(at + 30) + zip.readUInt16LE(at + 32);
    const local = zip.readUInt32LE(at + 42);
    const name = zip.toString("utf-8", at + 46, at + 46 + nameLength);
    at += 46 + skip;
    if (!name.startsWith(prefix) || name.endsWith("/")) continue;
    if (name.split("/").includes("..") || size > MAX_ENTRY || packedSize > MAX_ENTRY) throw new Error(`kit-assets: refused entry ${name}`);
    if (zip.readUInt32LE(local) !== 0x04034b50) throw new Error("kit-assets: broken local header");
    const start = local + 30 + zip.readUInt16LE(local + 26) + zip.readUInt16LE(local + 28);
    const packed = zip.subarray(start, start + packedSize);
    const data = method === 0 ? Buffer.from(packed) : method === 8 ? inflateRawSync(packed, { maxOutputLength: MAX_ENTRY }) : undefined;
    if (data === undefined || data.length !== size) throw new Error(`kit-assets: cannot read ${name}`);
    out.set(name.slice(prefix.length), data);
  }
  return out;
}

const sha256 = (data) => createHash("sha256").update(data).digest("hex");

/**
 * Copies the assets of the locked wheel to `<out>/<version>/` and returns the
 * version and the copied files (relative to that folder, sorted).
 */
// eslint-disable-next-line @typescript-eslint/explicit-module-boundary-types -- plain ESM; types in kit-assets.d.mts
export function copyKitAssets({ repo = resolve(consoleRoot(), "../.."), out = join(consoleRoot(), "public", "_kit"), lockText } = {}) {
  const lock = readKitLock(repo, lockText);
  const zip = readFileSync(join(repo, lock.wheel));
  if (sha256(zip) !== lock.sha256) throw new Error(`kit-assets: ${lock.wheel} does not match its sha256 in kit.lock`);
  const entries = readZip(zip, DIST);
  const sums = entries.get("SHA256SUMS")?.toString("utf-8");
  if (sums === undefined) throw new Error("kit-assets: the wheel carries no dist/SHA256SUMS");
  const listed = new Map(
    sums.split("\n").filter(Boolean).map((line) => {
      const match = /^([0-9a-f]{64}) {2}(\S+)$/u.exec(line);
      if (match === null) throw new Error("kit-assets: malformed SHA256SUMS");
      return [match[2], match[1]];
    }),
  );
  const files = [...entries.keys()].filter((name) => FOLDERS.includes(name.split("/")[0] ?? "")).sort();
  for (const name of files) {
    if (listed.get(name) !== sha256(entries.get(name))) throw new Error(`kit-assets: ${name} does not match SHA256SUMS`);
  }
  mkdirSync(out, { recursive: true });
  // Write into a fresh folder and move it into place, so a failed run leaves no half copy.
  const staging = join(out, `.${lock.version}.tmp`);
  rmSync(staging, { recursive: true, force: true });
  for (const name of files) {
    mkdirSync(dirname(join(staging, name)), { recursive: true });
    writeFileSync(join(staging, name), entries.get(name));
  }
  writeFileSync(join(staging, "SHA256SUMS"), files.map((name) => `${listed.get(name)}  ${name}\n`).join(""));
  for (const old of readdirSync(out, { withFileTypes: true })) {
    if (old.isDirectory() && /^\d+\.\d+\.\d+$/u.test(old.name)) rmSync(join(out, old.name), { recursive: true });
  }
  renameSync(staging, join(out, lock.version));
  return { version: lock.version, files };
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const out = args[0] === "--out" && args.length === 2 ? resolve(args[1]) : args.length === 0 ? undefined : null;
  if (out === null) {
    process.stderr.write("usage: node scripts/kit-assets.mjs [--out <dir>]\n");
    process.exit(2);
  }
  try {
    const { version, files } = copyKitAssets(out === undefined ? {} : { out });
    process.stdout.write(`kit-assets: ${files.length} files of kit ${version}\n`);
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exit(1);
  }
}
