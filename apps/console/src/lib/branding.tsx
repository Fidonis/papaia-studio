/**
 * Tenant branding in the shell (ADR-0059): name, tagline, logo and accent colour.
 *
 * The provider reads `GET /branding` once per session and applies the accent
 * colour to `<html>`: the blue preset as `data-accent="blue"` (tokens.css has
 * the checked values), a custom colour as custom properties set through the
 * CSSOM (`style.setProperty`, which the shell CSP allows; no inline style
 * attribute in markup). A custom palette is derived per theme and recomputed
 * when the theme changes. When the read fails (kiosk sessions may not read
 * it, or the server is unreachable) the product defaults stay, silently.
 *
 * Part of the platform (the frame's profile `papaia`) the tenant branding is
 * off: name, addition and logo are the frame's (the catalog's brand), the
 * colours are the kit's fixed values, and `/branding` is not read (PLT-28,
 * STU-30-A3, PLT-24-A2).
 */
import { createContext, type ReactNode, useContext, useEffect, useMemo } from "react";

import { useRead } from "../api/queries";
import { useI18n } from "../i18n";
import { type AccentPalette, accentPalette } from "./brandColor";
import { frameBrand, inPlatform } from "./frame";
import { useTheme } from "./theme";

export type AccentChoice = "gold" | "blue" | "custom";

export interface Branding {
  readonly name: string;
  /** Empty: no second line under the name. */
  readonly tagline: string;
  readonly logoUrl: string | null;
  readonly accent: AccentChoice;
  readonly accentColor: string;
}

const BrandingContext = createContext<Branding | undefined>(undefined);

/** Custom properties of the primary roles, by palette field. */
const PROPERTIES: Readonly<Record<keyof AccentPalette, string>> = {
  primary: "--color-primary",
  primaryHover: "--color-primary-hover",
  onPrimary: "--color-on-primary",
  primaryText: "--color-primary-text",
  primarySurface: "--color-primary-surface",
  highlight: "--color-highlight",
};

/** Sets (or, for `undefined`, removes) the primary roles on `element` through the CSSOM. */
export function setPaletteProperties(element: HTMLElement, palette: AccentPalette | undefined): void {
  for (const [key, property] of Object.entries(PROPERTIES)) {
    if (palette === undefined) element.style.removeProperty(property);
    else element.style.setProperty(property, palette[key as keyof AccentPalette]);
  }
}

/**
 * Applies an accent to `root` and returns a function that undoes it. Presets
 * only toggle the attribute; a custom colour also sets the primary roles and the highlight.
 */
export function applyAccent(root: HTMLElement, accent: AccentChoice, colour: string, theme: "light" | "dark"): () => void {
  const palette = accent === "custom" ? accentPalette(colour, theme) : undefined;
  if (accent === "gold" || (accent === "custom" && palette === undefined)) {
    root.removeAttribute("data-accent");
    return () => undefined;
  }
  root.setAttribute("data-accent", accent);
  setPaletteProperties(root, palette);
  return () => {
    root.removeAttribute("data-accent");
    setPaletteProperties(root, undefined);
  };
}

/** The product defaults, or in the platform the frame's brand. */
function defaults(t: ReturnType<typeof useI18n>["t"]): Branding {
  const frame = inPlatform() ? frameBrand() : undefined;
  return frame === undefined
    ? { name: t("app.name"), tagline: t("app.byline"), logoUrl: null, accent: "gold", accentColor: "" }
    : { name: frame.name, tagline: frame.suffix, logoUrl: frame.logoUrl, accent: "gold", accentColor: "" };
}

/** Loads the tenant branding and applies its accent colour; place it inside the signed-in shell. */
export function BrandingProvider({ children }: { readonly children: ReactNode }): ReactNode {
  const { t } = useI18n();
  const { resolved } = useTheme();
  const platform = inPlatform();
  const query = useRead("branding", [], { retry: false, staleTime: 5 * 60_000, enabled: !platform });
  const data = platform ? undefined : query.data;
  const value = useMemo<Branding>(
    () =>
      data === undefined
        ? defaults(t)
        : { name: data.name, tagline: data.tagline, logoUrl: data.logo_url ?? null, accent: data.accent, accentColor: data.accent_color },
    [data, t],
  );
  useEffect(() => applyAccent(document.documentElement, value.accent, value.accentColor, resolved), [value.accent, value.accentColor, resolved]);
  return <BrandingContext.Provider value={value}>{children}</BrandingContext.Provider>;
}

/** The effective branding; outside the provider the product defaults (in the platform the frame's). */
export function useBranding(): Branding {
  const { t } = useI18n();
  const value = useContext(BrandingContext);
  return value ?? defaults(t);
}

/** Product or tenant name for document titles. */
export function useBrandName(): string {
  return useBranding().name;
}
