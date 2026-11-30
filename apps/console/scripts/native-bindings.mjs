#!/usr/bin/env node
/**
 * Checks after `npm ci` that every installed package which loads platform code
 * from an optional dependency (the bundler rolldown, lightningcss) has the
 * binding of this platform on disk, e.g. `@rolldown/binding-linux-x64-musl` on
 * Alpine for amd64.
 *
 * npm installs only the binding of the platform it runs on and, when that one
 * cannot be fetched or unpacked, skips it without failing; the console build
 * then stops at "Cannot find native binding". The image builds run this check
 * right after the install, so a missing binding is named where it happens.
 *
 * A binding is required for an installed package when the lockfile lists it
 * among the package's optional dependencies with an `os` or `cpu` field and it
 * matches this platform (os, cpu and, on Linux, the C library). Packages with
 * no binding for this operating system at all (a file watcher for macOS) are
 * left out.
 *
 * Usage: node apps/console/scripts/native-bindings.mjs [--root <dir>]   (default: working directory)
 */
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** os, cpu and (on Linux) libc of this process, in npm's names. */
// eslint-disable-next-line @typescript-eslint/explicit-module-boundary-types -- plain ESM; types in native-bindings.d.mts
export function currentPlatform() {
  if (process.platform !== "linux") return { os: process.platform, cpu: process.arch, libc: undefined };
  const header = process.report.getReport().header;
  return { os: process.platform, cpu: process.arch, libc: header.glibcVersionRuntime ? "glibc" : "musl" };
}

/** npm's rule for an os/cpu/libc list: none matches all; `!x` excludes; plain entries include. */
function listMatches(values, value) {
  if (!Array.isArray(values) || values.length === 0) return true;
  if (value === undefined) return true;
  if (values.includes(`!${value}`)) return false;
  const plain = values.filter((v) => !String(v).startsWith("!"));
  return plain.length === 0 || plain.includes(value);
}

/** Whether a lockfile entry with os/cpu/libc fields installs on `platform`. */
// eslint-disable-next-line @typescript-eslint/explicit-module-boundary-types -- plain ESM; types in native-bindings.d.mts
export function platformMatches(meta, platform) {
  return (
    listMatches(meta.os, platform.os) &&
    listMatches(meta.cpu, platform.cpu) &&
    (platform.os !== "linux" || listMatches(meta.libc, platform.libc))
  );
}

/** The lockfile path node loads `name` from when `dependent` requires it. */
function resolveIn(packages, dependent, name) {
  let base = dependent;
  for (;;) {
    const candidate = base === "" ? `node_modules/${name}` : `${base}/node_modules/${name}`;
    if (Object.hasOwn(packages, candidate)) return candidate;
    if (base === "") return undefined;
    const cut = base.lastIndexOf("/node_modules/");
    base = cut >= 0 ? base.slice(0, cut) : "";
  }
}

const installed = (root, path) => existsSync(join(root, path, "package.json"));

/** What is missing for `platform` in the tree at `root`, one line per problem (empty: all present). */
// eslint-disable-next-line @typescript-eslint/explicit-module-boundary-types -- plain ESM; types in native-bindings.d.mts
export function missingBindings(root, platform = currentPlatform()) {
  const lock = JSON.parse(readFileSync(join(root, "package-lock.json"), "utf-8"));
  const packages = lock?.packages;
  if (lock?.lockfileVersion < 2 || packages === null || typeof packages !== "object") {
    throw new Error("native-bindings: package-lock.json is no lockfile v2 or v3 with a packages map");
  }
  const tag = `${platform.os}-${platform.cpu}${platform.os === "linux" ? `-${platform.libc}` : ""}`;
  const problems = [];
  for (const [path, meta] of Object.entries(packages)) {
    const optional = Object.keys(meta?.optionalDependencies ?? {});
    if (optional.length === 0 || meta.link === true || !installed(root, path)) continue;
    const bindings = optional
      .map((name) => resolveIn(packages, path, name))
      .filter((target) => target !== undefined && (packages[target].os !== undefined || packages[target].cpu !== undefined));
    if (bindings.length === 0) continue;
    if (!bindings.some((target) => listMatches(packages[target].os, platform.os))) continue;
    const matching = bindings.filter((target) => platformMatches(packages[target], platform));
    if (matching.length === 0) {
      problems.push(`${path} has no binding for ${tag} in package-lock.json`);
      continue;
    }
    if (!matching.some((target) => installed(root, target))) {
      problems.push(`${path} needs ${matching.join(" or ")} (not installed)`);
    }
  }
  return problems;
}

if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const root = args[0] === "--root" && args.length === 2 ? resolve(args[1]) : args.length === 0 ? process.cwd() : null;
  if (root === null) {
    process.stderr.write("usage: node apps/console/scripts/native-bindings.mjs [--root <dir>]\n");
    process.exit(2);
  }
  try {
    const platform = currentPlatform();
    const problems = missingBindings(root, platform);
    const tag = [platform.os, platform.cpu, platform.libc].filter(Boolean).join("-");
    if (problems.length > 0) {
      process.stderr.write(`native-bindings: missing for ${tag}:\n${problems.map((p) => `  ${p}\n`).join("")}`);
      process.exit(1);
    }
    process.stdout.write(`native-bindings: every native binding for ${tag} is installed\n`);
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exit(1);
  }
}
