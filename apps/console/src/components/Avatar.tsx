/**
 * Initials avatar. The colour pair is picked by a stable hash of the name, so
 * a person keeps their colour everywhere; every pair meets AA contrast
 * (checked in test/contrast.test.ts). No images: the console never loads
 * profile pictures from third parties.
 */
import type { ReactNode } from "react";

import { cx } from "../lib/cx";

const PALETTE = ["a", "b", "c", "d", "e", "f"] as const;

export function initials(name: string): string {
  const parts = name.trim().split(/[\s._-]+/u).filter((p) => p !== "");
  const first = parts[0]?.[0] ?? "?";
  const last = parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? "") : "";
  return (first + last).toUpperCase();
}

export function avatarTone(name: string): (typeof PALETTE)[number] {
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + (ch.codePointAt(0) ?? 0)) >>> 0;
  return PALETTE[hash % PALETTE.length] ?? "a";
}

export function Avatar({ name, size = "md", decorative = false }: { readonly name: string; readonly size?: "sm" | "md" | "lg"; readonly decorative?: boolean }): ReactNode {
  return (
    <span
      className={cx("avatar", `avatar--${size}`, `avatar--${avatarTone(name)}`)}
      {...(decorative ? { "aria-hidden": true } : { role: "img", "aria-label": name })}
    >
      {initials(name)}
    </span>
  );
}
