/** Breadcrumb trail (WAI-ARIA breadcrumb pattern): the last item is the current page. */
import type { ReactNode } from "react";
import { Link } from "react-router";

import { useI18n } from "../i18n";
import { Icon } from "./Icon";

export interface Crumb {
  readonly label: string;
  /** Omit for the current page. */
  readonly to?: string;
}

export function Breadcrumbs({ items }: { readonly items: readonly Crumb[] }): ReactNode {
  const { t } = useI18n();
  if (items.length === 0) return null;
  return (
    <nav aria-label={t("ui.breadcrumbs")} className="breadcrumbs">
      <ol>
        {items.map((c, i) => {
          const last = i === items.length - 1;
          return (
            <li key={`${c.label}-${String(i)}`}>
              {last || c.to === undefined ? (
                <span aria-current={last ? "page" : undefined}>{c.label}</span>
              ) : (
                <Link to={c.to}>{c.label}</Link>
              )}
              {last ? null : <Icon name="chevron-right" size={12} className="breadcrumbs__sep" />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
