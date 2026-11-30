/**
 * The colour values of the console's tokens in each theme, for tests that
 * check their contrast. Every colour role of `src/styles/tokens.css` refers to
 * the kit (`var(--pk-…)`, possibly mixed with `color-mix(in srgb, …)`), so a
 * role has one value per theme of the kit: the kit's colours of that theme,
 * mixed as the browser mixes them (sRGB, gamma-encoded channels).
 */
import tokensCss from "../src/styles/tokens.css?raw";
import { kitColours } from "./kitTokens";

export type Theme = "light" | "dark";

const KIT = kitColours();

/** The declarations of the first rule whose header contains `marker` (a comment right before the rule). */
export function section(marker: string, css: string = tokensCss): Record<string, string> {
  const at = css.indexOf(marker);
  if (at < 0) throw new Error(`tokens: section ${marker} not found`);
  const open = css.indexOf("{", at);
  let depth = 0;
  let end = open;
  for (let i = open; i < css.length; i += 1) {
    if (css[i] === "{") depth += 1;
    if (css[i] === "}") depth -= 1;
    if (depth === 0) {
      end = i;
      break;
    }
  }
  const body = css.slice(open + 1, end).replace(/\/\*[\s\S]*?\*\//gu, "");
  // A nested rule (inside @media) is unwrapped: only declarations are kept.
  const flat = body.replace(/[^{};]*\{/gu, "").replace(/\}/gu, ";");
  const out: Record<string, string> = {};
  for (const part of flat.split(";")) {
    const colon = part.indexOf(":");
    const name = part.slice(0, colon).trim();
    if (colon > 0 && name.startsWith("--")) out[name.slice(2)] = part.slice(colon + 1).trim();
  }
  return out;
}

type Rgba = readonly [number, number, number, number];

function parseHex(hex: string): Rgba {
  const h = hex.replace("#", "");
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16), 1];
}

function toHex([r, g, b]: Rgba): string {
  return `#${[r, g, b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`;
}

/** Splits `a, b` at the top-level comma. */
function splitArgs(text: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    if (text[i] === "(") depth += 1;
    if (text[i] === ")") depth -= 1;
    if (text[i] === "," && depth === 0) {
      out.push(text.slice(start, i).trim());
      start = i + 1;
    }
  }
  out.push(text.slice(start).trim());
  return out;
}

function resolve(value: string, theme: Theme, roles: Readonly<Record<string, string>>, seen: Set<string>): Rgba {
  const v = value.trim();
  if (v === "transparent") return [0, 0, 0, 0];
  if (/^#[0-9a-f]{6}$/iu.test(v)) return parseHex(v);
  const kit = /^var\(--(pk-[a-z0-9-]+)\)$/u.exec(v);
  if (kit !== null) {
    const hex = KIT[theme][kit[1] ?? ""];
    if (hex === undefined) throw new Error(`tokens: the kit has no colour ${kit[1] ?? ""}`);
    return parseHex(hex);
  }
  const own = /^var\(--([a-z0-9-]+)\)$/u.exec(v);
  if (own !== null) {
    const name = own[1] ?? "";
    if (seen.has(name) || roles[name] === undefined) throw new Error(`tokens: --${name} cannot be resolved`);
    return resolve(roles[name], theme, roles, new Set([...seen, name]));
  }
  const mix = /^color-mix\(in srgb,\s*([\s\S]+)\)$/u.exec(v);
  if (mix !== null) {
    const [first = "", second = ""] = splitArgs(mix[1] ?? "");
    const share = (part: string): [string, number | undefined] => {
      const m = /^([\s\S]+?)\s+(\d+(?:\.\d+)?)%$/u.exec(part);
      return m === null ? [part, undefined] : [m[1] ?? "", Number(m[2]) / 100];
    };
    const [a, pa] = share(first);
    const [b, pb] = share(second);
    const p = pa ?? (pb === undefined ? 0.5 : 1 - pb);
    const ca = resolve(a, theme, roles, seen);
    const cb = resolve(b, theme, roles, seen);
    // CSS Color 5: premultiplied interpolation in sRGB.
    const alpha = ca[3] * p + cb[3] * (1 - p);
    if (alpha === 0) return [0, 0, 0, 0];
    const ch = (i: 0 | 1 | 2): number => (ca[i] * ca[3] * p + cb[i] * cb[3] * (1 - p)) / alpha;
    return [ch(0), ch(1), ch(2), alpha];
  }
  throw new Error(`tokens: unsupported colour value ${v}`);
}

/** Every colour role (`--color-*`) of `roles` resolved to `#rrggbb` in `theme`. */
export function resolveColours(roles: Readonly<Record<string, string>>, theme: Theme): Record<string, string> {
  const out: Record<string, string> = {};
  for (const name of Object.keys(roles).filter((n) => n.startsWith("color-"))) {
    const rgba = resolve(roles[name] ?? "", theme, roles, new Set([name]));
    if (rgba[3] < 1) continue; // a see-through colour has no contrast of its own
    out[name] = toHex(rgba);
  }
  return out;
}

export { KIT };

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5]
    .map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG contrast ratio of two `#rrggbb` colours. */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}
