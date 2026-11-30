/**
 * `/admin` forwards to the administration pages. Older links used one page
 * with `?tab=` (for example `/admin?tab=killswitch` in incident runbooks);
 * they keep working and land on the page that now holds that function.
 */
import type { ReactNode } from "react";
import { Navigate, useSearchParams } from "react-router";

/** Old tab id -> new location. */
export const LEGACY_TABS: Readonly<Record<string, string>> = {
  connectors: "/admin/integrations/catalog?tab=connectors",
  views: "/admin/integrations/catalog?tab=views",
  llm: "/admin/integrations/catalog?tab=llm",
  policy: "/admin/policies",
  killswitch: "/admin/emergency-stop",
  quotas: "/admin/settings?tab=quotas",
};

/** Where `/admin?tab=<tab>` leads. */
export function adminTarget(tab: string | null): string {
  return (tab === null ? undefined : LEGACY_TABS[tab]) ?? "/admin/overview";
}

export function AdminPage(): ReactNode {
  const [params] = useSearchParams();
  return <Navigate to={adminTarget(params.get("tab"))} replace />;
}
