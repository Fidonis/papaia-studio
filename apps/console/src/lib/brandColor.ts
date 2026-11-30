/**
 * Colour arithmetic for a custom accent colour (tenant branding, ADR-0059).
 *
 * An administrator may pick any colour for primary buttons. The server
 * refuses one on which neither white nor ink text reaches 4.5:1; from an
 * accepted colour this module derives the other primary roles of the
 * current theme (hover fill, text and icon colour, tinted surface), each
 * checked against the surfaces it is used on. The same rules as
 * test/contrast.test.ts, applied at run time.
 */

export const WHITE = "#ffffff";
export const INK = "#07070a";
export const MIN_TEXT_CONTRAST = 4.5;
export const MIN_UI_CONTRAST = 3;

const HEX = /^#?([0-9a-f]{6})$/iu;

/** `#rrggbb` in lower case, or `undefined` when `value` is no six-digit hex colour. */
export function normaliseHex(value: string): string | undefined {
  const match = HEX.exec(value.trim());
  return match?.[1] === undefined ? undefined : `#${match[1].toLowerCase()}`;
}

function channels(hex: string): [number, number, number] {
  return [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];
}

function toHex(values: readonly number[]): string {
  return `#${values.map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, "0")).join("")}`;
}

/** Relative luminance (WCAG 2.2). */
export function luminance(hex: string): number {
  const [r, g, b] = channels(hex).map((c) => {
    const s = c / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Contrast ratio of two `#rrggbb` colours. */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

/** `a` moved towards `b` by `amount` (0..1) in sRGB. */
export function mix(a: string, b: string, amount: number): string {
  const x = channels(a);
  const y = channels(b);
  return toHex(x.map((v, i) => v + ((y[i] ?? v) - v) * amount));
}

/** White or ink on `fill`, whichever reads better; `undefined` when neither reaches 4.5:1. */
export function textOn(fill: string): string | undefined {
  const white = contrast(fill, WHITE);
  const ink = contrast(fill, INK);
  const [best, ratio] = white >= ink ? [WHITE, white] : [INK, ink];
  return ratio >= MIN_TEXT_CONTRAST ? best : undefined;
}

/** Steps `colour` towards `target` until `ok` holds (at most all the way). */
function shiftUntil(colour: string, target: string, ok: (c: string) => boolean): string {
  for (let step = 0; step <= 25; step += 1) {
    const candidate = mix(colour, target, step / 25);
    if (ok(candidate)) return candidate;
  }
  return target;
}

/** Surfaces of the console the primary roles are used on (tokens.css). */
const SURFACES = {
  light: { bg: "#f3f5f7", raised: "#ffffff", hover: "#eeeeee" },
  // The kit's dark theme: page ground, raised surface and hover.
  dark: { bg: "#101214", raised: "#17191c", hover: "#232528" },
} as const;

export interface AccentPalette {
  readonly primary: string;
  readonly primaryHover: string;
  readonly onPrimary: string;
  readonly primaryText: string;
  readonly primarySurface: string;
  /** Highlighted heading words and the eyebrow rule. */
  readonly highlight: string;
}

/**
 * The presets as tokens.css defines them with the kit's colours (gold: the roles, blue: the
 * `data-accent="blue"` block); test/brandColor.test.ts keeps both in step.
 * The fill, its hover and the text on it are the kit's primary values in
 * both presets (tokens.css refers to `--pk-color-primary*`, S-24 Nr. 4).
 * The branding form previews a choice with them before it is saved. In the
 * dark theme both presets fill actions with the manager's blue, as the
 * papaia manager does; gold stays as the highlight of the default.
 */
export const PRESET_PALETTES: Readonly<Record<"gold" | "blue", Readonly<Record<"light" | "dark", AccentPalette>>>> = {
  gold: {
    light: { primary: "#0a2f4d", primaryHover: "#1b3f5e", onPrimary: "#ffffff", primaryText: "#1b5e8c", primarySurface: "#dde7ee", highlight: "#8a6014" },
    dark: { primary: "#2b6fa8", primaryHover: "#155d95", onPrimary: "#ffffff", primaryText: "#4ba5dd", primarySurface: "#1f2e39", highlight: "#e0a63a" },
  },
  blue: {
    light: { primary: "#0a2f4d", primaryHover: "#1b3f5e", onPrimary: "#ffffff", primaryText: "#1b5e8c", primarySurface: "#dde7ee", highlight: "#1b5e8c" },
    dark: { primary: "#2b6fa8", primaryHover: "#155d95", onPrimary: "#ffffff", primaryText: "#4ba5dd", primarySurface: "#1f2e39", highlight: "#4ba5dd" },
  },
};

/**
 * The primary roles for `accent` in `theme`, or `undefined` when the colour
 * cannot carry AA button text. In the dark theme the fill is lightened until
 * it stands out from the page and the raised surfaces (3:1) and still carries
 * AA text; the text colour must read at 4.5:1 on every dark surface.
 */
export function accentPalette(accent: string, theme: "light" | "dark"): AccentPalette | undefined {
  const base = normaliseHex(accent);
  if (base === undefined || textOn(base) === undefined) return undefined;
  const surfaces = Object.values(SURFACES[theme]);
  const readsOn = (c: string, backgrounds: readonly string[]): boolean => backgrounds.every((bg) => contrast(c, bg) >= MIN_TEXT_CONTRAST);
  if (theme === "light") {
    const onPrimary = textOn(base) ?? WHITE;
    const hover = mix(base, onPrimary === WHITE ? "#000000" : WHITE, 0.14);
    const primarySurface = mix(base, WHITE, 0.86);
    const primaryText = shiftUntil(base, INK, (c) => readsOn(c, [...surfaces, primarySurface]));
    return { primary: base, primaryHover: hover, onPrimary, primaryText, primarySurface, highlight: primaryText };
  }
  const primary = shiftUntil(base, WHITE, (c) => surfaces.every((bg) => contrast(c, bg) >= MIN_UI_CONTRAST) && textOn(c) !== undefined);
  const onPrimary = textOn(primary) ?? INK;
  const hover = mix(primary, onPrimary === WHITE ? "#000000" : WHITE, 0.12);
  const primarySurface = mix(base, SURFACES.dark.raised, 0.8);
  const primaryText = shiftUntil(base, WHITE, (c) => readsOn(c, [...surfaces, primarySurface]));
  return { primary, primaryHover: hover, onPrimary, primaryText, primarySurface, highlight: primaryText };
}
