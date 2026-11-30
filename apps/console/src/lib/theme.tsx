/**
 * Colour theme: the frame's, nothing of the console's own (PLT-28, RE-08).
 *
 * The gateway renders `<html data-theme="light|dark">` in the first byte from
 * the platform's shared setting; without the attribute the operating system
 * decides (`prefers-color-scheme`). The person changes the appearance in My
 * area or with the frame's footer form, never in the console, and the console
 * keeps nothing in browser storage. Outside the frame (the Vite dev entry)
 * the system decides.
 */
import { createContext, type ReactNode, useContext, useEffect, useMemo, useState } from "react";

import { frameTheme } from "./frame";
import { useMediaQuery } from "./hooks";

export type ResolvedTheme = "light" | "dark";
/** `system`: the operating system decides. */
export type ThemePreference = "system" | ResolvedTheme;

/** Applies a preference to the document element. */
export function applyTheme(preference: ThemePreference, root: HTMLElement = document.documentElement): void {
  if (preference === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", preference);
}

interface ThemeContextValue {
  readonly preference: ThemePreference;
  readonly resolved: ResolvedTheme;
}

const ThemeContext = createContext<ThemeContextValue | undefined>(undefined);

export function ThemeProvider({ children }: { readonly children: ReactNode }): ReactNode {
  // The frame's value of this document; a change arrives with the next document.
  const [preference] = useState<ThemePreference>(() => frameTheme() ?? "system");
  const systemDark = useMediaQuery("(prefers-color-scheme: dark)");
  const resolved: ResolvedTheme = preference === "system" ? (systemDark ? "dark" : "light") : preference;

  useEffect(() => {
    applyTheme(preference);
  }, [preference]);

  const value = useMemo(() => ({ preference, resolved }), [preference, resolved]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

/** Theme state; outside a provider it reports the light default. */
export function useTheme(): ThemeContextValue {
  const value = useContext(ThemeContext);
  return value ?? FALLBACK;
}

const FALLBACK: ThemeContextValue = { preference: "system", resolved: "light" };
