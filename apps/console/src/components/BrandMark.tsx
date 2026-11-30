import type { ReactNode } from "react";

/** The papaia mark: three ink squares and a gold one (decorative). */
export function BrandMark(): ReactNode {
  return (
    <svg className="brand__mark" viewBox="0 0 72 72" width="32" height="32" aria-hidden="true" focusable="false">
      <rect className="brand__mark-gold" x="43.5" y="19.5" width="18" height="18" rx="3" transform="rotate(22.5 52.5 28.5)" />
      <rect className="brand__mark-ink" x="19.5" y="9.5" width="18" height="18" rx="3" transform="rotate(22.5 28.5 18.5)" />
      <rect className="brand__mark-ink" x="9.5" y="33.5" width="18" height="18" rx="3" transform="rotate(22.5 18.5 42.5)" />
      <rect className="brand__mark-ink" x="33.5" y="43.5" width="18" height="18" rx="3" transform="rotate(22.5 42.5 52.5)" />
    </svg>
  );
}
