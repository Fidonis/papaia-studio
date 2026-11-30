/**
 * Small, calm line illustrations for empty states. Decorative only
 * (`aria-hidden`), drawn with theme tokens through CSS classes so they work
 * in light, dark and forced-colors modes. Own drawings, no external assets.
 */
import type { ReactNode } from "react";

export type IllustrationName = "empty" | "search" | "inbox" | "shield" | "apps" | "done" | "locked" | "error";

function Base({ children }: { readonly children: ReactNode }): ReactNode {
  return (
    <svg className="illustration" viewBox="0 0 120 96" width="120" height="96" aria-hidden="true" focusable="false">
      <ellipse className="illustration__shadow" cx="60" cy="86" rx="38" ry="5" />
      {children}
    </svg>
  );
}

const DRAWINGS: Readonly<Record<IllustrationName, ReactNode>> = {
  empty: (
    <>
      <rect className="illustration__card" x="26" y="18" width="68" height="58" rx="8" />
      <rect className="illustration__line" x="36" y="30" width="30" height="5" rx="2.5" />
      <rect className="illustration__muted" x="36" y="42" width="48" height="4" rx="2" />
      <rect className="illustration__muted" x="36" y="51" width="40" height="4" rx="2" />
      <rect className="illustration__muted" x="36" y="60" width="44" height="4" rx="2" />
    </>
  ),
  search: (
    <>
      <rect className="illustration__card" x="18" y="22" width="60" height="50" rx="8" />
      <rect className="illustration__muted" x="28" y="34" width="36" height="4" rx="2" />
      <rect className="illustration__muted" x="28" y="44" width="28" height="4" rx="2" />
      <circle className="illustration__accent-stroke" cx="78" cy="52" r="15" />
      <path className="illustration__accent-stroke" d="M89 63l11 11" />
    </>
  ),
  inbox: (
    <>
      <path className="illustration__card" d="M24 50l12-28h48l12 28v22a6 6 0 0 1-6 6H30a6 6 0 0 1-6-6z" />
      <path className="illustration__accent-stroke" d="M24 50h22l4 8h20l4-8h22" />
    </>
  ),
  shield: (
    <>
      <path className="illustration__card" d="M60 14l30 11v22c0 18-13 31-30 37-17-6-30-19-30-37V25z" />
      <path className="illustration__accent-stroke" d="M47 50l9 9 17-18" />
    </>
  ),
  apps: (
    <>
      <rect className="illustration__card" x="24" y="16" width="32" height="28" rx="6" />
      <rect className="illustration__card" x="64" y="16" width="32" height="28" rx="6" />
      <rect className="illustration__card" x="24" y="50" width="32" height="28" rx="6" />
      <rect className="illustration__accent" x="64" y="50" width="32" height="28" rx="6" />
    </>
  ),
  done: (
    <>
      <circle className="illustration__card" cx="60" cy="46" r="30" />
      <path className="illustration__accent-stroke" d="M46 47l10 10 19-21" />
    </>
  ),
  locked: (
    <>
      <rect className="illustration__card" x="34" y="40" width="52" height="38" rx="7" />
      <path className="illustration__accent-stroke" d="M45 40v-9a15 15 0 0 1 30 0v9" />
      <circle className="illustration__accent" cx="60" cy="58" r="5" />
    </>
  ),
  error: (
    <>
      <path className="illustration__card" d="M60 16l36 62H24z" />
      <path className="illustration__accent-stroke" d="M60 40v18" />
      <circle className="illustration__accent" cx="60" cy="67" r="3" />
    </>
  ),
};

export function Illustration({ name }: { readonly name: IllustrationName }): ReactNode {
  return <Base>{DRAWINGS[name]}</Base>;
}
